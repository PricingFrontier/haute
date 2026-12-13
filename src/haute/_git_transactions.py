"""Atomic working/ledger branch-pair saves, milestones, version restores, and forks."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Literal

from haute._file_ops import is_staging_name
from haute._git_core import (
    NO_HOOKS,
    GitDomainError,
    GitError,
    GitGuardrailError,
    GitMilestoneForkError,
    _assert_eligible_working,
    _assert_git_repo,
    _assert_new_branch_name,
    _assert_no_git_op_in_progress,
    _assert_way_clear,
    _canonical_remote,
    _commit_parents,
    _commit_tree,
    _generate_commit_message,
    _git_env,
    _GitProcessTimeoutError,
    _is_ancestor,
    _is_valid_full_ref_name,
    _ledger_or_branch_sha,
    _merge_base,
    _refuse_too_large_for_history,
    _remote_names,
    _rev_parse,
    _run_git,
    _run_git_ok,
    _run_git_process,
    _save_commit,
    _serialized_mutation,
    _serialized_while_interrupted,
    _tree_of,
    _tree_with,
    _unrecorded_token,
    _validate_ref_name,
    divergence_state,
    ledger_name,
    stage_paths,
)
from haute._git_operation import HEAD, Operation, _files_out_of_step, recover
from haute._git_setup import (
    _crystallize_milestone,
    _folding_anchor,
    _on_first_parent,
    get_identity,
    resolve_ledger,
    set_working_branch,
)
from haute._git_state import name_files
from haute._io import read_user_text
from haute._logging import get_logger

# The command core is the sole process boundary.  Its helpers are imported
# explicitly into this domain's namespace so extracted functions retain their
# original signatures and semantics without a facade dependency.
from haute._project_context import current_project
from haute._project_layout import versioned_name
from haute._project_settings import has_settings
from haute.schemas import (
    GitCommitResponse,
    GitCreateWorkingBranchResponse,
    GitMilestoneFork,
    GitRestoreVersionResponse,
)

if TYPE_CHECKING:
    from haute._git_remote import DefaultStart

logger = get_logger(component="git")

__all__ = [
    "commit_save",
    "save_project_files",
    "check_invariants",
    "merge_to_working",
    "create_working_branch",
    "start_from_default",
    "commit_milestone",
    "restore_version",
    "retry_interrupted",
    "settle_unrecorded",
]

# How many of the files in a restore's way its refusal names.
_IN_THE_WAY_NAMED = 5


@_serialized_mutation
def commit_save(
    paths: list[str],
    working: str,
    cwd: Path | None = None,
    message: str | None = None,
    *,
    project_files: bool = True,
) -> str | None:
    """Record one save as one commit on the ledger of *working*.

    Pathspec-scoped: only *paths* enter the commit, regardless of any content
    the user may have staged in the meantime, and with them the project's own
    files that no save holds yet (:func:`_new_project_files`), in the same
    commit: every save of a project then holds its own files, so restoring any
    of them leaves its settings, lock and CI file in place. Returns the new
    commit SHA, or None when none of them changed (idempotent saves produce no
    empty commits). A save runs none of the project's git hooks, so nothing they
    check keeps a save out of version history: they run when a milestone is made
    (:func:`commit_milestone`), over every save it records.

    *project_files* is False only for a caller whose next step replaces the
    files on disk with a version that never held a file new now, which would
    remove a file just recorded: a Restore's sweep, and the files settled before
    a switch or a catch-up.
    """
    if not paths:
        return None
    # A pathspec commit fails during a merge with git's own words; say why first.
    _assert_no_git_op_in_progress(cwd)

    ledger = resolve_ledger(working, cwd=cwd)
    # Every command below names a path as git spells it, which a folder renamed to other
    # letter case on Windows or macOS no longer matches.
    spelled = _git_spelling(paths, cwd)
    owed = _new_project_files(cwd) if project_files else []
    recorded = list(dict.fromkeys([*spelled, *owed]))
    sha: str | None = None
    changed = _stage_save(recorded, cwd)
    if changed is not None:
        if message is not None:
            msg = message
        else:
            # A project's first save is named for what it adds; any other for its files.
            msg = PROJECT_FILES_SAVE if owed else _generate_commit_message(changed)
        # The one ref move outside a recorded operation: one commit, all or nothing.
        with _save_commit():
            _commit_staged_paths(changed, msg, cwd)
        sha = _run_git("rev-parse", "HEAD", cwd=cwd).strip()
        logger.info("save_committed", ledger=ledger, sha=sha, files=len(changed))
    _refuse_unrecorded(recorded, cwd)
    return sha


#: The message of the save that records a project's own files as they are on disk before a
#: save of them rewrites them.
_AS_THEY_ARE = "Updated project files"


@_serialized_mutation
def save_project_files(
    writes: Mapping[str, bytes],
    removes: Sequence[str],
    working: str,
    *,
    operation: str,
    message: str,
    cwd: Path,
) -> str | None:
    """Write and remove a project's own files and record them as one save, *message*: the
    editor's one way of doing so (Have CI make it, the ``ci-lock`` *operation*, and Push's
    take-in of CI's lock, ``take-in-lock``). *writes* maps each path, from *cwd*, the
    project's root, to its new bytes; *removes* lists the paths to remove.

    The save is made before any file or ref changes, and one recorded operation then moves
    the save history to it and writes the files from it (second branch review P04-2), so a
    process stopped part-way leaves a record Retry finishes or puts back from the commits
    alone. Every path is named once, as git spells it (P04-4), and held to the project's
    path rules (``ProjectWriteRefusedError``) before anything is recorded. What is on disk
    is recorded first, as a save of its own, with the project's new files, so the rewrite
    loses nothing; a path that is then not as the save history has it (an ignored file)
    refuses. The operation expects the tip the save was built on and must write every path
    the save changes: a commit or an edit made meanwhile refuses it, nothing written.

    Returns the save, or None when the files are already as the save history has them."""
    from haute._artifact_paths import project_write_targets
    from haute._scaffold_files import EXECUTABLE_FILES

    _assert_no_git_op_in_progress(cwd)
    # 1. The save history checked out first, as every save does: all that follows is of the
    # files the save is made over.
    ledger = resolve_ledger(working, cwd=cwd)
    # 2. Each path given git's spelling once, the only one used after.
    given = [*writes, *removes]
    spelled = dict(zip(given, _git_spelling(given, cwd), strict=True))
    paths = list(dict.fromkeys(spelled.values()))
    project_write_targets(cwd, paths)

    # 3. What is on disk recorded as it is: each path git takes (tracked, or new and not
    # ignored) and the project's new files. Each path must then be as the save history has it.
    takeable = _run_git(
        "ls-files",
        "-z",
        "--cached",
        "--others",
        "--exclude-standard",
        "--",
        *map(_literal, paths),
        cwd=cwd,
    ).split("\0")
    recorded = [path for path in paths if path in takeable]
    commit_save([*recorded, *_new_project_files(cwd)], working, cwd=cwd, message=_AS_THEY_ARE)
    prefix = _run_git("rev-parse", "--show-prefix", cwd=cwd)
    full = {path: f"{prefix}{path}" for path in paths}
    out_of_step = set(_files_out_of_step(list(full.values()), cwd))
    if out_of_step:
        named = name_files([path for path in paths if full[path] in out_of_step])
        raise GitDomainError(f"{named} could not be recorded as they are, so nothing was written.")

    # 4. The save, on the tip the first save leaves, made with plumbing: each write's blob as
    # a save of those bytes on disk would record it (the path's filters applied), its mode the
    # tip's, each removal a mode-0 entry, every path named from the repository's top level.
    ref = f"refs/heads/{ledger}"
    tip = _rev_parse(ref, cwd=cwd)
    if tip is None:
        raise GitDomainError(f"The save history '{ledger}' does not exist.")
    held = _tree_entries(tip, list(full.values()), cwd)
    entries: dict[str, tuple[str, str] | None] = {full[spelled[path]]: None for path in removes}
    for path, data in writes.items():
        name = full[spelled[path]]
        blob = _run_git(
            "hash-object", "-w", "--stdin", f"--path={spelled[path]}", cwd=cwd, input_text=data
        )
        if name in held:
            mode = held[name][0]
        else:
            mode = "100755" if spelled[path] in EXECUTABLE_FILES else "100644"
        entries[name] = (mode, blob)
    tip_tree = _tree_of(tip, cwd=cwd)
    tree = _tree_with(tip_tree, entries, cwd)
    if tree == tip_tree:
        return None
    save = _commit_tree(tree, tip, message=message, cwd=cwd)

    # 5. The save history to the save, then its files written from it, as one operation that
    # expects the tip the save was built on and must write every path the save changes.
    writing = Operation(operation, cwd, cwd)
    writing.expect(ref, tip)
    writing.expect(HEAD, f"ref: {ref}")
    writing.refs({ref: save})
    writing.write_files(must=[name for name, entry in entries.items() if entry != held.get(name)])
    writing.run()
    logger.info("project_files_saved", operation=operation, ledger=ledger, sha=save)
    return save


def _tree_entries(commit: str, names: list[str], cwd: Path) -> dict[str, tuple[str, str]]:
    """The ``(mode, blob)`` *commit* holds for each of *names*, named from the repository's
    top level; a name it does not hold is left out."""
    listed = _run_git(
        "ls-tree",
        "-z",
        "--full-name",
        commit,
        "--",
        *(f":(top,literal){name}" for name in names),
        cwd=cwd,
    )
    held: dict[str, tuple[str, str]] = {}
    for entry in filter(None, listed.split("\0")):
        meta, _, name = entry.partition("\t")
        mode, _kind, blob = meta.split()
        held[name] = (mode, blob)
    return held


def _commit_staged_paths(names: list[str], message: str, cwd: Path | None) -> None:
    """Commit what the index holds for *names*, the changed paths as git spells them from
    the repository's root (as ``git diff --name-only`` lists them, the project perhaps below
    it), and nothing else it holds.

    The commit is made from an index of its own, HEAD's tree with each changed path's entry
    copied from the index (a path the index no longer holds removed), so unrelated content
    the user staged stays out of it. Each entry keeps the mode the index holds:
    ``git commit -- <paths>``, which builds the same index, stats a file HEAD lacks again and,
    where git reads no executable bit (``core.fileMode=false``, as on Windows), records it
    100644, the pre-commit hook :func:`stage_paths` staged executable among them (CLI-07).
    """
    # Every path from the repository's root, as `--index-info` takes it: `:(top)` and
    # `--full-name`, since git otherwise reads and prints paths from the folder it runs in.
    entries = _run_git(
        "ls-files",
        "-s",
        "-z",
        "--full-name",
        "--",
        *(f":(top,literal){name}" for name in names),
        cwd=cwd,
    )
    records = [entry for entry in entries.split("\0") if entry]
    held = {record.partition("\t")[2] for record in records}
    # Mode 0 removes a path the index no longer holds: a deletion.
    records += [f"0 {'0' * 40}\t{name}" for name in names if name not in held]
    index_info = "".join(f"{record}\0" for record in records)
    index = (cwd or current_project().root) / _run_git(
        "rev-parse", "--git-path", "haute-save.index", cwd=cwd
    )
    env = {"GIT_INDEX_FILE": str(index)}
    try:
        _run_git("read-tree", "HEAD", cwd=cwd, env=env)
        _run_git("update-index", "-z", "--index-info", cwd=cwd, env=env, input_text=index_info)
        _run_git(*NO_HOOKS, "commit", "-m", message, cwd=cwd, env=env)
    finally:
        index.unlink(missing_ok=True)


def _stage_save(paths: list[str], cwd: Path | None) -> list[str] | None:
    """Stage a save of *paths*, as git spells them: the paths that changed, which its commit
    takes and its default message names; None when nothing in *paths* changed."""
    # :(literal) so a filename holding glob characters names only itself.
    literal = [_literal(path) for path in paths]
    # `git add` takes a path in the index or in the working tree (`--others`, untracked). One
    # in neither is either a deletion an earlier `git add` staged before the process stopped,
    # still to commit, or has nothing to record (a file a save's record names that a stopped
    # save never created), which `git add` and the commit would refuse.
    present = set(
        _run_git("ls-files", "-z", "--cached", "--others", "--", *literal, cwd=cwd).split("\0")
    )
    addable = [path for path in paths if path in present]
    # `--relative`: from *cwd*, as *paths* are; a diff names paths from the repository's
    # root, which the project may sit below.
    staged_since_head = set(
        _run_git(
            "diff",
            "--cached",
            "--name-only",
            "--relative",
            "--no-renames",
            "-z",
            "HEAD",
            "--",
            *literal,
            cwd=cwd,
        ).split("\0")
    )
    paths = [path for path in paths if path in addable or path in staged_since_head]
    if not paths:
        return None
    pathspecs = [_literal(path) for path in paths]
    if not _run_git("status", "--porcelain", "--", *pathspecs, cwd=cwd):
        return None

    # New files must be known to git before a pathspec'd commit can include them, and the add
    # stages the deletion of a tracked file removed from disk. A deletion or a rename's old
    # name already staged (`git rm`, `git mv`, an editor's git panel) is in neither the folder
    # nor the index, so it is not added: the path-scoped commit records it as staged.
    if addable:
        stage_paths(addable, cwd)
    # A stale index entry can make porcelain report ``MM`` even when the
    # working-tree content already matches HEAD. The add above reconciles that
    # entry; if no net path change remains, there is nothing to commit. The
    # staged name list (not porcelain status, whose fixed-width prefix can
    # begin with a space) is also what names the files in the message.
    # `-z`: each name as git spells it, never quoted, for the commit and its message;
    # `--no-relative`: from the repository's root, as the commit's index takes them, whatever
    # `diff.relative` says.
    staged = _run_git(
        "diff",
        "--cached",
        "--name-only",
        "--no-relative",
        "--no-renames",
        "-z",
        "HEAD",
        "--",
        *pathspecs,
        cwd=cwd,
    )
    changed = [name for name in staged.split("\0") if name]
    return changed or None


def _literal(path: str) -> str:
    return f":(literal){path}"


def _git_spelling(paths: list[str], cwd: Path | None) -> list[str]:
    """Each of *paths* as git spells it.

    Git on Windows and macOS ignores letter case on disk but compares a path letter for
    letter, so after a folder is renamed from ``rating`` to ``Rating`` git keeps ``rating``
    and finds nothing under ``Rating/main.py``: the save would record nothing. A path is
    given git's spelling when git tracks it, or its nearest folder, under other letter case
    and both spellings name one place on disk; on a disk that keeps case apart they never
    do, so two files whose names differ only in case stay two."""
    root = cwd or current_project().root
    tops = dict.fromkeys(f":(icase,literal){PurePosixPath(path).parts[0]}" for path in paths)
    tracked = [
        name
        for name in _run_git("ls-files", "-z", "--cached", "--", *tops, cwd=cwd).split("\0")
        if name
    ]
    exact = set(tracked)
    files: dict[str, list[str]] = {}
    folders: dict[str, list[str]] = {}
    for name in tracked:
        files.setdefault(name.casefold(), []).append(name)
        parts = name.split("/")
        for depth in range(1, len(parts)):
            folder = "/".join(parts[:depth])
            known = folders.setdefault(folder.casefold(), [])
            if folder not in known:
                known.append(folder)

    def spelled(path: str) -> str:
        if path in exact:
            return path
        for known in files.get(path.casefold(), ()):
            if _same_place(root, path, known):
                return known
        parts = path.split("/")
        for depth in range(len(parts) - 1, 0, -1):
            folder = "/".join(parts[:depth])
            for known in folders.get(folder.casefold(), ()):
                if known == folder:
                    return path
                if _same_place(root, folder, known):
                    return "/".join([known, *parts[depth:]])
        return path

    return [spelled(path) for path in paths]


def _same_place(root: Path, one: str, other: str) -> bool:
    """Whether *one* and *other*, relative to *root*, name the same file or folder on disk;
    for two that are both gone (a deleted file), whether their folders are the same."""
    first, second = root / one, root / other
    if first.exists() or second.exists():
        try:
            return os.path.samefile(first, second)
        except OSError:  # one of them is not there
            return False
    up_one, up_other = PurePosixPath(one).parent, PurePosixPath(other).parent
    if up_one == PurePosixPath() or up_other == PurePosixPath():
        return up_one == up_other
    return _same_place(root, up_one.as_posix(), up_other.as_posix())


def _refuse_unrecorded(paths: list[str], cwd: Path | None) -> None:
    """Refuse a save whose files on disk differ from the ledger's copy once it is made.

    A net under every way a path can fail to match git's, the letter case of a folder among
    them: the capture would otherwise answer a save that recorded nothing as one that
    changed nothing, and the editor would keep nothing for the next capture."""
    root = cwd or current_project().root
    on_disk = [path for path in paths if (root / path).is_file()]
    hashed = _run_git("hash-object", "--", *on_disk, cwd=cwd).split() if on_disk else []
    disk = dict(zip(on_disk, hashed, strict=True))
    ledger: dict[str, str] = {}
    listing = _run_git("ls-tree", "-z", "HEAD", "--", *map(_literal, paths), cwd=cwd)
    for entry in filter(None, listing.split("\0")):
        meta, _, name = entry.partition("\t")
        ledger[name] = meta.split()[2]
    differ = [path for path in paths if disk.get(path) != ledger.get(path)]
    if differ:
        named = ", ".join(differ[:_IN_THE_WAY_NAMED])
        more = len(differ) - _IN_THE_WAY_NAMED
        if more > 0:
            named += f" and {more} more"
        raise GitDomainError(
            f"Version history did not take the change to {named}; the next save tries again."
        )


# Never versioned from the pipeline folder, whatever the project's .gitignore says.
def _pipeline_folder_new_files(pipeline_folder: str | None, cwd: Path | None = None) -> list[str]:
    """New files under *pipeline_folder*, which is versioned as a whole: untracked ones
    ``.gitignore`` does not ignore, and ones staged but never committed (``git add`` by
    hand, or a save whose commit failed after its add).

    Only names the Files panels show are swept (``versioned_name``): dot-names, the
    deploy's build folder among them, ``__pycache__`` and bytecode stay out even where
    ``.gitignore`` lacks them. So does an atomic write's staging file (``is_staging_name``),
    which a writer killed before its rename leaves beside its target.
    """
    if pipeline_folder is None:
        return []
    untracked = _run_git(
        "ls-files",
        "--others",
        "--exclude-standard",
        "-z",
        "--",
        _literal(pipeline_folder),
        cwd=cwd,
    )
    staged = _run_git(
        "diff",
        "--cached",
        "--name-only",
        "--diff-filter=A",
        "-z",
        "HEAD",
        "--",
        _literal(pipeline_folder),
        cwd=cwd,
    )
    return [
        path
        for path in dict.fromkeys(untracked.split("\0") + staged.split("\0"))
        if path and _versioned_in_a_folder(path)
    ]


def _versioned_in_a_folder(path: str) -> bool:
    """Whether *path* is a file version history takes from a folder taken whole, the
    pipeline folder or the workbench's form folder: a name the Files panels show
    (``versioned_name``) that is no atomic write's staging file (``is_staging_name``)."""
    return versioned_name(path) and not is_staging_name(PurePosixPath(path).name)


def _refuse_unversionable(paths: list[str], pipeline_folder: str, project_root: Path) -> None:
    """Refuse a sweep holding a pipeline-folder file too large for version history."""
    folder = PurePosixPath(pipeline_folder)
    # not contained_path: git's repository-relative names, compared lexically
    in_folder = [path for path in paths if PurePosixPath(path).is_relative_to(folder)]
    _refuse_too_large_for_history(in_folder, project_root, "commit again")


def _residual_tracked_changes(cwd: Path | None = None) -> list[str]:
    """Return tracked paths whose index or working content differs from HEAD.

    Milestone commits represent the whole tracked project state, not only the
    files last generated by the canvas save. Untracked/staged-new files are
    deliberately excluded so an unrelated local file cannot silently enter
    history. Both comparisons are needed: the HEAD comparison finds real net
    changes, while the index comparison also finds stale ``MM`` entries whose
    working content has returned to HEAD and merely need reconciliation.
    """

    def parse_name_status(raw: str) -> list[str]:
        tokens = raw.split("\0")
        paths: list[str] = []
        i = 0
        while i < len(tokens) and tokens[i]:
            status = tokens[i]
            i += 1
            code = status[0]
            if code in ("R", "C"):
                if i + 1 >= len(tokens):
                    raise GitError("Malformed git name-status output.")
                old_path, new_path = tokens[i], tokens[i + 1]
                i += 2
                paths.extend((old_path, new_path))
            else:
                if i >= len(tokens):
                    raise GitError("Malformed git name-status output.")
                path = tokens[i]
                i += 1
                # A means newly staged/untracked. Save & commit captures only
                # files that were already tracked by the project.
                if code in ("M", "D", "T"):
                    paths.append(path)
        return paths

    net = _run_git("diff", "--name-status", "-z", "-M", "HEAD", "--", cwd=cwd)
    staged = _run_git("diff", "--cached", "--name-status", "-z", "-M", "HEAD", "--", cwd=cwd)
    return list(dict.fromkeys(parse_name_status(net) + parse_name_status(staged)))


def _unrecorded_project_files(
    project_root: Path, pipeline_folder: str | None, cwd: Path | None = None
) -> list[str]:
    """What is on disk but in no save yet, for one sweep save before a milestone or
    a restore: tracked files changed since HEAD, and new files in the pipeline
    folder, which is versioned as a whole. A pipeline-folder file too large for
    version history refuses the sweep before anything is recorded."""
    paths = list(
        dict.fromkeys(
            _residual_tracked_changes(cwd) + _pipeline_folder_new_files(pipeline_folder, cwd)
        )
    )
    if paths and pipeline_folder is not None:
        _refuse_unversionable(paths, pipeline_folder, project_root)
    return paths


#: The message of the save that records the project's own files.
PROJECT_FILES_SAVE = "Added project files"


def _new_project_files(cwd: Path | None = None) -> list[str]:
    """The project's own files that are on disk and in no save yet, as git spells them from
    *cwd*: those ``haute._scaffold`` lists (what ``haute init`` writes by a fixed name, uv's
    lock, the workbench's form folder), and each CI file at one of Haute's paths that Haute
    wrote, which its first line records; a team's own workflow there is left.

    ``haute init`` records none of what it writes, and the root commit that holds a new
    repository's is never seeded in one that already had history (made on the host with a
    README, then cloned): its first pull request held the pipeline folder and no settings,
    lock or CI file. So every save takes them (:func:`commit_save`).

    "In no save yet" is untracked and not ignored, or staged as an addition and never
    committed, as ``haute init`` leaves the hook it stages executable; one staged and since
    removed from disk is not listed. A folder with no
    ``haute.toml`` is no Haute project and has none. Nothing here says a project is
    complete: a file is taken whenever it is new, so recording one of them (a re-run of
    ``haute init`` records ``haute.toml``) never ends the taking of the others, and one that
    appears later (uv's lock, a workflow a newer Haute adds) is taken too.

    The form folder is taken whole, under the rule the pipeline folder's sweep keeps
    (``_versioned_in_a_folder``): no dot-name such as ``.env.local`` and no staging file. One
    too large for version history refuses before anything is recorded.
    """
    root = cwd or current_project().root
    if not has_settings(root):
        return []
    from haute._scaffold import (
        GENERATED_CI_FILES,
        PROJECT_FILES,
        PROJECT_FOLDERS,
        is_haute_ci_file,
    )

    pathspecs = [_literal(path) for path in (*PROJECT_FILES, *PROJECT_FOLDERS, *GENERATED_CI_FILES)]
    untracked = _run_git(
        "ls-files", "--others", "--exclude-standard", "-z", "--", *pathspecs, cwd=cwd
    )
    # `--relative`: from *cwd*, as ls-files names the untracked ones; a diff names its paths
    # from the repository's root, which the project may sit below.
    staged = _run_git(
        "diff",
        "--cached",
        "--name-only",
        "--relative",
        "--no-renames",
        "--diff-filter=A",
        "-z",
        "HEAD",
        "--",
        *pathspecs,
        cwd=cwd,
    )
    new = dict.fromkeys(path for path in (untracked + "\0" + staged).split("\0") if path)
    folders = tuple(f"{folder}/" for folder in PROJECT_FOLDERS)
    files = [
        path
        for path in new
        # On disk: one staged and since removed (a re-run of `haute init` removes the
        # workflow of the provider it leaves) has nothing to read or record.
        if (root / path).is_file()
        and (not path.startswith(folders) or _versioned_in_a_folder(path))
        and (path not in GENERATED_CI_FILES or is_haute_ci_file(read_user_text(root / path)))
    ]
    _refuse_too_large_for_history(files, root, "save again")
    return files


def check_invariants(working: str, cwd: Path | None = None) -> list[str]:
    """Cheap plumbing checks of the branch-pair healthy-state invariant.

    Returns a list of human-readable violations (empty == healthy). Used at
    open and before every milestone merge.
    """
    _assert_git_repo(cwd)
    violations: list[str] = []

    working_tip = _rev_parse(working, cwd=cwd)
    if working_tip is None:
        return [f"working branch '{working}' does not exist"]

    ledger = ledger_name(working)
    ledger_tip = _rev_parse(ledger, cwd=cwd)
    if ledger_tip is None:
        return []  # pre-spawn: nothing to check

    base = _merge_base(working_tip, ledger_tip, cwd=cwd)
    if base is None:
        violations.append(f"'{working}' and '{ledger}' share no history")
        return violations

    if not _is_ancestor(base, ledger_tip, cwd=cwd):
        violations.append(f"merge-base of '{working}' and '{ledger}' is not on the ledger")

    if _tree_of(working_tip, cwd=cwd) != _tree_of(base, cwd=cwd):
        violations.append(
            f"'{working}' tip tree differs from its last-merged ledger commit — "
            "the working branch was advanced outside haute"
        )

    return violations


@_serialized_mutation
def merge_to_working(
    working: str,
    message: str,
    tag_label: str | None = None,
    cwd: Path | None = None,
) -> str:
    """Milestone merge: ledger → working, always a real merge commit.

    Produced with plumbing (``commit-tree`` + ``update-ref``) — no checkout,
    no index, and by construction never a fast-forward. The user-supplied
    *message* rides the merge commit itself. Returns the milestone SHA.
    """
    _assert_git_repo(cwd)
    _validate_ref_name(working)
    _assert_eligible_working(working)

    ledger = ledger_name(working)
    working_tip = _rev_parse(working, cwd=cwd)
    ledger_tip = _rev_parse(ledger, cwd=cwd)
    if working_tip is None:
        raise GitDomainError(f"Working branch '{working}' does not exist.")
    if ledger_tip is None:
        raise GitDomainError(f"'{working}' has no save ledger yet — nothing to commit.")

    if not message.strip():
        raise GitDomainError("A commit message is required.")
    # Reject C0 control characters (except tab/newline/CR, which are valid in a
    # multi-line message). A stray record-separator etc. would otherwise corrupt
    # the ledger-history parser, which delimits commits with \x1e.
    if any((ord(c) < 0x20 and c not in "\t\n\r") or ord(c) == 0x7F for c in message):
        raise GitDomainError("Commit message must not contain control characters.")

    tag_ref: str | None = None
    if tag_label is not None:
        _validate_ref_name(tag_label)
        tag_ref = f"version/{tag_label}"
        if not _is_valid_full_ref_name(f"refs/tags/{tag_ref}"):
            raise GitDomainError(f"Version label {tag_label!r} is not a valid Git tag name.")
        ok, _ = _run_git_ok("rev-parse", "--verify", "--quiet", f"refs/tags/{tag_ref}", cwd=cwd)
        if ok:
            raise GitDomainError(f"Version label '{tag_label}' already exists.")

    violations = check_invariants(working, cwd=cwd)
    if violations:
        raise GitDomainError(
            "Cannot commit to the working branch: " + "; ".join(violations) + ". "
            "Use the branch manager to start a fresh branch from your current state."
        )

    base = _merge_base(working_tip, ledger_tip, cwd=cwd)
    if base == ledger_tip:
        raise GitDomainError("No new saves to commit — the working branch is up to date.")

    tree = _tree_of(ledger_tip, cwd=cwd)
    sha = _commit_tree(tree, working_tip, ledger_tip, message=message, cwd=cwd)
    # The branch moves by CAS, and a label is created with it in the same ref
    # transaction: if either precondition loses a race, git applies neither.
    updates: dict[str, str | None] = {f"refs/heads/{working}": sha}
    if tag_ref is not None:
        # The annotated tag object, built without publishing its ref.
        tagger = _run_git("var", "GIT_COMMITTER_IDENT", cwd=cwd)
        updates[f"refs/tags/{tag_ref}"] = _run_git(
            "hash-object",
            "--literally",
            "-t",
            "tag",
            "-w",
            "--stdin",
            cwd=cwd,
            input_text=(
                f"object {sha}\ntype commit\ntag {tag_ref}\ntagger {tagger}\n\n{tag_label}\n"
            ),
        )
    milestone = Operation("milestone", cwd or current_project().root, cwd)
    milestone.refs(updates)
    milestone.run()

    logger.info("milestone_merged", working=working, sha=sha, tag=tag_label or "", ledger=ledger)
    return sha


def _commits_in_range(start: str, end: str, cwd: Path | None = None) -> list[str]:
    """SHAs in ``start..end``, oldest-first (ready to replay onto a new base)."""
    ok, raw = _run_git_ok("rev-list", "--reverse", f"{start}..{end}", cwd=cwd)
    return raw.split() if ok and raw.strip() else []


def _replay_onto(base: str, commits: list[str], cwd: Path | None = None) -> str:
    """Replay each commit (its tree + message) onto *base* via plumbing, linear,
    returning the new tip. Trees apply cleanly because the commits already formed
    a linear chain whose root has *base*'s tree. Author + committer identity and
    dates are preserved (relocated saves keep their provenance + timeline, S38).
    Empty *commits* returns base."""
    tip = base
    for c in commits:
        if len(_commit_parents(c, cwd=cwd)) != 1:
            raise GitDomainError(
                "Create & Move cannot relocate history containing a merge commit. "
                "Create a parallel branch instead so the merge topology is preserved."
            )
        tree = _tree_of(c, cwd=cwd)
        msg = _run_git("log", "-1", "--format=%B", c, cwd=cwd)
        # \x1f (unit separator) can't appear in identity/date fields.
        an, ae, ad, cn, ce, cd = _run_git(
            "log", "-1", "--format=%an%x1f%ae%x1f%aI%x1f%cn%x1f%ce%x1f%cI", c, cwd=cwd
        ).split("\x1f")
        env = {
            "GIT_AUTHOR_NAME": an,
            "GIT_AUTHOR_EMAIL": ae,
            "GIT_AUTHOR_DATE": ad,
            "GIT_COMMITTER_NAME": cn,
            "GIT_COMMITTER_EMAIL": ce,
            "GIT_COMMITTER_DATE": cd,
        }
        tip = _commit_tree(tree, tip, message=msg, cwd=cwd, env=env)
    return tip


def _create_at_start(
    name: str,
    start: DefaultStart,
    project_root: Path,
    current: str | None,
    switch: bool,
    cwd: Path | None,
) -> GitCreateWorkingBranchResponse:
    """A new pair at *start*'s commit, a remote default's, which no working branch owns: no
    fork point is recorded and nothing is crystallised. The version labels the remote has
    on that line come with it, and a default with no history in common with the project
    starts nothing."""
    from haute._git_remote import labels_to_adopt

    here = _rev_parse("HEAD", cwd=cwd)
    if here is not None and _merge_base(start.tip, here, cwd=cwd) is None:
        raise GitDomainError("The remote default and local working history are unrelated.")
    labels = labels_to_adopt(start.remote, start.tip, cwd)
    if current is None:
        res = set_working_branch(
            name, project_root, create=True, cwd=cwd, start=start.tip, labels=labels
        )
        return GitCreateWorkingBranchResponse(
            working_branch=name, moved=False, switched=True, last_save_sha=res.last_save_sha
        )
    if _rev_parse(name, cwd=cwd) is not None:
        raise GitDomainError(f"Branch '{name}' already exists.")
    if _rev_parse(ledger_name(name), cwd=cwd) is not None:
        raise GitDomainError(f"A branch named '{ledger_name(name)}' already exists.")
    if switch:
        _assert_no_git_op_in_progress(cwd)
        _assert_way_clear(f"opening '{name}'", start.tip, cwd, leaving=True)
    creation = Operation("create-branch", project_root, cwd)
    creation.refs(
        {
            f"refs/heads/{name}": start.tip,
            f"refs/heads/{ledger_name(name)}": start.tip,
            **labels,
        }
    )
    if switch:
        creation.checkout(ledger_name(name))
        creation.working_branch(name)
    creation.run()
    logger.info(
        "working_branch_created_at_default",
        name=name,
        remote=start.remote,
        at=start.tip[:8],
        switched=switch,
    )
    return GitCreateWorkingBranchResponse(
        working_branch=name,
        moved=False,
        switched=switch,
        last_save_sha=_ledger_or_branch_sha(name, cwd=cwd),
    )


@_serialized_mutation
def create_working_branch(
    name: str,
    project_root: Path,
    at: str | None = None,
    move: bool = False,
    cwd: Path | None = None,
    switch: bool = False,
    start: DefaultStart | None = None,
) -> GitCreateWorkingBranchResponse:
    """Create a new working branch as a fork of the current one (P5d/S38), or, with
    *start*, at that commit: a remote default's latest commit, which the route fetched
    before the repository lock (``prepare_from_default``).

    Fork point: ``at=None`` → the current branch's latest milestone; ``at=<sha>``
    → that milestone, or a pending save or a save folded into a milestone (either
    crystallized into an anchoring milestone). ``move=False`` (default) spins off
    a parallel line and leaves the current branch and your in-progress work
    untouched — you stay put; ``switch=True`` then opens the new branch, a
    checkout of its ledger that leaves the current pair's refs as they were.
    ``move=True`` relocates the work after the fork point (unmilestoned saves +
    uncommitted edits) onto the new branch, rewinds the current branch's ledger
    to the fork point, and switches you over. Move is valid only at the latest
    milestone or a pending save, and not with ``switch``, which it implies.
    """
    from haute._git_state import read_working_branch

    _assert_git_repo(cwd)
    _assert_new_branch_name(name, cwd=cwd)
    _validate_ref_name(name)
    _assert_eligible_working(name)
    if move and switch:
        raise GitDomainError("Create & Move already opens the new branch; choose one or the other.")
    if start is not None and (at is not None or move):
        raise GitDomainError(
            "A branch from the latest default starts there, not at a version of this branch."
        )

    current = read_working_branch(project_root)
    if start is not None:
        return _create_at_start(name, start, project_root, current, switch, cwd)
    if current is None:
        # No working branch yet — an adopt-create off real HEAD; no fork model.
        if at is not None or move or switch:
            raise GitDomainError("No working branch to fork from yet.")
        res = set_working_branch(name, project_root, create=True, cwd=cwd)
        return GitCreateWorkingBranchResponse(
            working_branch=name,
            moved=False,
            switched=True,
            last_save_sha=res.last_save_sha,
        )

    if _rev_parse(name, cwd=cwd) is not None:
        raise GitDomainError(f"Branch '{name}' already exists.")
    if _rev_parse(ledger_name(name), cwd=cwd) is not None:
        raise GitDomainError(f"A branch named '{ledger_name(name)}' already exists.")

    working_tip = _rev_parse(current, cwd=cwd)
    if working_tip is None:
        raise GitDomainError(f"Working branch '{current}' does not exist.")
    ledger = ledger_name(current)
    ledger_tip = _rev_parse(ledger, cwd=cwd) or working_tip

    if at is not None:
        _validate_ref_name(at)  # same guard every other user-supplied ref gets
    point = working_tip if at is None else _rev_parse(at, cwd=cwd)
    if point is None:
        raise GitDomainError(f"Commit '{at}' does not exist.")

    is_milestone = _on_first_parent(current, point, cwd=cwd)
    in_milestones = not is_milestone and _is_ancestor(point, working_tip, cwd=cwd)
    is_pending = not is_milestone and not in_milestones and _is_ancestor(point, ledger_tip, cwd=cwd)
    if not (is_milestone or in_milestones or is_pending):
        raise GitDomainError(
            "You can only branch from a milestone or a save on the current branch."
        )
    if move and in_milestones:
        raise GitDomainError(
            "Create & Move is only available at the latest milestone or a "
            "pending save — older saves can only start a parallel line."
        )

    if switch:
        _assert_no_git_op_in_progress(cwd)
        if is_milestone:
            # Opening the new branch replaces the files: none may be off version history.
            _assert_way_clear(f"opening '{name}'", point, cwd, leaving=True)

    if is_milestone:
        base = point
    else:
        anchor = working_tip if is_pending else _folding_anchor(working_tip, point, cwd=cwd)
        base = _crystallize_milestone(anchor, point, name, cwd=cwd)
        if switch:
            # The anchoring milestone holds the save's tree: the files it replaces are the
            # same as the save's, so it is checked once it exists.
            _assert_way_clear(f"opening '{name}'", base, cwd, leaving=True)

    if not move:
        # Two fresh refs at the base; with *switch* the new ledger is then checked
        # out, the current pair's refs untouched either way.
        fork = Operation("create-branch", project_root, cwd)
        fork.refs({f"refs/heads/{name}": base, f"refs/heads/{ledger_name(name)}": base})
        if switch:
            fork.checkout(ledger_name(name))
            fork.working_branch(name)
        fork.run()
        logger.info("working_branch_forked", name=name, at=point[:8], moved=False, switched=switch)
        return GitCreateWorkingBranchResponse(
            working_branch=name,
            moved=False,
            switched=switch,
            last_save_sha=_ledger_or_branch_sha(name, cwd=cwd),
        )

    # Move: only at the latest milestone or a pending save.
    if is_milestone and point != working_tip:
        raise GitDomainError(
            "Create & Move is only available at the latest milestone or a "
            "pending save — older milestones can only spin off a parallel line."
        )
    # M5 safety: move-mode rewinds the spawning branch's ledger to the fork
    # point (the ``branch -f`` below). If that ledger is already published, the
    # rewind drops commits the remote still has, leaving the source pair
    # un-pushable (non-fast-forward) — and S33 forbids the force-push that would
    # fix it. Refuse and steer to a parallel fork, which rewinds nothing. Only
    # refuse when the rewind genuinely orphans published commits (the remote
    # ledger is not an ancestor of the fork point); a tip-fork stays frictionless.
    for remote in _remote_names(cwd=cwd):
        remote_ledger = _rev_parse(f"refs/remotes/{remote}/{ledger}", cwd=cwd)
        if remote_ledger is not None and not _is_ancestor(remote_ledger, point, cwd=cwd):
            raise GitGuardrailError(
                "This branch's save history is published, and moving from here "
                "would rewind it past the shared copy. Spin off a parallel line "
                "instead — it leaves this branch untouched."
            )
    # The new ledger carries the saves after the fork point. At the latest
    # milestone the pending chain already sits on the base, so reuse it; at a
    # pending save, replay the later saves onto the crystallized milestone.
    if is_milestone:
        new_ledger_tip = ledger_tip
    else:
        new_ledger_tip = _replay_onto(base, _commits_in_range(point, ledger_tip, cwd=cwd), cwd=cwd)

    # One recorded operation, put back whole on any failure, so the user isn't
    # wedged behind the "already exists" guard with work duplicated across two
    # lineages (S38).
    fork = Operation("create-branch", project_root, cwd)
    fork.refs({f"refs/heads/{name}": base, f"refs/heads/{ledger_name(name)}": new_ledger_tip})
    # Switch onto the new ledger. The new ledger tip shares the old HEAD's tree,
    # so uncommitted edits carry across the checkout untouched.
    fork.checkout(ledger_name(name))
    # Rewind the spawning branch's ledger to the fork point (its later work has
    # been relocated; the commits stay reachable via the new ledger).
    fork.refs({f"refs/heads/{ledger}": point})
    fork.working_branch(name)
    fork.run()
    logger.info("working_branch_forked", name=name, at=point[:8], moved=True)
    return GitCreateWorkingBranchResponse(
        working_branch=name,
        moved=True,
        switched=True,
        last_save_sha=_ledger_or_branch_sha(name, cwd=cwd),
    )


#: How long one of the project's commit hooks may run before the milestone stops it.
_HOOK_TIMEOUT_SECONDS = 300.0


def _hook_installed(name: str, cwd: Path | None) -> bool:
    """Whether git would run a *name* hook here (``--git-path`` follows ``core.hooksPath``)."""
    return _git_path(f"hooks/{name}", cwd).is_file()


def _git_path(path: str, cwd: Path | None) -> Path:
    return (cwd or current_project().root) / _run_git("rev-parse", "--git-path", path, cwd=cwd)


def _run_hook(name: str, *args: str, env: dict[str, str], cwd: Path | None) -> str:
    """Run the project's *name* hook as ``git commit`` would, refusing the milestone when it
    fails, with the end of what it printed, and returning what it printed when it succeeds."""
    try:
        result = _run_git_process(
            "hook",
            "run",
            "--ignore-missing",
            name,
            *(("--", *args) if args else ()),
            cwd=cwd,
            env=env,
            timeout=_HOOK_TIMEOUT_SECONDS,
            errors="replace",
        )
    except _GitProcessTimeoutError:
        raise GitDomainError(
            f"The project's {name} hook did not finish within "
            f"{_HOOK_TIMEOUT_SECONDS / 60:.0f} minutes, so nothing was committed."
        ) from None
    if result.returncode == 0:
        return f"{result.stdout}\n{result.stderr}"
    output = (result.stderr.strip() or result.stdout.strip())[-2000:]
    if "'hook' is not a git command" in output:
        raise GitDomainError(
            f"This project has a {name} hook, and running it needs git 2.36 or later. "
            "Update git, then commit again."
        )
    if name == "pre-commit":
        # The scaffolded hook's ruff report, said node by node with what to do.
        from haute._lint_refusal import explain_lint_refusal

        repository = Path(_run_git("rev-parse", "--show-toplevel", cwd=cwd).strip())
        explained = explain_lint_refusal(f"{result.stderr}\n{result.stdout}", repository)
        if explained is not None:
            raise GitDomainError(explained)
    raise GitDomainError(
        f"The project's {name} hook refused the milestone: {output or 'it gave no reason'}"
    )


def _left_checks_to_ci(printed: str, cwd: Path | None) -> bool:
    """Whether the pre-commit hook git ran, which printed *printed*, is Haute's and left the
    staged Python unchecked for want of uv: its output holds
    :data:`~haute._scaffold.CHECKS_LEFT_TO_CI_NOTE` as a line of its own, and the file git
    ran (``--git-path`` follows ``core.hooksPath``) holds Haute's mark, read only then.
    Neither the tracked ``.githooks/pre-commit`` nor whether uv is on this PATH says what the
    hook that ran did, so neither decides it."""
    from haute._scaffold import CHECKS_LEFT_TO_CI_NOTE, is_haute_hook

    if CHECKS_LEFT_TO_CI_NOTE not in (line.strip() for line in printed.splitlines()):
        return False
    return is_haute_hook(_git_path("hooks/pre-commit", cwd))


def _run_commit_hooks(
    working: str,
    message: str,
    project_root: Path,
    pipeline_folder: str | None,
    cwd: Path | None,
) -> tuple[str, bool]:
    """Run the project's ``pre-commit`` and ``commit-msg`` hooks on a milestone, as a
    ``git commit`` of it would, and return its message, which ``commit-msg`` may rewrite,
    and whether Haute's pre-commit hook left its checks to CI (:func:`_left_checks_to_ci`).

    The milestone's saves are already on the ledger, so for the hooks HEAD names the
    working branch (its last milestone) and a scratch index holds the ledger's tree: the
    milestone's changes are what is staged, and neither the real index nor HEAD's ledger
    is touched. What ``pre-commit`` leaves changed on disk is recorded as one more save.
    """
    hooks = [name for name in ("pre-commit", "commit-msg") if _hook_installed(name, cwd)]
    if not hooks:
        return message, False
    ledger = ledger_name(working)
    index = _git_path("haute-milestone-index", cwd)
    message_file = _git_path("HAUTE_MILESTONE_MSG", cwd)
    env = _git_env({"GIT_INDEX_FILE": str(index)})
    rewritten: list[str] = []
    printed: list[str] = []

    def run_hooks() -> None:
        _run_git("read-tree", ledger, cwd=cwd, env=env)
        if "pre-commit" in hooks:
            printed.append(_run_hook("pre-commit", env=env, cwd=cwd))
        if "commit-msg" in hooks:
            message_file.write_text(f"{message}\n", encoding="utf-8")
            _run_hook("commit-msg", str(message_file), env=env, cwd=cwd)
            rewritten.append(message_file.read_text(encoding="utf-8").strip())
            if not rewritten[0]:
                raise GitDomainError("The project's commit-msg hook left the message empty.")

    # HEAD names the working branch while the hooks run; a failure in them has the
    # operation put it back on the ledger, and a server that stops leaves the record.
    pass_ = Operation("milestone-hooks", project_root, cwd)
    pass_.head(f"refs/heads/{working}")
    pass_.call(run_hooks)
    pass_.head(f"refs/heads/{ledger}")
    try:
        pass_.run()
    finally:
        index.unlink(missing_ok=True)
        message_file.unlink(missing_ok=True)
    if rewritten:
        message = rewritten[0]

    rewritten = _unrecorded_project_files(project_root, pipeline_folder, cwd)
    if rewritten:
        commit_save(
            rewritten,
            working,
            cwd=cwd,
            message="Changes made by the project's pre-commit hook",
        )
    return message, bool(printed) and _left_checks_to_ci(printed[0], cwd)


@_serialized_mutation
def commit_milestone(
    message: str,
    project_root: Path,
    version_label: str | None = None,
    cwd: Path | None = None,
    allow_fork: bool = False,
    pipeline_folder: str | None = None,
) -> GitCommitResponse:
    """Promote the ledger's accumulated saves to a milestone on the working
    branch (a real `--no-ff`-shaped merge commit via plumbing), with the
    user's *message* and an optional version-label tag (S7/S18).

    *pipeline_folder* (relative to *project_root*, POSIX) is versioned as a whole:
    its new files join the milestone's sweep, and one too large for version
    history refuses the milestone before anything is recorded.

    Fork-gate (U4/D4): if the working branch is behind/diverged from its canonical
    remote on locally-known refs, a milestone would branch off the shared copy —
    refuse with :class:`GitMilestoneForkError` so the UI can warn, unless
    *allow_fork* is the user's deliberate override. The check is local-only (no
    fetch): the milestone stays instant and a local-only/offline user is never
    blocked (no remote, or an untracked/unknown leg, degrades open)."""
    from haute._git_state import read_working_branch

    _assert_git_repo(cwd)
    working = read_working_branch(project_root)
    if working is None:
        raise GitDomainError("No working branch is set for this project.")
    _assert_no_git_op_in_progress(cwd)

    if not allow_fork:
        leg = divergence_state(working, cwd=cwd)
        if leg is not None and leg.status in ("behind", "diverged"):
            remote = _canonical_remote(cwd) or "the remote"
            behind = leg.behind or 0
            message_text = (
                f"Saving a milestone now will fork '{remote}' — it has {behind} newer "
                f"milestone{'' if behind == 1 else 's'} on this branch that you don't "
                "have yet, so your version would branch off the shared one instead of "
                "building on it. Your work is safe — commit anyway to create a fork, "
                "or catch up first."
            )
            raise GitMilestoneForkError(
                GitMilestoneFork(remote=remote, working=leg, message=message_text)
            )

    # The canvas save immediately preceding this action captures Haute-owned
    # generated files. A project can also have changes to already-tracked files
    # made by dependency tooling or a code editor (uv.lock is a common example),
    # and new files in the pipeline folder, which is versioned as a whole. Fold
    # those into the ledger before creating the milestone so an explicit "Save &
    # commit" leaves the project clean. A new file anywhere else stays untouched
    # and cannot ride into history implicitly, the project's own files apart:
    # every save takes those, and a Commit with no save before it takes them here.
    # The milestone's hook pass below covers them.
    residual = _unrecorded_project_files(project_root, pipeline_folder, cwd)
    sweep = list(dict.fromkeys([*_new_project_files(cwd), *residual]))
    if sweep:
        commit_save(sweep, working, cwd=cwd, message="Updated project files")

    message, checks_left_to_ci = _run_commit_hooks(
        working, message, project_root, pipeline_folder, cwd
    )
    sha = merge_to_working(working, message, tag_label=version_label, cwd=cwd)
    logger.info(
        "milestone_committed",
        working=working,
        sha=sha,
        tag=version_label or "",
        checks_left_to_ci=checks_left_to_ci,
    )
    return GitCommitResponse(
        sha=sha,
        short_sha=sha[:8],
        working_branch=working,
        version_label=version_label,
        checks_left_to_ci=checks_left_to_ci,
    )


@_serialized_mutation
def restore_version(
    sha: str,
    project_root: Path,
    cwd: Path | None = None,
    pipeline_folder: str | None = None,
) -> GitRestoreVersionResponse:
    """Write the version at *sha* back as one new save on the current branch.

    History first, files second. Everything on disk is recorded by the
    milestone's sweep, so nothing the restore replaces is lost; the restore save
    is built from *sha*'s tree with plumbing (one parent, the ledger tip) and the
    ledger advanced by compare-and-swap; only then are the files written. A
    failure writing them leaves the restore in history. No other ref moves and
    the branch is not left, so every later save stays reachable and restoring
    the save before undoes it.

    *sha* must be in the current branch's history: a milestone or a save folded
    into one (reachable from the working tip) or a pending or earlier save
    (reachable from the ledger tip). *pipeline_folder* is as for
    :func:`commit_milestone`."""
    from haute._git_state import read_working_branch

    _assert_git_repo(cwd)
    working = read_working_branch(project_root)
    if working is None:
        raise GitDomainError("No working branch is set for this project.")
    _assert_no_git_op_in_progress(cwd)
    name, email = get_identity(cwd)
    if name is None or email is None:
        raise GitDomainError(
            "Restoring a version needs a git identity. Set your name and email first."
        )
    _validate_ref_name(sha)
    ledger = resolve_ledger(working, cwd=cwd)

    target = _rev_parse(sha, cwd=cwd)
    if target is None:
        raise GitDomainError(f"No commit found for {sha!r}.")
    working_tip = _rev_parse(working, cwd=cwd)
    ledger_tip = _rev_parse(ledger, cwd=cwd)
    if working_tip is None or ledger_tip is None:
        raise GitDomainError(f"Working branch '{working}' does not exist.")
    if not (
        _is_ancestor(target, working_tip, cwd=cwd) or _is_ancestor(target, ledger_tip, cwd=cwd)
    ):
        raise GitDomainError("You can only restore a version from this branch's history.")

    unrecorded = _unrecorded_project_files(project_root, pipeline_folder, cwd)
    target_tree = _tree_of(target, cwd=cwd)
    if not unrecorded and target_tree == _tree_of(ledger_tip, cwd=cwd):
        raise GitDomainError("This is already the current version.")
    if unrecorded:
        # Not the project's own new files: the target holds none of them, so the files
        # written below would remove each one recorded here.
        commit_save(
            unrecorded, working, cwd=cwd, message="Updated project files", project_files=False
        )
        ledger_tip = _run_git("rev-parse", "HEAD", cwd=cwd).strip()

    # A file the target brings back must not overwrite one history does not hold.
    added = _run_git(
        "diff", "--name-only", "--no-renames", "--diff-filter=A", "-z", "HEAD", target, cwd=cwd
    )
    in_the_way = [
        path for path in added.split("\0") if path and os.path.lexists(project_root / path)
    ]
    if in_the_way:
        named = ", ".join(in_the_way[:_IN_THE_WAY_NAMED])
        more = len(in_the_way) - _IN_THE_WAY_NAMED
        raise GitDomainError(
            "Restoring this version would overwrite a file that is not in version history: "
            f"{named}{f' and {more} more' if more > 0 else ''}. Move or rename it first."
        )

    subject = _run_git("log", "-1", "--format=%s", target, cwd=cwd).strip()
    title = f"Restored {target[:8]}: {subject}" if subject else f"Restored {target[:8]}"
    message = f"{title}\n\nRestored-from: {target}"
    restored = _commit_tree(target_tree, ledger_tip, message=message, cwd=cwd)

    # The ledger's advance is the commit point: history holds the restore from
    # then on. HEAD is the ledger, so the files are then brought to it: paths
    # tracked but absent from the restore are removed, and untracked and ignored
    # files, .haute/ among them, are not git's to touch. A file another program
    # holds open cannot be written; the record stays, and Retry writes the rest.
    restore = Operation("restore", project_root, cwd, wipes_caches=True)
    restore.refs({f"refs/heads/{ledger}": restored})
    restore.committed()
    restore.write_files()
    restore.run()

    logger.info("version_restored", working=working, sha=restored, restored_from=target)
    return GitRestoreVersionResponse(
        sha=restored,
        short_sha=restored[:8],
        restored_from=target,
        working_branch=working,
    )


@_serialized_while_interrupted
def retry_interrupted(project_root: Path, cwd: Path | None = None) -> None:
    """Finish the operation that stopped part-way, or put it back, from its record and
    the refs as they are (:func:`haute._git_operation.recover`). Files still held open
    refuse with ``GitFilesInUseError``, a file changed since it stopped is refused by
    name, and refs moved since raise ``GitTransactionError``; the record stays each time."""
    from haute._git_state import read_operation

    _assert_git_repo(cwd)
    if read_operation(project_root) is None:
        return
    _assert_no_git_op_in_progress(cwd)
    recover(project_root, cwd)


@_serialized_mutation
def settle_unrecorded(
    choice: Literal["record", "put-back"],
    files: list[str],
    token: str,
    project_root: Path,
    cwd: Path | None = None,
) -> None:
    """Settle the files an operation that replaces the project's files was refused over
    (:class:`GitUnrecordedFilesError`), as the analyst chose: record them as one save on the
    working branch, with the sweep's message, or put them back as HEAD has them, which
    removes one HEAD does not have (a file copied in where the destination has one).

    Only *files* are touched, and only while they are as they were when the analyst was
    asked (*token*, from the refusal): a choice made after another tab recorded them,
    switched branch or edited them again is refused, nothing touched. The operation asked
    again checks the way once more and names any other file. The route holds the repository
    lock across this and the operation, so nothing lands between them."""
    root = cwd or project_root
    if _unrecorded_token(files, cwd) != token:
        one = len(files) == 1
        raise GitDomainError(
            f"{', '.join(files[:5])}{' and more' if len(files) > 5 else ''} "
            f"{'has' if one else 'have'} changed since you were asked about "
            f"{'it' if one else 'them'}, so nothing was recorded or put back. Look again, "
            "then retry."
        )
    if choice == "record":
        from haute._git_state import read_working_branch

        working = read_working_branch(project_root)
        if working is None:
            raise GitDomainError("No working branch is chosen to record them on.")
        name, email = get_identity(cwd)
        if name is None or email is None:
            raise GitDomainError(
                "Recording them needs a git identity. Set your name and email first."
            )
        _refuse_too_large_for_history(files, root, "try again")
        # Only *files*: the operation asked again replaces the files on disk (a switch, a
        # catch-up), and the project's own new files stay on disk through it.
        commit_save(files, working, cwd=cwd, message="Updated project files", project_files=False)
        return
    literal = [_literal(path) for path in files]
    held = _run_git("ls-tree", "-r", "-z", "--name-only", "HEAD", "--", *literal, cwd=cwd)
    in_head = set(filter(None, held.split("\0")))
    tracked = [path for path in files if path in in_head]
    if tracked:
        _run_git(
            "restore",
            "--source=HEAD",
            "--staged",
            "--worktree",
            "--",
            *map(_literal, tracked),
            cwd=cwd,
        )
    for path in (path for path in files if path not in in_head):
        # Version history has no such file: a staged addition is unstaged, and the file goes.
        _run_git("rm", "--cached", "-q", "--ignore-unmatch", "--", _literal(path), cwd=cwd)
        (root / path).unlink(missing_ok=True)
    logger.info("unrecorded_files_put_back", files=len(files))


def start_from_default(
    name: str,
    remote: str,
    project_root: Path,
    cwd: Path | None = None,
    *,
    prepared: DefaultStart | None = None,
) -> GitCreateWorkingBranchResponse:
    """Start the working branch *name* where *remote*'s default branch is now, and open it.

    The way to the next change once a pull request has merged: the new branch holds what the
    remote's default holds, however the pull request was completed (a squash and a rebase
    leave the branch it came from behind, and a merge commit leaves out a colleague's), so a
    pull request from it merges cleanly. A fork of the current branch cannot reach that
    commit, which is on no local branch's history.

    *prepared* is the prepare half (:func:`prepare_from_default`) the route ran before the
    repository lock; without it the remote is read here, so this is never called under that
    lock without it. The name is checked before the remote is read. The new pair and the
    labels on its line are then one recorded operation with the checkout
    (:func:`create_working_branch` with *start*); the branch left and
    the local default are not touched, a default with no history in common with the project
    starts nothing, and files changed outside Haute are named before any is replaced."""
    from haute._git_remote import prepare_from_default

    _assert_git_repo(cwd)
    _assert_new_branch_name(name, cwd=cwd)
    _validate_ref_name(name)
    _assert_eligible_working(name)
    for taken in (name, ledger_name(name)):
        if _rev_parse(f"refs/heads/{taken}", cwd=cwd) is not None:
            raise GitDomainError(f"Branch '{taken}' already exists.")
    _assert_no_git_op_in_progress(cwd)
    if prepared is None:
        prepared = prepare_from_default(remote, project_root, cwd)
    elif prepared.remote != remote:
        raise GitError("the prepared start is for another remote")
    return create_working_branch(name, project_root, cwd=cwd, switch=True, start=prepared)
