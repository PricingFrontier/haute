"""Repository setup, identity, default branches, and clone preferences."""

from __future__ import annotations

import shutil
import sys
from collections import Counter
from collections.abc import Mapping
from pathlib import Path

from haute._git_core import (
    GitDomainError,
    GitError,
    _assert_eligible_working,
    _assert_git_repo,
    _assert_new_branch_name,
    _assert_no_git_op_in_progress,
    _assert_way_clear,
    _clear_content_caches,
    _commit_tree,
    _get_current_branch,
    _is_ancestor,
    _ledger_or_branch_sha,
    _list_branches_with_tips,
    _refuse_too_large_for_history,
    _rev_parse,
    _run_git,
    _run_git_ok,
    _serialized_mutation,
    _serialized_while_interrupted,
    _tree_of,
    _validate_ref_name,
    is_eligible_working_branch,
    ledger_name,
    stage_paths,
)
from haute._git_operation import Operation
from haute._gitignore_guard import ensure_gitignore_guards
from haute._logging import get_logger

# The command core is the sole process boundary.  Its helpers are imported
# explicitly into this domain's namespace so extracted functions retain their
# original signatures and semantics without a facade dependency.
from haute._project_context import current_project
from haute.schemas import GitPrefs, GitSetIdentityResponse, GitSetWorkingBranchResponse

logger = get_logger(component="git")

__all__ = [
    "resolve_ledger",
    "ensure_repo",
    "get_identity",
    "set_identity",
    "set_working_branch",
    "get_prefs",
    "set_prefs",
]

_SEED_PATHSPECS: tuple[str, ...] = (
    "haute.toml",
    "pyproject.toml",
    "uv.lock",
    # The Python uv runs, in a project's GitHub jobs as on the analyst's machine.
    ".python-version",
    ".gitignore",
    # The line endings every checkout takes, the hook's among them (specs/cli).
    ".gitattributes",
    ".env.example",
    # The connections the team shares (specs/workbench), which hold no secret.
    "connections.toml",
    "*.py",
    "*.haute.json",
    "config/",
    "*/config/*",
    # The workbench's form folder (specs/workbench), in the pipeline folder or, for a
    # pipeline at the root, at the root.
    "workbench/",
    "*/workbench/*",
    "prompts/",
    "tests/",
    ".githooks/",
    ".github/",
    ".gitlab-ci.yml",
    "azure-pipelines.yml",
)
# Files that mark a folder as a Python environment, whatever the folder is called.
_ENVIRONMENT_MARKERS = ("pyvenv.cfg", "conda-meta/history")
# More files than a project's first version plausibly holds: the seed is refused, naming
# the folder most of them are in, rather than a copied package made permanent history.
_SEED_FILE_LIMIT = 1_000
_PREF_SKIP_SWITCH_CONFIRM = "skipSwitchConfirm"


def _on_first_parent(working: str, commit: str, cwd: Path | None = None) -> bool:
    """Whether *commit* sits on *working*'s first-parent (milestone) chain."""
    ok, raw = _run_git_ok("rev-list", "--first-parent", working, cwd=cwd)
    return ok and commit in raw.split()


def _crystallize_milestone(anchor: str, save: str, name: str, cwd: Path | None = None) -> str:
    """An anchoring milestone for a new branch forked at a *save*: a real merge
    commit (parents = the milestone the save came after + the save) carrying the
    save's tree, so the new branch opens at a clean milestone capturing that state."""
    tree = _tree_of(save, cwd=cwd)
    msg = f"Start {name} from save {save[:8]}"
    return _commit_tree(tree, anchor, save, message=msg, cwd=cwd)


def _folding_anchor(working_tip: str, save: str, cwd: Path | None = None) -> str:
    """The milestone a *save* folded into a milestone came after: the first parent
    of the oldest milestone on *working_tip*'s spine the save is an ancestor of.
    Anchoring there keeps the new branch's milestones in the order the work was
    done, never under milestones recorded after the save."""
    spine = _run_git("rev-list", "--first-parent", working_tip, cwd=cwd).split()
    folding: int | None = None
    for index, milestone in enumerate(spine):
        if not _is_ancestor(save, milestone, cwd=cwd):
            break
        folding = index
    if folding is None or folding + 1 >= len(spine):
        raise GitDomainError(f"Save {save[:8]} is not folded into a milestone of this branch.")
    return spine[folding + 1]


def _branch_start(branch: str, cwd: Path | None = None) -> str | None:
    """Where an adopt-created *branch* starts when HEAD is a save: an anchoring
    milestone for it, so the new branch's first-parent chain holds milestones
    only. None (start at HEAD) when HEAD is a milestone of a working branch or a
    commit no working branch's ledger holds."""
    head = _rev_parse("HEAD", cwd=cwd)
    if head is None:
        return None
    tips = _list_branches_with_tips(cwd)[1]
    pairs = sorted(
        (name, tip, tips[ledger_name(name)])
        for name, tip in tips.items()
        if is_eligible_working_branch(name) and ledger_name(name) in tips
    )
    if any(_on_first_parent(working, head, cwd=cwd) for working, _, _ in pairs):
        return None
    for _working, working_tip, ledger_tip in pairs:
        if _is_ancestor(head, working_tip, cwd=cwd):
            return _crystallize_milestone(
                _folding_anchor(working_tip, head, cwd=cwd), head, branch, cwd=cwd
            )
        if _is_ancestor(head, ledger_tip, cwd=cwd):
            return _crystallize_milestone(working_tip, head, branch, cwd=cwd)
    return None


@_serialized_mutation
def resolve_ledger(working: str, cwd: Path | None = None) -> str:
    """Find-or-create the ledger for *working* and check it out (HEAD-on-ledger).

    Lazy spawn: the ledger is created at the working branch's current tip on
    first use. Returns the ledger branch name.

    Only from the working branch itself, where the ledger's checkout changes no file: a
    checkout anywhere else (another branch, a detached HEAD) is one the analyst moved the
    project to, in a terminal or through another tab, and a save never checks out a branch
    they left, so it is refused naming where the project is.
    """
    _assert_git_repo(cwd)
    _validate_ref_name(working)
    _assert_eligible_working(working)

    if _rev_parse(working, cwd=cwd) is None:
        raise GitDomainError(f"Working branch '{working}' does not exist.")
    current = _get_current_branch(cwd)
    if current not in (working, ledger_name(working)):
        raise GitDomainError(_checkout_elsewhere(current, working))

    opening = Operation("open-ledger", cwd or current_project().root, cwd)
    ledger = _open_ledger(opening, working)
    opening.run()
    return ledger


def _checkout_elsewhere(current: str, working: str) -> str:
    """Where the project is checked out, when it is on neither *working* nor its ledger."""
    where = "an earlier version (a detached HEAD)" if current == "HEAD" else f"'{current}'"
    return (
        f"The project is checked out on {where}, not on '{working}', so nothing was recorded "
        f"on '{working}'. Go back to '{working}', or make {where} the working branch."
    )


def _open_ledger(operation: Operation, working: str) -> str:
    """Add the steps that put HEAD on *working*'s ledger to *operation*: the ledger
    spawned at the working branch's tip when there is none, then its checkout. Each is
    a step only when it changes something. Returns the ledger's name."""
    ledger = ledger_name(working)
    if operation.value(f"refs/heads/{ledger}") is None:
        operation.refs({f"refs/heads/{ledger}": operation.ref(f"refs/heads/{working}")})
        logger.info("ledger_spawned", working=working, ledger=ledger)
    operation.checkout(ledger)
    return ledger


def ensure_repo(cwd: Path | None = None) -> None:
    """Assert we're in a git repo."""
    _assert_git_repo(cwd)


def get_identity(cwd: Path | None = None) -> tuple[str | None, str | None]:
    """Return (user_name, user_email) from git config, each None when unset."""
    ok_name, name = _run_git_ok("config", "user.name", cwd=cwd)
    ok_email, email = _run_git_ok("config", "user.email", cwd=cwd)
    return (
        name.strip() if ok_name and name.strip() else None,
        email.strip() if ok_email and email.strip() else None,
    )


@_serialized_while_interrupted
def set_identity(
    user_name: str,
    user_email: str,
    set_global: bool = False,
    cwd: Path | None = None,
) -> GitSetIdentityResponse:
    """Set git commit identity, repo-local by default (or global on request)."""
    _assert_git_repo(cwd)
    name = user_name.strip()
    email = user_email.strip()
    if not name or not email:
        raise GitDomainError("Both a name and an email are required.")

    scope_flag = "--global" if set_global else "--local"
    # These are plain config values, not refs, so _validate_ref_name does not
    # apply — but reject ALL control characters defensively (newlines and other
    # C0/DEL chars would corrupt the git config file or inject extra lines).
    if any(ord(c) < 0x20 or ord(c) == 0x7F for c in name + email):
        raise GitDomainError("Name and email must not contain control characters.")

    _run_git("config", scope_flag, "user.name", name, cwd=cwd)
    _run_git("config", scope_flag, "user.email", email, cwd=cwd)
    logger.info("git_identity_set", scope="global" if set_global else "local")
    return GitSetIdentityResponse(
        user_name=name, user_email=email, scope="global" if set_global else "local"
    )


@_serialized_mutation
def set_working_branch(
    branch: str,
    project_root: Path,
    create: bool = False,
    cwd: Path | None = None,
    start: str | None = None,
    labels: Mapping[str, str | None] | None = None,
) -> GitSetWorkingBranchResponse:
    """Adopt *branch* as this clone's working branch.

    *start* is a commit a created branch starts at (a remote's default), and *labels* the
    version-label ref updates that come with it, made in the same recorded operation.

    Validates eligibility, optionally creates the branch off current HEAD,
    spawns + checks out its ledger (HEAD-on-ledger, S10), and records the
    association. The startup modal's confirm and the save-gate both land here.

    When *create=True* and the repo has no commits yet (unborn HEAD), a root
    commit is seeded on the current branch first so the new branch forks off a
    real ref.  The create path is all-or-nothing: a failure after the branch is
    created restores HEAD and deletes the half-created branch.
    """
    _assert_git_repo(cwd)
    if (start is not None or labels) and not create:
        raise GitDomainError("A start commit is only for a branch being created.")
    if create:
        _assert_new_branch_name(branch, cwd=cwd)
    _validate_ref_name(branch)
    _assert_eligible_working(branch)
    _install_project_hook(project_root, cwd)

    exists = _rev_parse(branch, cwd=cwd) is not None
    if create:
        if exists:
            raise GitDomainError(f"Branch '{branch}' already exists.")

        # Unborn-repo seeding: when HEAD has no commits yet, plant a root commit
        # on the canonical default branch so the working branch can fork off a
        # real ref.  The root commit is a permanent, legitimate state — a retry
        # after a partial failure simply takes the normal (born) code path.
        #
        # The root commit lands on the branch Haute's GitHub and Azure DevOps CI
        # publish from, whatever the unborn HEAD is called: "master" from Git for
        # Windows' init.defaultBranch or a clone of an empty repository, or
        # "initial-branch" left by a prior failed attempt. Never on the branch about
        # to be created.
        if start is None and _rev_parse("HEAD", cwd=cwd) is None:
            from haute._scaffold import CI_PUBLISH_BRANCH

            current_unborn = _get_current_branch(cwd)
            default = CI_PUBLISH_BRANCH
            # A born default can only coexist with an unborn HEAD of another name via
            # `git checkout --orphan` outside haute; the rename would then collide, so
            # surface a clear domain error rather than a raw git one.
            if current_unborn != default and _rev_parse(default, cwd=cwd) is not None:
                raise GitDomainError(
                    "Cannot seed the initial commit: HEAD is on an unborn branch "
                    f"but '{default}' already exists."
                )

            # Seed staging is defence-in-depth: a file
            # enters the root commit only by matching a haute-owned pathspec
            # (_SEED_PATHSPECS, the permit gate) AND surviving the .gitignore
            # guard entries (the deny gate). `haute init` writes the guards,
            # but a foreign `git init` repo carries no such guarantee — assert
            # them here, or the seed publishes .env into history and commits
            # .haute/ (the clone-lockout class).
            toplevel = Path(_run_git("rev-parse", "--show-toplevel", cwd=cwd).strip())
            ensure_gitignore_guards(toplevel)
            # Pre-staged index content bypasses .gitignore and would ride into
            # the commit unstaged-checks notwithstanding; start from an empty
            # index so the two gates alone decide what enters the root commit.
            # --cached leaves the working tree untouched; -f covers
            # stage-vs-disk mismatches.
            _run_git("rm", "-r", "-f", "-q", "--cached", "--ignore-unmatch", "--", ".", cwd=cwd)
            # Nothing can later take a file out of the root commit's history: the list
            # refuses a first version no project holds before anything is staged.
            seed_files = _first_version_files(cwd, staged=False, retry="try again")
            if seed_files:
                # :(literal) so a filename containing glob characters cannot
                # re-expand into a broader pathspec at add time.
                stage_paths(seed_files, cwd)
            # The staged index is the root commit's tree, the empty one when nothing
            # was staged, so the model is consistent either way. Haute's own commit, as
            # a save is: the project's hooks run at a milestone.
            tree = _run_git("write-tree", cwd=cwd)
            try:
                root = _commit_tree(tree, message="Initial commit", cwd=cwd)
            except GitError as exc:
                stderr = str(exc)
                if any(
                    kw in stderr
                    for kw in (
                        "Author identity unknown",
                        "Please tell me who you are",
                        "user.email",
                        "user.name",
                    )
                ):
                    raise GitDomainError(
                        "Cannot create the initial commit: set your git name and email first."
                    ) from exc
                raise
            # The seed is permanent once made, whatever the pair creation below does.
            seed = Operation("seed", project_root, cwd)
            if default != current_unborn:
                seed.head(f"refs/heads/{default}")
            seed.refs({f"refs/heads/{default}": root})
            seed.run()
            _clear_content_caches()

        # A branch made from a save opens at an anchoring milestone (same tree, so
        # the checkout changes no file and carries uncommitted edits across). The
        # pair is one operation, put back whole on any failure, so a retry is not
        # blocked by a half-created branch or an orphaned ledger.
        if start is None:
            start = _branch_start(branch, cwd=cwd) or _run_git("rev-parse", "HEAD", cwd=cwd)
        else:
            # A remote's default (``from_remote``): its checkout replaces the files.
            _assert_no_git_op_in_progress(cwd)
            _assert_way_clear(f"opening '{branch}'", start, cwd, leaving=True)
        creation = Operation("create-branch", project_root, cwd)
        creation.refs(
            {
                f"refs/heads/{branch}": start,
                f"refs/heads/{ledger_name(branch)}": start,
                **(labels or {}),
            }
        )
        creation.checkout(ledger_name(branch))
        creation.working_branch(branch)
        creation.run()
    else:
        tip = _rev_parse(branch, cwd=cwd)
        if tip is None:
            raise GitDomainError(f"Branch '{branch}' does not exist.")
        # The checkout of the branch's ledger (its working tip before it spawns) replaces
        # the files; adopting the branch the project is already on replaces none.
        destination = _rev_parse(ledger_name(branch), cwd=cwd) or tip
        on = _get_current_branch(cwd) in (branch, ledger_name(branch))
        _assert_way_clear(f"switching to '{branch}'", destination, cwd, leaving=not on)
        # One operation: the ledger spawned if there is none, its checkout and the
        # recorded working branch, put back whole on any failure.
        selection = Operation("select-branch", project_root, cwd)
        _open_ledger(selection, branch)
        selection.working_branch(branch)
        selection.run()

    logger.info("working_branch_set", branch=branch, created=create)

    return GitSetWorkingBranchResponse(
        working_branch=branch,
        state="ready",
        last_save_sha=_ledger_or_branch_sha(branch, cwd=cwd),
    )


def _install_project_hook(project_root: Path, cwd: Path | None) -> None:
    """Install the project's ``.githooks/pre-commit``, which ``haute init`` scaffolds and the
    repository tracks, where git runs hooks, when nothing is there: a clone carries no
    ``.git/hooks``. A hook already there, or a ``core.hooksPath`` the analyst set, is left
    alone."""
    source = project_root / ".githooks" / "pre-commit"
    if not source.is_file():
        return
    configured, _ = _run_git_ok("config", "--get", "core.hooksPath", cwd=cwd)
    if configured:
        return
    target = (cwd or current_project().root) / _run_git(
        "rev-parse", "--git-path", "hooks/pre-commit", cwd=cwd
    )
    if target.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    # git on Windows runs a hook whatever its mode bits say.
    if sys.platform != "win32":
        target.chmod(0o755)
    logger.info("project_hook_installed", hook="pre-commit")


def _first_version_files(cwd: Path | None, *, staged: bool, retry: str) -> list[str]:
    """The files of a project's first version, as git spells them from *cwd*: the one list
    both ways of making it read, the root commit seeded in a repository with no commit and
    the first Commit of a project in a repository that already had history
    (``_git_transactions._first_version_owed``), so neither leaves a file the other takes.

    A file enters by matching a Haute-owned pathspec (``_SEED_PATHSPECS``, the permit gate)
    and surviving the ignore rules (the deny gate), outside every Python environment below
    the project's top level. *staged* adds the files staged as additions and never
    committed, which needs a HEAD to compare with: ``haute init`` stages the hook it writes,
    executable. More files than a project holds, or one too large for version history, is
    refused before anything is recorded; *retry* ends the second refusal ("try again").
    """
    listed = _run_git(
        "ls-files", "--others", "--exclude-standard", "-z", "--", *_SEED_PATHSPECS, cwd=cwd
    ).split("\0")
    if staged:
        # From *cwd*, as ls-files names the untracked ones: a diff names its paths from the
        # repository's root, which the project may sit below.
        added = _run_git(
            "diff",
            "--cached",
            "--name-only",
            "--relative",
            "--no-renames",
            "--diff-filter=A",
            "-z",
            "HEAD",
            "--",
            *_SEED_PATHSPECS,
            cwd=cwd,
        ).split("\0")
        # The deny gate, for a file staged by hand before a rule ignored it.
        ignored = set(
            _run_git(
                "ls-files",
                "--cached",
                "--ignored",
                "--exclude-standard",
                "-z",
                "--",
                *_SEED_PATHSPECS,
                cwd=cwd,
            ).split("\0")
        )
        listed += [path for path in added if path not in ignored]
    files = _outside_environments(list(dict.fromkeys(path for path in listed if path)), cwd)
    _refuse_implausible_seed(files)
    _refuse_too_large_for_history(files, cwd or current_project().root, retry)
    return files


def _outside_environments(paths: list[str], cwd: Path | None) -> list[str]:
    """*paths* without those inside a Python environment below the project's top level: a
    folder holding a venv's ``pyvenv.cfg`` or a conda environment's ``conda-meta``. A marker
    counts whether or not an ignore rule hides it, since the environment's files may not be,
    and whether or not it is staged, as a first Commit can find one."""
    listed = _run_git(
        "ls-files",
        "--others",
        "--cached",
        "-z",
        "--",
        *[f":(glob)**/{marker}" for marker in _ENVIRONMENT_MARKERS],
        cwd=cwd,
    )
    environments: list[str] = []
    for marker_path in filter(None, listed.split("\0")):
        marker = next(m for m in _ENVIRONMENT_MARKERS if marker_path.endswith(m))
        folder = marker_path[: -len(marker)]
        # One at the top level is the project folder itself, for the size refusal to name.
        if folder:
            environments.append(folder)
    return [path for path in paths if not path.startswith(tuple(environments))]


def _refuse_implausible_seed(paths: list[str]) -> None:
    if len(paths) <= _SEED_FILE_LIMIT:
        return
    folders = Counter(path.split("/", 1)[0] + "/" if "/" in path else "" for path in paths)
    folder, held = folders.most_common(1)[0]
    if folder:
        where = f"in '{folder}'"
        remedy = "move that folder out of the project or add it to .gitignore"
    else:
        where = "at the project's top level"
        remedy = "move what is not the project's out of it or add it to .gitignore"
    raise GitDomainError(
        f"The first version of this project would hold {len(paths):,} files, {held:,} of "
        f"them {where}. That is more than a project holds: {remedy}, then try again."
    )


def get_prefs(project_root: Path) -> GitPrefs:
    """This clone's local UI preferences (defaults when unset/malformed)."""
    from haute._git_state import read_prefs

    raw = read_prefs(project_root)
    return GitPrefs(skip_switch_confirm=bool(raw.get(_PREF_SKIP_SWITCH_CONFIRM, False)))


@_serialized_while_interrupted
def set_prefs(prefs: GitPrefs, project_root: Path) -> GitPrefs:
    """Persist this clone's local UI preferences; returns the stored state."""
    from haute._git_state import write_pref

    write_pref(project_root, _PREF_SKIP_SWITCH_CONFIRM, prefs.skip_switch_confirm)
    return prefs
