"""Bringing in the latest commit of a remote's default (specs/git-integration "Bringing in the
latest default", low-level "Bring in: the check", "The merge plan", "Bring in").

The merge is made in git's object store (``merge-tree``), never in the working tree. It is
recorded as one save on the ledger (one parent) and one milestone with three parents: the
previous milestone, that save, and the default's commit. A file git cannot merge is a whole-
version choice; the pipelines, when git cannot merge one of their files or the merge does
not load, are merged node by node (``_pipeline_merge``) and written as a Haute save writes
them, by the save, in a scratch copy of the project.
"""

from __future__ import annotations

import functools
import json
import posixpath
import re
import shutil
import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from haute._git_core import (
    GitDomainError,
    GitError,
    GitMergeUnloadableError,
    GitPendingSavesError,
    _assert_git_repo,
    _assert_no_git_op_in_progress,
    _assert_way_clear,
    _commit_tree,
    _fetch_refs,
    _get_current_branch,
    _is_ancestor,
    _leg_between,
    _merge_base,
    _read_tracking,
    _rev_parse,
    _run_git,
    _run_git_process,
    _serialized_mutation,
    fetch_lock,
    ledger_name,
    tracking_snapshot,
)
from haute._git_history import archive_commit
from haute._git_operation import Operation
from haute._git_remote import _configured, _refresh_failed, labels_to_adopt, remote_default
from haute._git_setup import _checkout_elsewhere, get_identity
from haute._logging import get_logger
from haute._pipeline_merge import (
    PipelineSetMerge,
    Take,
    merge_pipelines,
    pipeline_set_paths,
    read_version,
)
from haute._project_context import current_project
from haute._types import PipelineGraph
from haute.schemas import (
    GitBringInCheck,
    GitBringInRequest,
    GitBringInResponse,
    GitConflictFile,
    GitConflictSide,
    GitIncomingCommit,
    GitMergeConflict,
    GitMergeProblem,
)

logger = get_logger(component="git")

__all__ = [
    "BringInSnapshot",
    "bring_in",
    "check_bring_in",
    "prepare_bring_in",
    "same_as_checked",
    "snapshot_for_bring_in",
]

FileState = Literal["changed", "added", "deleted"]
#: ``merge-tree --write-tree --messages -z`` gives each conflict's paths and type from here.
MERGE_TREE_GIT = (2, 40)
TEXT_LIMIT = 256 * 1024
INCOMING_LIMIT = 200
_ZERO = "0" * 40


@dataclass(frozen=True)
class BringInSnapshot:
    """The remote's tips a bring-in acts on: its default's and the working pair's, read in
    one picture under the fetch lock before the repository lock is taken."""

    remote: str
    default: str
    working: str
    tips: dict[str, str | None]

    @property
    def default_tip(self) -> str | None:
        return self.tips.get(self.default)


@functools.cache
def _git_version() -> tuple[int, ...]:
    raw = _run_git("version").strip()
    found = re.search(r"(\d+)\.(\d+)", raw)
    return (int(found.group(1)), int(found.group(2))) if found else (0, 0)


def _require_merge_tree(default: str) -> None:
    if _git_version() < MERGE_TREE_GIT:
        raise GitDomainError(
            f"Bringing in {default} needs git 2.40 or later. Update git, then try again."
        )


def _recorded_working(project_root: Path) -> str:
    from haute._git_state import read_working_branch

    working = read_working_branch(project_root)
    if working is None:
        raise GitDomainError("No working branch is set for this clone.")
    return working


def prepare_bring_in(remote: str, project_root: Path, cwd: Path | None = None) -> BringInSnapshot:
    """The prepare half of the Check, before the repository lock: the remote's default,
    the authoritative fetch of its branches and labels, then the snapshot."""
    _assert_git_repo(cwd)
    _configured(remote, cwd)
    working = _recorded_working(project_root)
    default = remote_default(remote, project_root, cwd)
    _require_merge_tree(default)
    with fetch_lock():
        if not _fetch_refs(remote, cwd=cwd):
            raise _refresh_failed(remote)
        tips = _read_tracking(remote, [default, working, ledger_name(working)], cwd)
    if tips[default] is None:
        raise GitDomainError(f"'{remote}' has no {default} any more. Check again.")
    return BringInSnapshot(remote=remote, default=default, working=working, tips=tips)


def snapshot_for_bring_in(
    remote: str, default: str, working: str, cwd: Path | None = None
) -> BringInSnapshot:
    """The prepare half of the Bring in, before the repository lock: the working pair's tips
    as the Check's fetch left them, no fetch."""
    _configured(remote, cwd)
    tips = tracking_snapshot(remote, [working, ledger_name(working)], cwd)
    return BringInSnapshot(remote=remote, default=default, working=working, tips=tips)


def _preconditions(
    snapshot: BringInSnapshot, project_root: Path, cwd: Path | None
) -> tuple[str, str]:
    """Checks 2 to 4: the working tip and the ledger's (the working tip with no ledger),
    or the refusal."""
    _assert_no_git_op_in_progress(cwd)
    working = snapshot.working
    if _recorded_working(project_root) != working:
        raise GitDomainError(f"'{working}' changed since you checked. Check again.")
    ledger = ledger_name(working)
    current = _get_current_branch(cwd)
    if current not in (working, ledger):
        raise GitDomainError(_checkout_elsewhere(current, working))
    w_tip = _rev_parse(f"refs/heads/{working}", cwd=cwd)
    if w_tip is None:
        raise GitDomainError(f"Working branch '{working}' does not exist.")
    l_ref = _rev_parse(f"refs/heads/{ledger}", cwd=cwd)
    l_tip = l_ref or w_tip
    if not _is_ancestor(l_tip, w_tip, cwd=cwd):
        raise GitPendingSavesError(
            f"Commit your saves as a milestone before bringing in {snapshot.default}."
        )
    legs = (
        _leg_between(w_tip, snapshot.tips.get(working), cwd),
        _leg_between(l_ref, snapshot.tips.get(ledger), cwd) if l_ref is not None else None,
    )
    statuses = {leg.status for leg in legs if leg is not None}
    behind_words = (
        f"'{snapshot.remote}' has changes to '{working}' that this project does not have."
    )
    if "diverged" in statuses or ("behind" in statuses and "ahead" in statuses):
        raise GitDomainError(f"{behind_words} Spin off a copy first.")
    if "behind" in statuses:
        raise GitDomainError(f"{behind_words} Catch up first.")
    return w_tip, l_tip


# ---------------------------------------------------------------------------
# merge-tree
# ---------------------------------------------------------------------------


@dataclass
class _MergeTree:
    tree: str
    # path -> stage -> (mode, oid), for each unmerged entry.
    unmerged: dict[str, dict[int, tuple[str, str]]] = field(default_factory=dict)
    # Each CONFLICT record's paths.
    records: list[list[str]] = field(default_factory=list)


def _merge_tree(ours: str, theirs: str, cwd: Path | None) -> _MergeTree:
    result = _run_git_process(
        "merge-tree",
        "--write-tree",
        "--messages",
        "-z",
        ours,
        theirs,
        binary=True,
        cwd=cwd or current_project().root,
    )
    if result.returncode not in (0, 1):
        logger.warning("git_merge_tree_failed", stderr=result.stderr.decode(errors="replace"))
        raise GitError("git merge-tree failed")
    fields = result.stdout.decode("utf-8", errors="surrogateescape").split("\0")
    merged = _MergeTree(tree=fields[0])
    at = 1
    while at < len(fields) and fields[at]:
        meta, _, path = fields[at].partition("\t")
        mode, oid, stage = meta.split(" ")
        merged.unmerged.setdefault(path, {})[int(stage)] = (mode, oid)
        at += 1
    at += 1  # the empty field before the messages
    while at < len(fields) and fields[at]:
        count = int(fields[at])
        paths = fields[at + 1 : at + 1 + count]
        kind = fields[at + 1 + count]
        message = fields[at + 2 + count]
        at += count + 3
        if kind.startswith("CONFLICT"):
            merged.records.append(paths)
        logger.info("git_merge_tree_message", kind=kind, message=message.strip())
    if result.returncode == 1 and not merged.records and not merged.unmerged:
        raise GitError("git merge-tree reported a conflict it did not name")
    return merged


# ---------------------------------------------------------------------------
# Trees and blobs
# ---------------------------------------------------------------------------


def _entries(tree_ish: str, paths: list[str], cwd: Path | None) -> dict[str, tuple[str, str]]:
    if not paths:
        return {}
    raw = _run_git(
        "ls-tree", "-z", "--full-tree", tree_ish, "--", *(f":(literal){p}" for p in paths), cwd=cwd
    )
    entries: dict[str, tuple[str, str]] = {}
    for record in raw.split("\0"):
        if not record:
            continue
        meta, _, path = record.partition("\t")
        mode, _kind, oid = meta.split(" ")
        entries[path] = (mode, oid)
    return entries


def _blob(oid: str, cwd: Path | None) -> bytes:
    result = _run_git_process(
        "cat-file", "blob", oid, binary=True, cwd=cwd or current_project().root
    )
    if result.returncode != 0:
        raise GitError("git could not read a blob")
    return result.stdout


def _file_side(
    path: str, entry: tuple[str, str] | None, base: tuple[str, str] | None, cwd: Path | None
) -> GitConflictFile:
    if entry is None:
        return GitConflictFile(path=path, state="deleted")
    state: FileState = "added" if base is None else "changed"
    content = _blob(entry[1], cwd)
    if b"\0" in content[:8000]:
        return GitConflictFile(path=path, state=state, binary=True)
    if len(content) > TEXT_LIMIT:
        return GitConflictFile(path=path, state=state, too_large=True)
    return GitConflictFile(path=path, state=state, text=content.decode("utf-8", errors="replace"))


@contextmanager
def _scratch_index(cwd: Path | None) -> Iterator[dict[str, str]]:
    root = cwd or current_project().root
    index = root / _run_git("rev-parse", "--git-path", "haute-merge.index", cwd=cwd)
    try:
        yield {"GIT_INDEX_FILE": str(index)}
    finally:
        index.unlink(missing_ok=True)


def _index_record(path: str, entry: tuple[str, str] | None) -> str:
    """One ``update-index --index-info`` record: the path at its mode and blob, or (mode 0)
    removed."""
    mode, oid = entry if entry is not None else ("0", _ZERO)
    return f"{mode} {oid}\t{path}"


def _tree_with(
    base_tree: str, entries: Mapping[str, tuple[str, str] | None], cwd: Path | None
) -> str:
    """*base_tree* with each path set to its ``(mode, oid)``, or removed for None."""
    records = [_index_record(path, entries[path]) for path in sorted(entries)]
    with _scratch_index(cwd) as env:
        _run_git("read-tree", base_tree, cwd=cwd, env=env)
        if records:
            _run_git(
                "update-index",
                "-z",
                "--index-info",
                cwd=cwd,
                env=env,
                input_text="".join(f"{r}\0" for r in records),
            )
        staged = _run_git("ls-files", "-z", "--stage", cwd=cwd, env=env)
        if any(
            line.split(" ")[2].startswith(("1\t", "2\t", "3\t"))
            for line in staged.split("\0")
            if line
        ):
            raise GitError("the merged tree kept an unmerged entry")
        return _run_git("write-tree", cwd=cwd, env=env).strip()


@contextmanager
def _materialised(tree_ish: str, cwd: Path | None) -> Iterator[Path]:
    folder = Path(tempfile.mkdtemp(prefix="haute-merge-"))
    try:
        archive_commit(tree_ish, folder, cwd=cwd, raw=True)
        # A project is a folder in a git repository: the parser finds a submodel's
        # project by it. An empty one, which a save there records nothing in.
        _run_git("init", "-q", str(folder), cwd=cwd)
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


# ---------------------------------------------------------------------------
# The plan
# ---------------------------------------------------------------------------


@dataclass
class _FileConflict:
    id: str
    paths: list[str]
    ours: dict[str, tuple[str, str]]
    theirs: dict[str, tuple[str, str]]


@dataclass
class _Plan:
    ours: str
    theirs: str
    tree: str
    files: list[_FileConflict]
    set_paths: set[str]
    pipelines: PipelineSetMerge | None
    ours_entries: dict[str, tuple[str, str]]
    conflicts: list[GitMergeConflict]

    def conflict_ids(self) -> set[str]:
        return {c.id for c in self.conflicts}


def _plan_merge(ours: str, theirs: str, cwd: Path | None) -> _Plan:
    """The merge of *ours* (the working tip) and *theirs* (the default's commit): a pure
    function of the two commits, so the Bring in computes the same conflicts again."""
    base = _merge_base(ours, theirs, cwd=cwd)
    if base is None:
        raise GitDomainError("The two versions share no history.")
    merged = _merge_tree(ours, theirs, cwd)
    with (
        _materialised(base, cwd) as b_dir,
        _materialised(ours, cwd) as o_dir,
        _materialised(theirs, cwd) as t_dir,
    ):
        versions = [read_version(d) for d in (b_dir, o_dir, t_dir)]
        set_paths = set().union(
            *(
                pipeline_set_paths(d, g)
                for d, g in zip((b_dir, o_dir, t_dir), versions, strict=True)
            )
        )

    groups: list[set[str]] = []
    for paths in merged.records:
        if not paths:
            raise GitError("git merge-tree reported a conflict naming no path")
        group = set(paths)
        for other in [g for g in groups if g & group]:
            groups.remove(other)
            group |= other
        groups.append(group)
    named = set().union(*groups) if groups else set()
    groups.extend({path} for path in merged.unmerged if path not in named)
    in_pipelines = any(group & set_paths for group in groups)
    file_groups = [sorted(group) for group in groups if not group & set_paths]

    every_path = sorted(set_paths | {p for file_group in file_groups for p in file_group})
    ours_entries = _entries(ours, every_path, cwd)
    theirs_entries = _entries(theirs, every_path, cwd)
    base_entries = _entries(base, every_path, cwd)
    for file_group in file_groups:
        for path in file_group:
            if path not in ours_entries and path not in theirs_entries and path not in base_entries:
                raise GitError(f"git merge-tree named a path no version has: {path}")

    pipelines: PipelineSetMerge | None = None
    if (
        in_pipelines
        or _provisional_problem(merged.tree, file_groups, ours_entries, set_paths, cwd) is not None
    ):
        pipelines = merge_pipelines(*versions)

    files = [
        _FileConflict(
            id="file:" + "\0".join(group),
            paths=group,
            ours={p: ours_entries[p] for p in group if p in ours_entries},
            theirs={p: theirs_entries[p] for p in group if p in theirs_entries},
        )
        for group in file_groups
    ]
    conflicts = [
        GitMergeConflict(
            id=f.id,
            kind="file",
            label=", ".join(f.paths),
            yours=GitConflictSide(
                state=_group_state(f.paths, f.ours, base_entries),
                files=[_file_side(p, f.ours.get(p), base_entries.get(p), cwd) for p in f.paths],
            ),
            theirs=GitConflictSide(
                state=_group_state(f.paths, f.theirs, base_entries),
                files=[_file_side(p, f.theirs.get(p), base_entries.get(p), cwd) for p in f.paths],
            ),
        )
        for f in files
    ]
    if pipelines is not None:
        conflicts = [*pipelines.conflicts, *conflicts]
    return _Plan(ours, theirs, merged.tree, files, set_paths, pipelines, ours_entries, conflicts)


def _group_state(
    paths: list[str], side: Mapping[str, tuple[str, str]], base: Mapping[str, tuple[str, str]]
) -> FileState:
    if not any(p in side for p in paths):
        return "deleted"
    if not any(p in base for p in paths):
        return "added"
    return "changed"


def _with_ours(
    tree: str,
    file_groups: list[list[str]],
    ours_entries: Mapping[str, tuple[str, str]],
    set_paths: set[str],
    cwd: Path | None,
    *,
    pipeline_set_from_ours: bool,
) -> str:
    """*tree* with each conflicted file taken from ours, never git's provisional blob, and,
    with *pipeline_set_from_ours*, every pipeline file as ours has it (the save then writes
    the merged pipelines over them)."""
    paths = {p for group in file_groups for p in group}
    if pipeline_set_from_ours:
        paths |= set_paths
    return _tree_with(tree, {p: ours_entries.get(p) for p in paths}, cwd)


def _provisional_problem(
    tree: str,
    file_groups: list[list[str]],
    ours_entries: Mapping[str, tuple[str, str]],
    set_paths: set[str],
    cwd: Path | None,
) -> tuple[str, str] | None:
    """Whether git's clean merge of the pipelines loads, the file conflicts taken from ours."""
    probe = _with_ours(
        tree, file_groups, ours_entries, set_paths, cwd, pipeline_set_from_ours=False
    )
    with _materialised(probe, cwd) as folder:
        try:
            read_version(folder)
        except GitMergeUnloadableError as exc:
            return exc.path, exc.problem
    return None


# ---------------------------------------------------------------------------
# The result
# ---------------------------------------------------------------------------


def _merged_tree(
    plan: _Plan,
    choices: Mapping[str, Take],
    whole: Take | None,
    cwd: Path | None,
) -> str:
    """The tree a bring-in records: the plan's, each file conflict's paths from the chosen
    side, and the pipelines rendered from the merge (or one side's whole set). It must load."""
    file_entries: dict[str, tuple[str, str] | None] = {}
    for f in plan.files:
        side = f.ours if choices[f.id] == "yours" else f.theirs
        file_entries.update({p: side.get(p) for p in f.paths})
    with_files = _tree_with(plan.tree, file_entries, cwd) if file_entries else plan.tree
    if plan.pipelines is None:
        tree = with_files
    elif whole is not None:
        source = plan.ours if whole == "yours" else plan.theirs
        side_entries = _entries(source, sorted(plan.set_paths), cwd)
        tree = _tree_with(with_files, {p: side_entries.get(p) for p in plan.set_paths}, cwd)
    else:
        graphs = plan.pipelines.graphs({c.id: choices[c.id] for c in plan.pipelines.conflicts})
        tree = _rendered(with_files, plan, graphs, cwd)
    with _materialised(tree, cwd) as folder:
        try:
            read_version(folder)
        except GitMergeUnloadableError as exc:
            raise GitMergeUnloadableError(exc.path, exc.problem) from exc
    return tree


def _files_of(folder: Path) -> dict[str, bytes]:
    """Every file of a scratch project but git's and Haute's own state, by its path."""
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file() and path.relative_to(folder).parts[0] not in (".git", ".haute")
    }


def _saved_alone(
    start: str, path: str, graph: PipelineGraph | None, cwd: Path | None
) -> dict[str, bytes | None]:
    """What saving *graph* as pipeline *path* outputs, in a scratch copy of its own: each
    file it wrote, with its content whether or not the copy held those bytes already, and
    each it removed (None). Each pipeline saves alone, so a module several pipelines share,
    written by each, is never one save's clobber of another's, and a file two pipelines
    both write is compared even where one wrote the bytes the copy started with."""
    from haute.routes._helpers import load_pipeline_editor_document
    from haute.routes._save_pipeline import SavePipelineService

    with _materialised(start, cwd) as folder:
        before = _files_of(folder)
        py = folder / path
        declared: tuple[tuple[str, ...], tuple[str, ...]] = ((), ())
        if graph is None:
            py.unlink(missing_ok=True)
            py.with_suffix(".haute.json").unlink(missing_ok=True)
        else:
            revision = None
            if py.is_file():
                revision = load_pipeline_editor_document(py, project_root=folder).source_revision
            py.parent.mkdir(parents=True, exist_ok=True)
            service = SavePipelineService(folder, py.parent)
            try:
                service.save_graph_transactionally(
                    graph=graph,
                    name=graph.pipeline_name or py.stem,
                    description=graph.pipeline_description or "",
                    preamble=graph.preamble,
                    source_file=path,
                    base_revision=revision,
                )
            except GitMergeUnloadableError:
                raise
            except Exception as exc:  # the save's own refusal names the node
                raise GitMergeUnloadableError(path, str(exc)) from exc
            declared = service.outputs or ((), ())
        after = _files_of(folder)
    changes: dict[str, bytes | None] = {
        name: content for name, content in after.items() if before.get(name) != content
    }
    changes.update({name: None for name in before.keys() - after.keys()})
    written, removed = declared
    changes.update({name: after[name] for name in written if name in after})
    changes.update({name: None for name in removed if name not in after})
    return changes


def _differ_only_in_parent(name: str, one: bytes | None, other: bytes) -> bool:
    """Whether two writes of a module's sidecar differ only in the pipeline each names as
    its parent (``managed_parent``), as two pipelines sharing the module each write it."""
    if one is None or not name.endswith(".haute.json"):
        return False
    try:
        first, second = json.loads(one), json.loads(other)
    except ValueError:
        return False
    if not isinstance(first, dict) or not isinstance(second, dict):
        return False
    first.pop("managed_parent", None)
    second.pop("managed_parent", None)
    return bool(first == second)


def _rendered(
    tree: str, plan: _Plan, graphs: Mapping[str, PipelineGraph | None], cwd: Path | None
) -> str:
    """*tree* with the pipelines written by the save: each merged graph saved over ours'
    pipeline files in a scratch copy of the project of its own, the changes combined, and
    the module files the merge leaves behind removed."""
    start = _with_ours(
        tree, [], plan.ours_entries, plan.set_paths, cwd, pipeline_set_from_ours=True
    )
    changes: dict[str, bytes | None] = {}
    for path, graph in graphs.items():
        for name, content in _saved_alone(start, path, graph, cwd).items():
            if name not in changes or changes[name] is None:
                # A write wins over a removal: another pipeline still has the file.
                changes[name] = content if content is not None else changes.get(name)
            elif content is not None and content != changes[name]:
                if not _differ_only_in_parent(name, changes[name], content):
                    raise GitMergeUnloadableError(
                        name,
                        "Two pipelines use this file and the versions chosen for them write "
                        "it differently. Choose the same version for the nodes that use it.",
                    )
                # A shared module's sidecar names the pipeline that saved it; the first
                # pipeline, in path order, stays its parent.
    for module in plan.pipelines.dropped_modules() if plan.pipelines else []:
        changes[module] = None
        changes[posixpath.splitext(module)[0] + ".haute.json"] = None
    entries: dict[str, tuple[str, str] | None] = {}
    with tempfile.TemporaryDirectory(prefix="haute-merge-blob-") as scratch:
        blob = Path(scratch) / "blob"
        for name, content in sorted(changes.items()):
            if content is None:
                entries[name] = None
                continue
            blob.write_bytes(content)
            oid = _run_git("hash-object", "-w", "--no-filters", "--", str(blob), cwd=cwd).strip()
            entries[name] = (plan.ours_entries.get(name, ("100644", ""))[0], oid)
    return _tree_with(start, entries, cwd)


# ---------------------------------------------------------------------------
# Check and Bring in
# ---------------------------------------------------------------------------


def _incoming(x: str, w_tip: str, cwd: Path | None) -> tuple[list[GitIncomingCommit], int]:
    raw = _run_git(
        "log",
        "--first-parent",
        "-z",
        "--format=%H%x1f%h%x1f%s%x1f%an%x1f%aI",
        x,
        f"^{w_tip}",
        cwd=cwd,
    )
    rows = [row.split("\x1f") for row in raw.split("\0") if row.strip()]
    commits = [
        GitIncomingCommit(
            sha=r[0].strip(), short_sha=r[1], subject=r[2], author=r[3], timestamp=r[4]
        )
        for r in rows[:INCOMING_LIMIT]
        if len(r) == 5
    ]
    return commits, max(0, len(rows) - INCOMING_LIMIT)


def _unrelated(default: str, remote: str, working: str) -> str:
    return f"{default} on '{remote}' shares no history with '{working}'."


@_serialized_mutation
def check_bring_in(
    snapshot: BringInSnapshot, project_root: Path, cwd: Path | None = None
) -> GitBringInCheck:
    """What bringing in the snapshot's default would do, changing nothing but the tracking
    refs the prepare half's fetch moved."""
    w_tip, _ = _preconditions(snapshot, project_root, cwd)
    x = snapshot.default_tip
    assert x is not None
    if _merge_base(w_tip, x, cwd=cwd) is None:
        raise GitDomainError(_unrelated(snapshot.default, snapshot.remote, snapshot.working))

    def answer(**rest: object) -> GitBringInCheck:
        return GitBringInCheck.model_validate(
            {
                "remote": snapshot.remote,
                "default_branch": snapshot.default,
                "working_branch": snapshot.working,
                "default_sha": x,
                "working_sha": w_tip,
                **rest,
            }
        )

    if _is_ancestor(x, w_tip, cwd=cwd):
        return answer(up_to_date=True)
    plan = _plan_merge(w_tip, x, cwd)
    unloadable = None
    if plan.pipelines is not None and not plan.conflicts:
        try:
            _merged_tree(plan, {}, None, cwd)
        except GitMergeUnloadableError as exc:
            unloadable = GitMergeProblem(path=exc.path, message=exc.problem)
    incoming, more = _incoming(x, w_tip, cwd)
    return answer(
        up_to_date=False,
        incoming=incoming,
        incoming_more=more,
        conflicts=plan.conflicts,
        pipelines_merged=plan.pipelines is not None,
        unloadable=unloadable,
    )


def same_as_checked(
    request: GitBringInRequest, project_root: Path, cwd: Path | None = None
) -> None:
    """The route's check before any file is settled: the project is still on the branch the
    Check showed, at the tip it showed."""
    working = request.working_branch
    tip = _rev_parse(f"refs/heads/{working}", cwd=cwd)
    from haute._git_state import read_working_branch

    if read_working_branch(project_root) != working or tip != request.working_sha:
        raise GitDomainError(f"'{working}' changed since you checked. Check again.")


def _choices(plan: _Plan, request: GitBringInRequest) -> dict[str, Take]:
    chosen: dict[str, Take] = {}
    for choice in request.choices:
        if choice.id in chosen:
            raise GitDomainError(f"'{choice.id}' was chosen twice.")
        if choice.id not in plan.conflict_ids():
            raise GitDomainError(f"'{choice.id}' is not a conflict of this merge. Check again.")
        chosen[choice.id] = choice.take
    pipeline_ids = set() if plan.pipelines is None else {c.id for c in plan.pipelines.conflicts}
    if request.whole_pipelines is not None:
        if plan.pipelines is None:
            raise GitDomainError(
                "No pipeline was merged node by node, so there is no whole choice."
            )
        both = sorted(pipeline_ids & set(chosen))
        if both:
            raise GitDomainError(f"'{both[0]}' was chosen beside the whole choice.")
        chosen.update({conflict_id: request.whole_pipelines for conflict_id in pipeline_ids})
    missing = plan.conflict_ids() - set(chosen)
    if missing:
        raise GitDomainError(f"Choose a version for {len(missing)} conflicts first.")
    return chosen


@_serialized_mutation
def bring_in(
    request: GitBringInRequest,
    snapshot: BringInSnapshot,
    project_root: Path,
    cwd: Path | None = None,
) -> GitBringInResponse:
    """Record the merge of the request's default commit as one save and one three-parent
    milestone, write the merged files and add the remote's labels on what came in."""
    _require_merge_tree(request.default_branch)
    same_as_checked(request, project_root, cwd)
    w_tip, l_tip = _preconditions(snapshot, project_root, cwd)
    x = _rev_parse(request.default_sha, cwd=cwd)
    if x is None:
        raise GitDomainError(f"'{request.default_branch}' changed since you checked. Check again.")
    name, email = get_identity(cwd)
    if not name or not email:
        raise GitDomainError(
            f"Bringing in {request.default_branch} needs a git identity. "
            "Set your name and email first."
        )
    if _merge_base(w_tip, x, cwd=cwd) is None:
        raise GitDomainError(
            _unrelated(request.default_branch, request.remote, request.working_branch)
        )
    if _is_ancestor(x, w_tip, cwd=cwd):
        raise GitDomainError(
            f"'{request.working_branch}' already has the latest {request.default_branch}."
        )
    plan = _plan_merge(w_tip, x, cwd)
    tree = _merged_tree(plan, _choices(plan, request), request.whole_pipelines, cwd)

    message = (
        f"Brought in the latest {request.default_branch} from {request.remote}\n\nBrought-in: {x}"
    )
    save = _commit_tree(tree, l_tip, message=message, cwd=cwd)
    milestone = _commit_tree(tree, w_tip, save, x, message=message, cwd=cwd)
    _assert_way_clear(f"bringing in {request.default_branch}", save, cwd, leaving=False)

    working, ledger = request.working_branch, ledger_name(request.working_branch)
    labels = labels_to_adopt(request.remote, milestone, cwd)
    operation = Operation("bring-in", project_root, cwd, wipes_caches=True)
    operation.refs({f"refs/heads/{ledger}": save, f"refs/heads/{working}": milestone})
    operation.committed()
    if _get_current_branch(cwd) != ledger:
        operation.head(f"refs/heads/{ledger}")
    operation.write_files()
    operation.refs(labels)
    operation.run()
    logger.info(
        "default_brought_in", working=working, default=request.default_branch, sha=milestone
    )
    return GitBringInResponse(
        sha=milestone,
        short_sha=milestone[:8],
        working_branch=working,
        default_branch=request.default_branch,
        labels_added=sorted(ref.removeprefix("refs/tags/version/") for ref in labels),
    )
