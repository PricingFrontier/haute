"""Service layer for the save-pipeline endpoint.

Encapsulates graph validation, code generation, config-file management,
sidecar persistence, and (future) broadcast notifications so that the
route handler stays thin.

Transactional semantics
-----------------------
Save is an all-or-nothing commit.  Every intended write is staged first:
existing files are snapshotted (bytes) and new files are recorded so
they can be deleted on rollback.  Writes land through
:class:`haute._file_ops.Writer` so the file-watcher's self-write callback
fires immediately before each rename.

If any write, config step, or the sidecar raises, we restore the
snapshotted content for every file we touched and delete the files we
newly created.  The original error is re-raised unchanged so upstream
handlers see the real cause.

A save's progress and outcome are on disk (:mod:`haute._save_records`): its record names
every file it writes or removes before the first is replaced, is marked committed once they
are parsed back, and is finished (stale removals, capture, receipt) by
:func:`_finish_committed`, which a settle runs too for a save a server died in.
"""

from __future__ import annotations

import ast
import hashlib
from collections import defaultdict
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, NamedTuple

from haute._api_input_schema import quote_input_reads_tables
from haute._ast_helpers import _extract_global_constants_declaration
from haute._failure_answers import answer_failure, git_refusal_answer
from haute._file_ops import Writer, atomic_write_bytes, staging_files_of
from haute._git_lock import repository_mutation
from haute._global_constants import (
    code_binds_global_constants,
    node_code_sources,
    node_constant_reads,
    node_step_constant_problems,
    preamble_binds_global_constants,
)
from haute._graph_shape import validate_singleton_groups
from haute._logging import get_logger
from haute._node_specs import (
    REQUEST_INPUT_NODE_TYPES,
    SINK_ONLY_NODE_TYPES,
    STRUCTURAL_NODE_TYPES,
    node_spec,
)
from haute._pipeline_recovery import (
    load_pipeline_editor_document,
    pipeline_document_fingerprint,
)
from haute._sandbox import contained_path, is_contained
from haute._save_records import (
    Held,
    Removal,
    SaveRecord,
    clear_record,
    file_digest,
    held_records,
    holds_here,
    is_running,
    keep_receipt,
    put_records,
    read_record,
    replay_receipt,
    save_request_digest,
    saved_records,
    saving,
    write_record,
)
from haute._submodel_paths import (
    SUBMODEL_PACKAGE,
    MalformedSubmodelPathError,
    SubmodelPathOutsideProjectError,
    resolve_submodel_reference,
)
from haute._types import GLOBAL_CONSTANTS_FILE, GLOBAL_CONSTANTS_NAME, SubmodelDefinition
from haute.errors import (
    ConfigError,
    ConflictError,
    ForbiddenError,
    HauteError,
    InvalidPathError,
    InvalidRequestError,
    ParseError,
    PathOutsideProjectError,
    RequestRefusedError,
)
from haute.graph_utils import (
    GraphEdge,
    GraphNode,
    PipelineGraph,
    _sanitize_func_name,
    flatten_graph,
)
from haute.routes._helpers import (
    invalidate_pipeline_index,
    load_sidecar,
    mark_self_write,
    save_sidecar,
)
from haute.schemas import (
    PipelineEditorDocument,
    PipelineRecoveryDiagnostic,
    SavedNodeParts,
    SavePipelineRequest,
    SavePipelineResponse,
)

logger = get_logger(component="server.pipeline.save")


class _OnDisk(NamedTuple):
    """The pipeline file as the save found it, read once under the repository's lock."""

    document: PipelineEditorDocument | None  # None: the file does not exist yet
    graph: PipelineGraph | None  # its strict parse; None when it does not parse
    parse_error: Exception | None


def _diagnostics_summary(diagnostics: Sequence[PipelineRecoveryDiagnostic], limit: int = 5) -> str:
    """Where each of a refused save's diagnostics is, what it says, and how to fix it."""
    entries: list[str] = []
    for diagnostic in diagnostics[:limit]:
        location = diagnostic.source_file or ""
        if diagnostic.source_span is not None:
            location = f"{location}:{diagnostic.source_span.start_line}"
        entries.append(f"{location}: {diagnostic.message}" if location else diagnostic.message)
    if len(diagnostics) > limit:
        entries.append(f"and {len(diagnostics) - limit} more.")
    fixes = dict.fromkeys(
        diagnostic.remediation for diagnostic in diagnostics[:limit] if diagnostic.remediation
    )
    return "".join(f" {text}" for text in [*entries, *fixes])


class CommittedDocument(NamedTuple):
    """The editor document a save committed, dumped as live sync sends it, and every
    file the save wrote or removed, by which other documents that read them are found."""

    path: Path
    payload: dict[str, Any]
    fingerprint: str
    artifacts: tuple[Path, ...]


class StaleDocumentRevisionError(Exception):
    """The submitted ``base_revision`` does not match the on-disk document.

    Raised before any artifact is written so the newer on-disk generation
    survives untouched; the route reports it as a ``409`` conflict.
    """

    code = "stale_document_revision"

    def __init__(
        self,
        *,
        expected_revision: str | None,
        provided_revision: str | None,
        message: str | None = None,
    ) -> None:
        self.expected_revision = expected_revision
        self.provided_revision = provided_revision
        super().__init__(
            message
            or "The pipeline changed on disk after this document was loaded. "
            "Reload it before saving."
        )


# Allowlist for codegen output paths.
# Module files must live directly under ``modules/`` (no nested escapes).
_MODULES_PREFIX = "modules/"


class _TouchedFile(NamedTuple):
    """One file committed during a save, with enough state to undo it.

    ``previous_bytes`` is ``None`` when the file did not exist before —
    rollback deletes rather than restores.  ``target`` is absolute.
    """

    target: Path
    previous_bytes: bytes | None
    # sha256 of the bytes this transaction committed, when the writer recorded it.
    written_digest: str | None = None
    # True for a staged delete: rollback restores only while the path is still absent.
    deleted: bool = False
    # True when the file already held the bytes the save commits: it is not written, so its
    # modification time stays, and rollback leaves it alone. It is still the save's file, for
    # the ledger's capture and the external-change check.
    unchanged: bool = False


class _ManagedChildSidecar(NamedTuple):
    """A child sidecar whose ownership was proven before the transaction."""

    source_path: Path
    graph: PipelineGraph
    #: By node, the public input ports that reach it: inputs its function names.
    port_inputs: dict[str, list[str]]


def _port_inputs(definition: SubmodelDefinition) -> dict[str, list[str]]:
    """By node, the public input ports of *definition* that reach it."""
    reached: dict[str, list[str]] = {}
    for port in definition.input_ports:
        for target in port.targets:
            reached.setdefault(target.node_id, []).append(port.name)
    return reached


class _DefinitionFile(NamedTuple):
    """Canonical module-path ownership recorded by one definition."""

    recorded_path: str
    resolved_path: Path
    definition_id: str


def _artifact_digest(path: Path) -> str | None:
    """sha256 of *path*'s bytes, or ``None`` when it does not exist as a file."""
    return file_digest(path)


def _bytes_digest(text: str) -> str:
    """The digest :func:`_artifact_digest` gives a file once *text* is written to it."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _recorded_digest_for_same_file(
    target: Path,
    identities: dict[str, str | None],
) -> str | None:
    """Digest *identities* recorded for the on-disk file *target* names.

    A case-insensitive filesystem reaches one file through spellings the
    precondition never recorded: ``modules/Foo.py`` and ``modules/foo.py`` are
    the same file on macOS, where ``Path.resolve`` keeps the spelling it was
    handed instead of the on-disk name. Device and inode identify that file
    however it is spelled, and still tell genuinely distinct files apart on a
    case-sensitive filesystem. ``None`` when nothing recorded names it, which
    reads as "absent when the precondition ran".
    """
    try:
        wanted = target.stat()
    except OSError:
        return None
    for recorded, digest in identities.items():
        try:
            candidate = Path(recorded).stat()
        except OSError:
            continue
        if candidate.st_dev == wanted.st_dev and candidate.st_ino == wanted.st_ino:
            return digest
    return None


def _mark_self_write_cb(path: Path, payload: bytes) -> None:
    """Writer callback — signals the file-watcher for each rename.

    Writer passes the path it is about to rename and the exact bytes it
    commits; the self-write tracker records that content identity, so the
    watcher skips the event only while the file still holds those bytes.
    """
    mark_self_write(path, content=payload)


def _stage_artifact_write_bytes(
    out_path: Path,
    payload: bytes,
    touched: list[_TouchedFile],
) -> None:
    """Write one artifact atomically while recording exact rollback state; one that already
    holds *payload* is recorded and not written."""
    previous_bytes = out_path.read_bytes() if out_path.exists() else None
    touched.append(
        _TouchedFile(
            target=out_path,
            previous_bytes=previous_bytes,
            written_digest=hashlib.sha256(payload).hexdigest(),
            unchanged=previous_bytes == payload,
        )
    )
    if previous_bytes == payload:
        return
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with Writer(out_path, mark_self_write=_mark_self_write_cb) as writer:
        writer.write_bytes(payload)


def _stage_artifact_delete(target: Path, touched: list[_TouchedFile]) -> None:
    """Delete one file after snapshotting it and registering a self-write."""
    if not target.exists():
        return
    if not target.is_file():
        raise InvalidRequestError("Artifact delete target is not a file.")
    touched.append(_TouchedFile(target=target, previous_bytes=target.read_bytes(), deleted=True))
    mark_self_write(target, deleted=True)
    target.unlink()


def _rollback_artifacts(touched: list[_TouchedFile]) -> list[Path]:
    """Best-effort reverse rollback shared by Save and recovery repair."""
    failed: list[Path] = []
    for entry in reversed(touched):
        target = entry.target
        if entry.unchanged:
            continue
        try:
            current = _artifact_digest(target)
            if entry.deleted and current is not None:
                # A staged delete whose path exists again was recreated by
                # someone else; do not overwrite it with the old bytes.
                logger.warning("rollback_skipped_external_change", file=str(target))
                continue
            if entry.written_digest is not None and current != entry.written_digest:
                # An external writer replaced this transaction's bytes; restoring
                # would destroy that work, so leave the file as it is.
                logger.warning("rollback_skipped_external_change", file=str(target))
                continue
            if entry.previous_bytes is None:
                mark_self_write(target, deleted=True)
                if target.is_file():
                    target.unlink()
            else:
                mark_self_write(target, content=entry.previous_bytes)
                atomic_write_bytes(target, entry.previous_bytes)
        except OSError as exc:
            failed.append(target)
            logger.error(
                "save_rollback_failed",
                target=str(target),
                error=str(exc),
            )
    return failed


class LedgerCapture(NamedTuple):
    """What `capture_save_in_ledger` did: the capture fields of ``schemas.SaveCapture``
    besides its warnings, which the caller's list collects."""

    git_sha: str | None
    identity_required: bool
    uncaptured: list[str]


def _project_relative(rel_path: str, *, what: str) -> str:
    """*rel_path* with forward slashes, refused (400) when it is empty, absolute (from ``/``
    or ``~``) or climbs (a ``..`` part anywhere, so no legitimate-looking prefix can carry
    one); *what* names the path in the refusal. Windows paths can arrive with mixed
    separators, so they are normalised before any part is read."""
    normalised = rel_path.replace("\\", "/")
    if not normalised:
        raise InvalidRequestError(f"{what} is empty.")
    if normalised.startswith(("/", "~")):
        raise InvalidRequestError(f"{what} must be project-relative.")
    if any(part == ".." for part in normalised.split("/")):
        raise InvalidRequestError(f"{what} contains a traversal segment ('..').")
    return normalised


def resolve_definition_file(
    recorded_path: str, *, parent_path: Path, project_root: Path
) -> tuple[Path, Path]:
    """A submodel definition's recorded file, resolved beside *parent_path*, and its config
    base: 400 for a path that cannot name one, 403 for one leaving the project."""
    try:
        return resolve_submodel_reference(
            recorded_path, pipeline_dir=parent_path.parent, project_root=project_root
        )
    except MalformedSubmodelPathError as exc:
        raise InvalidRequestError(str(exc)) from None
    except SubmodelPathOutsideProjectError:
        raise ForbiddenError("Cannot access paths outside the project root") from None


def refuse_another_branch(root: Path, shown: str) -> None:
    """Refuse, before anything is written, a save from a tab showing the working branch
    *shown* when the project has moved on: another tab or a terminal switched it, so the
    save would land on another branch than the tab names, or the checkout is on neither the
    branch nor its ledger, where the capture would have to check out a branch the analyst
    left. The unsaved work stays in the tab. Each of the project save's three writes runs
    it under the repository lock: the uncaptured files' capture, the workbench form and the
    pipeline.

    The working branch Haute records is read without git, so another one recorded refuses
    the save even where git refuses to work in the repository (``GitBlockedError``); the
    checkout, which only git can tell, is then not checked, and the save lands on disk with
    its capture's warning giving the cause."""
    from haute._git_core import GitBlockedError, _get_current_branch, _is_git_repo, ledger_name
    from haute._git_state import read_working_branch

    def moved(now: str) -> ConflictError:
        return ConflictError(
            {
                "error_code": "branch_changed",
                "message": (
                    f"This tab shows the branch '{shown}', but the project {now} now, so "
                    "nothing was saved. Your changes are still here."
                ),
            }
        )

    recorded = read_working_branch(root)
    if recorded is not None and recorded != shown:
        raise moved(f"is on '{recorded}'")
    try:
        if recorded is None:
            if _is_git_repo(root):
                raise moved("has no working branch")
            return
        current = _get_current_branch(root)
    except GitBlockedError:
        return
    if current not in (recorded, ledger_name(recorded)):
        where = "an earlier version (a detached HEAD)" if current == "HEAD" else f"'{current}'"
        raise ConflictError(
            {
                "error_code": "branch_changed",
                "message": (
                    f"The project is checked out on {where}, not on '{recorded}', so nothing "
                    "was saved. Your changes are still here."
                ),
            }
        )


def capture_save_in_ledger(
    root: Path, rel_paths: list[str], warnings: list[str], message: str | None = None
) -> LedgerCapture:
    """Commit a save's files to the clone's ledger branch, when configured.

    *rel_paths* are the files the save wrote or removed, relative to *root* in
    POSIX form: the commit's pathspec. Every route that writes project files
    captures them through it: the pipeline save, the form save, a project file
    written or deleted, and the capture retry.

    ``identity_required`` is True only when the capture was skipped because git
    has no commit identity — a restored hosted container starts that way, and
    without a structural signal the UI can never prompt for one, so the user's
    work would silently never be version-captured.

    Additive by design: with no git repo saves behave exactly as before, and a
    capture skipped for want of a working branch or an identity, or a failed
    one, degrades to a warning appended to *warnings*, the on-disk save having
    already succeeded. A skipped or failed capture names *rel_paths* in
    ``uncaptured``: the commit is pathspec-scoped, so no later save's capture
    takes them, and the editor keeps them for ``POST /api/git/capture``.
    """
    from haute import _git
    from haute._git_core import _is_git_repo
    from haute._git_state import read_working_branch

    if not rel_paths:
        return LedgerCapture(None, False, [])
    try:
        # Inside the try: a folder git does not trust, or settings it cannot read, refuses
        # these probes in words (GitBlockedError) rather than reading as no repository or
        # no identity.
        working = read_working_branch(root)
        # The repository first: in a folder git does not trust it reads none of the
        # repository's own settings, so an identity set there would read as missing.
        in_repository = _is_git_repo(root)
        if working is None:
            if not in_repository:
                return LedgerCapture(None, False, [])
            warnings.append(
                "Changes saved, but no working branch is chosen, so version history doesn't "
                "have them yet. Choose a working branch to keep them."
            )
            return LedgerCapture(None, False, list(rel_paths))

        # Same source of truth as the working-branch response's `identity_set`.
        # Checked BEFORE committing so a missing identity costs no failing
        # subprocess and yields a specific, actionable message instead of the
        # generic git-error fallback.
        name, email = _git.get_identity(root)
        if name is None or email is None:
            warnings.append(
                "Changes saved, but version capture needs a git identity. "
                "Set your name and email to keep version history."
            )
            return LedgerCapture(None, True, list(rel_paths))

        sha = _git.commit_save(rel_paths, working, cwd=root, message=message)
        if sha is not None:
            # Publish to durable storage when bound; no-op otherwise.
            from haute import _project_storage

            _project_storage.enqueue_push()
        return LedgerCapture(sha, False, [])
    except _git.GitDomainError as exc:
        # Hand-authored messages (incl. guardrails and the causes git names) are safe
        # verbatim.
        warnings.append(f"Changes saved; version capture failed: {exc}")
    except _git.GitError as exc:
        # Raw git stderr may leak paths/remotes: it is recorded under the incident the
        # warning names, never said.
        answer = git_refusal_answer(exc) or answer_failure(exc, operation="save_capture")
        warnings.append(f"Changes saved; version capture failed: {answer.message}")
    return LedgerCapture(None, False, list(rel_paths))


class FinishedSave(NamedTuple):
    """What finishing a committed save's record gave: its answer (None for a record that held
    only removals a save before could not make), the files it removed, and the committed
    document's payload when the capture changed a file it wrote and it was loaded again."""

    response: SavePipelineResponse | None
    removed: list[Path]
    payload: dict[str, Any] | None


def _prune_emptied_config_folders(root: Path, path: Path) -> None:
    """Remove the folders the removal of *path* left empty, up to and including ``config/``."""
    folder = path.parent
    try:
        while folder != root and folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
            if folder.name == "config":
                return
            folder = folder.parent
    except OSError as exc:  # an empty folder left is harmless; the next removal tries again
        logger.warning("stale_config_folder_not_removed", folder=str(folder), error=str(exc))


def _recorded_path(root: Path, rel: str) -> Path | None:
    """The file *rel* a save's record names, inside the project as it resolves now; None, and
    logged, for one that leaves it (a folder replaced by a link since the record was made)."""
    try:
        return contained_path(root, rel)
    except (PathOutsideProjectError, InvalidPathError):
        logger.warning("save_record_path_outside_project", path=rel)
        return None


class _Removals(NamedTuple):
    """What removing a committed save's stale files did: the files removed now; each file
    the record named that is gone, whenever it went, for the capture; and the removals that
    failed, kept for the next save."""

    removed: list[Path]
    gone: list[str]
    remaining: list[Removal]


def _remove_saved_away(root: Path, removes: Sequence[Removal], warnings: list[str]) -> _Removals:
    """Remove the stale files a committed save names: each that still holds the bytes it
    held when the save planned its removal, marked a self-write deletion first. One that
    cannot be removed is a warning naming it, and is kept for the next save. One already
    gone (removed before a server died, say) is still the save's to capture."""
    done = _Removals([], [], [])
    for removal in removes:
        path = _recorded_path(root, removal.file)
        if path is None:
            continue
        try:
            current = _artifact_digest(path)
            if current is None:
                done.gone.append(removal.file)
                continue
            if current != removal.digest:
                # Written since by someone else: not this save's to remove.
                continue
            mark_self_write(path, deleted=True)
            path.unlink()
        except OSError as exc:
            done.remaining.append(removal)
            reason = exc.strerror or type(exc).__name__
            warnings.append(
                f"Saved, but {removal.file} could not be removed ({reason}). "
                "The next save removes it."
            )
            logger.warning("stale_config_not_removed", path=removal.file, error=str(exc))
            continue
        done.removed.append(path)
        done.gone.append(removal.file)
        logger.info("stale_config_removed", path=removal.file)
        _prune_emptied_config_folders(root, path)
    return done


def _remove_staging(root: Path, writes: Sequence[str]) -> list[str]:
    """Remove the staging files atomic writes of *writes* left (a writer killed before its
    rename), so no Commit takes them; the files whose staging could not be removed, to be
    tried again."""
    targets = {path: rel for rel in writes if (path := _recorded_path(root, rel)) is not None}
    left: list[str] = []
    by_stem = {(path.parent, path.stem): rel for path, rel in targets.items()}
    for staged in staging_files_of(targets):
        try:
            staged.unlink()
        except FileNotFoundError:
            continue
        except OSError as exc:  # tried again at the next settle
            logger.warning("save_staging_not_removed", path=str(staged), error=str(exc))
            stem = staged.name.rsplit(".", 2)[0]
            rel = by_stem.get((staged.parent, stem))
            if rel is not None:
                left.append(rel)
            continue
        logger.info("save_staging_removed", path=str(staged))
    return list(dict.fromkeys(left))


def _holding_now(root: Path, holds: Sequence[Held]) -> tuple[Held, ...]:
    """*holds*, each file named by the bytes it holds now: what a save left in its code."""
    return tuple(
        Held(held.file, (_artifact_digest(path),))
        for held in holds
        if (path := _recorded_path(root, held.file)) is not None
    )


def _finish_committed(
    root: Path, record: SaveRecord, *, commit_message: str | None = None
) -> FinishedSave:
    """Finish the committed save *record* names: remove its stale files and any staging file
    left beside what it wrote, capture what it wrote and removed, keep its answer as the
    receipt of its operation, and forget the record, or keep only what is still to do (a
    removal that failed, a staging file still held). The save runs it once its files commit,
    and a settle runs it for a save a server died in, or that raised, after it committed.

    Something outside Haute (an IDE, a formatter on watch, a commit hook) may rewrite what
    the save wrote while the capture runs: the answer then names the document on disk, so
    the editor's next save is made against the revision there."""
    answer = None if record.answer is None else SavePipelineResponse.model_validate(record.answer)
    warnings = [] if answer is None else list(answer.warnings)
    removals = _remove_saved_away(root, record.removes, warnings)
    staging_left = _remove_staging(root, [*record.writes, *record.leftover])
    written = {
        path: _artifact_digest(path)
        for rel in record.writes
        if (path := _recorded_path(root, rel)) is not None
    }
    captured = capture_save_in_ledger(
        root, [*record.writes, *removals.gone], warnings, commit_message
    )
    response: SavePipelineResponse | None = None
    payload: dict[str, Any] | None = None
    if answer is not None:
        update: dict[str, Any] = {"warnings": warnings, **captured._asdict()}
        if any(_artifact_digest(path) != digest for path, digest in written.items()):
            from haute.routes import _helpers

            document = _helpers.load_pipeline_editor_document(
                root / record.source_file, project_root=root
            )
            if not document.source_revision:
                raise RuntimeError("The saved pipeline changed on disk and no longer reads.")
            payload = document.model_dump(mode="json", by_alias=True)
            update["source_revision"] = document.source_revision
            update["document_fingerprint"] = pipeline_document_fingerprint(payload)
        response = answer.model_copy(update=update)
        if record.operation is not None and record.digest is not None:
            keep_receipt(root, record.operation, record.digest, response)
    if removals.remaining or staging_left:
        # What is still to do waits for the code the save left, as it stands after the
        # capture (a commit hook may have rewritten it).
        write_record(
            root,
            SaveRecord(
                source_file=record.source_file,
                id=record.id,
                holds=_holding_now(root, record.holds),
                leftover=tuple(staging_left),
                removes=tuple(removals.remaining),
                committed=True,
            ),
        )
    else:
        clear_record(root, record.source_file, record.id)
    return FinishedSave(response, removals.removed, payload)


class _Settled(NamedTuple):
    """What settling a record left for the next save to carry (the files of a save that never
    committed, which it goes on reporting, and what is still to remove), and the save a settle
    finished, when the record was one committed with its answer."""

    remaining: SaveRecord | None
    finished: FinishedSave | None


def _settle_record(root: Path, record: SaveRecord | None) -> _Settled:
    """Settle *record*, left by a save before this one, which the checkout holds: finish a
    committed one, and remove the staging files of one that never committed, so no Commit
    takes them."""
    if record is None or is_running(root, record.source_file):
        return _Settled(None, None)
    if record.committed:
        finished = _finish_committed(root, record)
        return _Settled(read_record(root, record.source_file, record.id), finished)
    _remove_staging(root, [*record.writes, *record.leftover])
    return _Settled(record, None)


def settle_saves(project_root: Path) -> None:
    """Settle every record a save left in the project that the checkout holds: the server
    runs it as it starts, so a save it died in is finished, or its staging files are gone and
    it is reported, before any request or Commit meets it. No canvas is open yet to be sent
    what it finishes. A record whose code is not checked out (a save on another branch, say)
    waits for a start or a save where it is."""
    root = project_root.resolve()
    with repository_mutation(root):
        for record in saved_records(root):
            if holds_here(root, record):
                _settle_record(root, record)
            else:
                logger.info("save_record_not_checked_out", source_file=record.source_file)


class SavePipelineService:
    """Orchestrates every side-effect of saving a pipeline graph.

    Parameters
    ----------
    project_root:
        Absolute path to the current project's root.  All file I/O is
        sandboxed under this directory.
    pipeline_root:
        Directory that contains the pipeline file and its ``config/``
        subfolder.  Defaults to *project_root* when not given.
    require_ready:
        Refuse (409, with its diagnostics) to replace a pipeline whose
        editor document is not ready on disk: the editor's own Save. A
        degraded document still has a revision, which the assistant may
        save over.
    """

    def __init__(
        self,
        project_root: Path,
        pipeline_root: Path | None = None,
        *,
        require_ready: bool = False,
    ) -> None:
        self._root = project_root.resolve()
        self._require_ready = require_ready
        self._pipeline_root = (pipeline_root or project_root).resolve()
        if not is_contained(self._root, self._pipeline_root):
            raise ValueError("pipeline_root must resolve inside project_root")
        self._precondition_identities: dict[str, str | None] | None = None
        self._identity_roots: tuple[Path, ...] = ()
        # What the last successful save committed, for the route to publish.
        self.committed: CommittedDocument | None = None
        # The files the last committed save wrote, whatever their bytes were before, and
        # those it removed (project-relative): what a merge's save of one pipeline outputs.
        self.outputs: tuple[tuple[str, ...], tuple[str, ...]] | None = None
        # True when the last save was a repeat answered from its receipt: nothing written.
        self.replayed = False
        # A save a server stopped in, or that raised, after it committed, which this save's
        # settle finished: its document is one no canvas has been sent.
        self.recovered: CommittedDocument | None = None

    def _read_on_disk(self, py_path: Path, base_revision: str | None) -> _OnDisk:
        """Load the pipeline file's editor document and strict graph, once each, for
        every step of the save after this; only the verification after the write
        loads them again.

        The editor document it loads must be at the client's base revision
        (:meth:`_require_base_revision`) and, under *require_ready*, ready. Its
        strict graph is the baseline the definition lifecycle and the
        stale-config sweep compare against; a file that does not strictly parse
        leaves it ``None`` for each of them to say what it does without.
        """
        # Never establish a new baseline after authenticating the client's
        # revision: an external edit in that gap would otherwise be blessed.
        self._precondition_identities = self._capture_artifact_identities(py_path)
        document = (
            load_pipeline_editor_document(py_path, project_root=self._root)
            if py_path.is_file()
            else None
        )
        if self._require_ready and document is not None and document.load_status != "ready":
            raise ConflictError(
                "The pipeline is not ready on disk. Reload it and resolve "
                "its diagnostics before saving." + _diagnostics_summary(document.diagnostics)
            )
        self._require_base_revision(document, base_revision)
        if document is None:
            return _OnDisk(None, None, None)
        from haute.routes._helpers import parse_pipeline_to_graph

        try:
            graph = parse_pipeline_to_graph(py_path, project_root=self._root)
        except Exception as exc:  # each step that needs the graph says what it does without
            return _OnDisk(document, None, exc)
        return _OnDisk(document, graph, None)

    def _require_base_revision(
        self, document: PipelineEditorDocument | None, base_revision: str | None
    ) -> None:
        """Fail closed unless the client's base revision matches the on-disk *document*.

        ``None`` is only valid while the target file does not exist (initial
        creation). An existing file must be reloaded first: a document that
        has no ready revision can never be overwritten through this path.
        """
        if document is None:
            if base_revision is None:
                return
            expected = None
        else:
            expected = document.source_revision
            if expected is not None and expected == base_revision:
                return
        raise StaleDocumentRevisionError(
            expected_revision=expected,
            provided_revision=base_revision,
        )

    def _capture_artifact_identities(self, py_path: Path) -> dict[str, str | None]:
        """Digest every owned artifact as the precondition observes it.

        Covers the parent source and its sidecar, every module and module
        sidecar under ``modules/``, and every JSON config under ``config/``
        beneath the pipeline root. A missing parent file is recorded as
        ``None``; anything that later appears under the covered directories
        also counts as drift.
        """
        modules_dir = self._pipeline_root / "modules"
        config_dir = self._pipeline_root / "config"
        self._identity_roots = (modules_dir.resolve(), config_dir.resolve())
        candidates = [py_path, py_path.with_suffix(".haute.json")]
        if modules_dir.is_dir():
            candidates.extend(sorted(modules_dir.rglob("*.py")))
            candidates.extend(sorted(modules_dir.rglob("*.haute.json")))
        if config_dir.is_dir():
            candidates.extend(sorted(config_dir.rglob("*.json")))
        return {str(path.resolve()): _artifact_digest(path) for path in candidates}

    def _require_artifact_identity(self, target: Path) -> None:
        """Stop the transaction if *target* drifted since the precondition.

        Only artifacts the precondition could observe are governed: the two
        parent files and anything under the modules and config directories.
        """
        identities = self._precondition_identities
        if identities is None:
            return
        resolved = target.resolve()
        key = str(resolved)
        if key in identities:
            expected = identities[key]
        # not contained_path: whether the precondition governs the target, not a guard
        elif any(resolved.is_relative_to(root) for root in self._identity_roots):
            expected = _recorded_digest_for_same_file(target, identities)
        else:
            return
        if _artifact_digest(target) != expected:
            raise StaleDocumentRevisionError(
                expected_revision=None,
                provided_revision=None,
                message=(
                    "The pipeline changed on disk while this save was committing "
                    f"({target.name}). Reload it before saving."
                ),
            )

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    def save(
        self,
        body: SavePipelineRequest,
        *,
        commit_message: str | None = None,
    ) -> SavePipelineResponse:
        """Validate, generate code, write configs, and persist sidecar.

        Returns the canonical ``SavePipelineResponse``.
        Raises a ``RequestRefusedError`` on validation failures.

        Save is transactional: if any write step fails, all files we
        already touched are restored (or deleted for new files) before
        the exception propagates.  No partial save is ever left on disk.
        The whole transaction holds the repository's Git lock, from the
        revision check to the ledger capture, so a milestone, restore or
        switch never meets a half-written save; callers hold ``save_lock``
        first, as ``project_write`` does.

        *commit_message* is the ledger commit's message; without one the
        commit names the changed files.

        Under the lock, a request naming an operation that has a receipt is first
        answered with it, writing nothing (``replayed``): a repeat of a committed save
        returns what that save did, wherever the project has moved since. A save naming
        the branch its tab shows is then refused when the project has moved
        (:func:`refuse_another_branch`), before anything changes a file. Only then is the
        pipeline's record left by a save before it settled (:func:`_settle_record`), which
        removes and captures files, and the receipt looked for again, since the settle may
        have finished this very save.
        """
        self.committed = None
        self.replayed = False
        self.recovered = None
        with repository_mutation(self._root):
            py_path = self._resolve_source_file(body.source_file)
            source_file = py_path.relative_to(self._root).as_posix()
            # The digest serializes the whole request: made only for one a repeat can name.
            digest = None if body.operation is None else save_request_digest(body)

            def receipt() -> SavePipelineResponse | None:
                if body.operation is None or digest is None:
                    return None
                return replay_receipt(self._root, body.operation, digest)

            if (replayed := receipt()) is not None:
                self.replayed = True
                return replayed
            if body.working_branch is not None:
                refuse_another_branch(self._root, body.working_branch)
            # The records this save settles and carries are those whose code is checked out:
            # one left where other code is (another branch's) is neither finished nor replaced.
            carried: list[SaveRecord] = []
            for left in held_records(self._root, source_file):
                settled = _settle_record(self._root, left)
                if settled.finished is not None and left.answer is not None:
                    self.recovered = self._recovered_document(py_path, left, settled.finished)
                if settled.remaining is not None:
                    carried.append(settled.remaining)
            if (replayed := receipt()) is not None:
                self.replayed = True
                return replayed
            with saving(self._root, source_file):
                return self._save(
                    body,
                    commit_message=commit_message,
                    source_file=source_file,
                    digest=digest,
                    carried=tuple(carried),
                )

    def _recovered_document(
        self, py_path: Path, record: SaveRecord, finished: FinishedSave
    ) -> CommittedDocument:
        """The document of the save *record* names, which a settle finished, as live sync
        sends it, with the files it wrote and removed."""
        payload = finished.payload
        if payload is None:
            payload = load_pipeline_editor_document(py_path, project_root=self._root).model_dump(
                mode="json", by_alias=True
            )
        written = (path for rel in record.writes if (path := _recorded_path(self._root, rel)))
        return CommittedDocument(
            py_path,
            payload,
            pipeline_document_fingerprint(payload),
            (*written, *finished.removed),
        )

    def _save(
        self,
        body: SavePipelineRequest,
        *,
        commit_message: str | None,
        source_file: str,
        digest: str | None,
        carried: tuple[SaveRecord, ...],
    ) -> SavePipelineResponse:
        graph = body.graph

        # Global constants: the file on disk, never the request, says whether
        # the declared constants file loads. Validation and codegen read it.
        self._adopt_disk_global_constants_state(graph, self._resolve_source_file(body.source_file))
        self._refuse_preamble_global_constants_binding(body.preamble, label="The preamble")
        warnings = self.validate_graph(graph, source_file=body.source_file)
        warnings.extend(self._global_constant_source_warnings(graph, body.sources))
        py_path = self._resolve_source_file(body.source_file)
        on_disk = self._read_on_disk(py_path, body.base_revision)
        edited = set(body.edited_steps)
        recorded = self._with_recorded_unfinished_steps(graph, on_disk.graph, edited)
        if recorded is not graph:
            # A node written from its record of unfinished steps warns as an unfinished
            # list does; validation saw the code it carried.
            unfinished: list[str] = []
            self._validate_transforms_are_runnable(recorded, unfinished)
            warnings.extend(warning for warning in unfinished if warning not in warnings)
            graph = recorded
        derived_new_files, derived_delete_files = self._derive_definition_file_lifecycle(
            parent_path=py_path,
            graph=graph,
            on_disk=on_disk,
        )
        absent_module_paths = self._require_module_files_absent(derived_new_files)
        claimed_module_paths = self._resolve_managed_module_claims(
            derived_new_files,
            absent_module_paths=absent_module_paths,
        )
        managed_child_sidecars = self._prepare_managed_child_sidecars(
            parent_path=py_path,
            graph=graph,
            claimed_module_paths=claimed_module_paths,
        )
        delete_targets = [
            self._resolve_existing_module_delete_file(rel_path)
            for rel_path in derived_delete_files
            if rel_path
        ]

        # Bundle 6 sub-task C — capture the pre-save view of what config
        # files haute owns, derived from the on-disk pipeline graph
        # BEFORE this save overwrites it.  This is the diff baseline
        # consumed by `_stale_config_files` later in this method.
        # Files NOT in this baseline (manual edits, files from other
        # tools, residue from older haute versions) are not haute's to
        # delete — see `notes-haute/security/SECURITY.md` §3
        # "Stable-layer file ownership".
        self._prev_config_files = self._compute_disk_prev_config_files(on_disk)

        code_files = self._generate_code(body, graph, py_path)
        config_files = self._config_files(graph)
        sidecars = [
            py_path.with_suffix(".haute.json"),
            *(child.source_path.with_suffix(".haute.json") for child in managed_child_sidecars),
        ]
        planned = [path for path, _code in code_files] + list(config_files) + sidecars
        # Skip delete targets that casefold-match a file this save writes, mirroring the
        # stale-diff guard in `_stale_config_files`: after a case-only submodel rename
        # (``modules/foo.py`` → ``modules/Foo.py``) the client requests deletion of the old
        # casing, but on the case-insensitive filesystems macOS and Windows default to that
        # names the SAME on-disk file as the freshly written module — unlinking it would
        # destroy the survivor. On case-SENSITIVE Linux the skip leaves the old-cased file
        # behind as harmless residue; data safety on macOS/Windows wins over Linux tidiness.
        written_folded = {str(path.resolve()).casefold() for path in planned}
        deletes: list[Path] = []
        for target in delete_targets:
            if str(target.resolve()).casefold() in written_folded:
                continue
            target_sidecar = target.with_suffix(".haute.json")
            deletes.append(target)
            if str(target_sidecar.resolve()).casefold() not in written_folded:
                deletes.append(target_sidecar)

        # The save's record, before its first file is replaced: what it writes and deletes,
        # and what it removes once committed. A record a settle left (a save that never
        # committed, removals and staging files not yet removed) is carried: its files may
        # hold either save until this one commits, which captures them, the staging beside
        # them is removed when it does, and its removals are made unless this save writes
        # the file.
        planned_folded = {self._project_file(path).casefold() for path in [*planned, *deletes]}
        removes = {removal.file.casefold(): removal for removal in self._stale_config_files()}
        for removal in (removal for left in carried for removal in left.removes):
            if removal.file.casefold() not in planned_folded:
                removes.setdefault(removal.file.casefold(), removal)
        # A record left before: the files of a save that never committed, which may hold
        # either save until this one commits and are captured with it (a deletion it made is
        # still to record), and those whose staging is still to remove, never captured.
        carried_writes = [rel for left in carried for rel in left.writes]
        leftover = [rel for left in carried for rel in left.leftover]
        # Until it commits, the code holds what it held before or what this save writes.
        holds = {
            rel.casefold(): Held(rel, (_artifact_digest(path), _bytes_digest(code)))
            for path, code in code_files
            if (rel := self._project_file(path))
        }
        for target in deletes:
            rel = self._project_file(target)
            holds.setdefault(rel.casefold(), Held(rel, (_artifact_digest(target), None)))
        record = SaveRecord(
            source_file=source_file,
            holds=tuple(holds.values()),
            operation=body.operation,
            digest=digest,
            base_revision=body.base_revision,
            writes=tuple(
                dict.fromkeys(
                    [
                        *carried_writes,
                        *(self._project_file(path) for path in planned),
                        *(self._project_file(path) for path in deletes if path.exists()),
                    ]
                )
            ),
            leftover=tuple(dict.fromkeys(leftover)),
            removes=tuple(removes.values()),
        )
        # The records carried are this save's now: they go in the one write that puts it.
        write_record(self._root, record, replacing=[left.id for left in carried])

        touched: list[_TouchedFile] = []
        try:
            self._write_code(code_files, touched)
            self._write_config_files(config_files, touched)
            warnings.extend(
                self._write_sidecar(
                    py_path,
                    graph,
                    body.sources,
                    body.active_source,
                    touched,
                    identity_check=self._require_artifact_identity,
                )
            )
            warnings.extend(
                self._write_managed_submodel_sidecars(
                    parent_path=py_path,
                    managed_children=managed_child_sidecars,
                    touched=touched,
                )
            )
            for target in deletes:
                self._stage_delete(target, touched)

            from haute.routes import _helpers

            _helpers.parse_pipeline_to_graph(
                py_path,
                project_root=self._root,
            )
            committed_document = _helpers.load_pipeline_editor_document(
                py_path,
                project_root=self._root,
            )
            source_revision = committed_document.source_revision
            if committed_document.load_status != "ready" or not source_revision:
                raise RuntimeError("Committed pipeline did not produce a ready editor revision.")
            committed_payload = committed_document.model_dump(mode="json", by_alias=True)
            self.outputs = (
                tuple(dict.fromkeys(self._project_file(path) for path in planned)),
                tuple(
                    dict.fromkeys(
                        [
                            *(self._project_file(path) for path in deletes),
                            *(removal.file for removal in removes.values()),
                        ]
                    )
                ),
            )
            # Committed: from here the save answers as saved, whatever its removals and its
            # capture do, and a server that dies before they are made leaves them for a settle.
            answer = SavePipelineResponse(
                file=py_path.relative_to(self._root).as_posix(),
                pipeline_name=body.name,
                source_revision=source_revision,
                document_fingerprint=pipeline_document_fingerprint(committed_payload),
                warnings=warnings,
                saved_parts=self._saved_parts(graph, edited, body.edited_settings),
            )
            record = replace(
                record,
                committed=True,
                answer=answer.model_dump(mode="json"),
                holds=_holding_now(self._root, record.holds),
            )
            write_record(self._root, record)
        except BaseException:
            if not _rollback_artifacts(touched):
                # Nothing of this save is left on disk: the records before it stand again,
                # in the one write that forgets this save's.
                put_records(self._root, source_file, carried, dropping=[record.id])
            raise

        # The file-watcher skips self-written paths before invalidating the
        # pipeline index, so a save that renames a pipeline (or adds/removes
        # one) would leave ``_pipeline_index`` mapping the stale name → path.
        # The save path knows exactly when invalidation is required: right
        # after all files land successfully.
        invalidate_pipeline_index()

        finished = _finish_committed(self._root, record, commit_message=commit_message)
        assert finished.response is not None
        payload = committed_payload if finished.payload is None else finished.payload
        self.committed = CommittedDocument(
            py_path,
            payload,
            finished.response.document_fingerprint,
            (*(touched_file.target for touched_file in touched), *finished.removed),
        )
        return finished.response

    @staticmethod
    def _with_recorded_unfinished_steps(
        graph: PipelineGraph,
        on_disk: PipelineGraph | None,
        edited: set[tuple[str | None, str]],
    ) -> PipelineGraph:
        """*graph* with each node whose steps were not read from the request (*edited*), saved
        with unfinished steps, given the list its ``.haute.json`` records in place of the code
        it carries, so the save writes the record as the file holds it (CGEN-11)."""
        from haute._edited_parts import recorded_unfinished_steps, with_recorded_unfinished_steps

        recorded = recorded_unfinished_steps(on_disk) if on_disk is not None else {}
        if not recorded:
            return graph

        def given(scope: str | None, nodes: list[GraphNode]) -> list[GraphNode]:
            out: list[GraphNode] = []
            for node in nodes:
                ref = (scope, node.id)
                config = with_recorded_unfinished_steps(
                    node.data.nodeType, node.data.config, recorded.get(ref), edited=ref in edited
                )
                out.append(node if config is None else node.with_config(config))
            return out

        submodels = {
            definition_id: definition.model_copy(
                update={
                    "graph": definition.graph.model_copy(
                        update={"nodes": given(definition_id, definition.graph.nodes)}
                    )
                }
            )
            for definition_id, definition in (graph.submodels or {}).items()
        }
        return graph.model_copy(
            update={
                "nodes": given(None, graph.nodes),
                "submodels": submodels if graph.submodels is not None else None,
            }
        )

    @staticmethod
    def _saved_parts(
        graph: PipelineGraph,
        edited_steps: Collection[tuple[str | None, str]],
        edited_settings: Collection[tuple[str | None, str]],
    ) -> list[SavedNodeParts]:
        """The saved form of each part this save read from its request, as the file it wrote
        holds it (CGEN-13): for each node in *edited_steps*, the code it loads with (its
        steps' rendering, as a reload builds it, ``NodeData``, and empty when they do not
        render), or, for one written with the raising placeholder, the step list its
        ``.haute.json`` records; and the settings written for each node in
        *edited_settings*."""
        from haute._edited_parts import exact_json, settings_text
        from haute.routes._helpers import unfinished_nodes

        scopes: list[tuple[str | None, PipelineGraph, dict[str, list[str]] | None]] = [
            (None, graph, None)
        ]
        scopes.extend((key, d.graph, _port_inputs(d)) for key, d in (graph.submodels or {}).items())
        parts: list[SavedNodeParts] = []
        for scope, scoped, port_inputs in scopes:
            unfinished = unfinished_nodes(scoped, port_inputs)
            for node in scoped.nodes:
                ref = (scope, node.id)
                steps, settings = ref in edited_steps, ref in edited_settings
                if not (steps or settings):
                    continue
                recorded = unfinished.get(node.id) if steps else None
                parts.append(
                    SavedNodeParts(
                        submodel=scope,
                        node_id=node.id,
                        code=str(node.data.config.get("code") or "")
                        if steps and recorded is None
                        else None,
                        steps=None if recorded is None else exact_json(recorded),
                        settings=settings_text(node.data.config) if settings else None,
                    )
                )
        return parts

    def save_graph_transactionally(
        self,
        *,
        graph: PipelineGraph,
        name: str,
        description: str,
        preamble: str | None,
        source_file: str,
        base_revision: str | None,
        before: PipelineGraph | None = None,
        commit_message: str | None = None,
    ) -> SavePipelineResponse:
        """Save an already-mutated graph through the normal save transaction.

        Server-owned mutations that intentionally persist a graph need the
        same write contract as ``/pipeline/save``: path allowlisting,
        rollback, config filtering, sidecar staging, and post-commit index
        invalidation. This wrapper keeps that contract in one service.
        *before* is the graph the mutation changed, ``None`` for a graph saved
        as it was read: the request is built from the two as the editor builds
        its own (``haute._edited_parts.with_saved_forms``), so only the parts
        the mutation changed are read from it.

        Submodel create/dissolve routes deliberately do not call this method:
        they return transform-only graph edits that remain dirty until Save.
        """
        from haute._edited_parts import with_saved_forms

        return self.save(
            SavePipelineRequest.model_validate(
                {
                    "name": name,
                    "description": description,
                    "graph": with_saved_forms(graph, graph if before is None else before),
                    "preamble": preamble,
                    "source_file": source_file,
                    "sources": graph.sources,
                    "active_source": graph.active_source,
                    "preserved_blocks": graph.preserved_blocks,
                    "base_revision": base_revision,
                }
            ),
            commit_message=commit_message,
        )

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    def validate_graph(self, graph: PipelineGraph, *, source_file: str) -> list[str]:
        """Run the canonical graph/save validation without writing.

        This is the shared dry-run seam. ``save`` calls it before staging any
        file, so application-service planning and the eventual commit cannot
        drift onto separate structural validators.
        """

        self._validate_executable_names(graph)
        self._validate_support_code_names(graph)
        flattened = flatten_graph(graph)
        self._validate_singletons(flattened)
        self._validate_nothing_leaves_a_sink(flattened)
        self._validate_node_configs(graph)
        self._validate_edge_join_roles(flattened)
        self._validate_node_config_inputs(flattened)
        # The sidecar paths a save writes: a reserved device name or two paths one file.
        self._collect_node_configs_recursive(graph)
        self._validate_quote_input_tables_do_not_shadow_nodes(graph)
        self._validate_global_constants(graph)
        py_path = self._resolve_source_file(source_file)
        self._validate_source_file_matches_pipeline_root(py_path)
        self._validate_portable_paths(graph, py_path)
        warnings: list[str] = []
        self._validate_api_inputs_have_schemas(graph, warnings)
        self._validate_transforms_are_runnable(graph, warnings)
        return warnings

    def validate_new_module_files(self, rel_paths: Sequence[str]) -> None:
        """Run the child source/sidecar no-clobber check without writing."""
        self._require_module_files_absent(rel_paths)

    def _derive_definition_file_lifecycle(
        self,
        *,
        parent_path: Path,
        graph: PipelineGraph,
        on_disk: _OnDisk,
    ) -> tuple[list[str], list[str]]:
        """Derive new claims and safe removals at the explicit Save boundary."""
        if on_disk.document is not None:
            persisted = on_disk.graph
            if persisted is None:
                logger.warning(
                    "submodel_lifecycle_baseline_unavailable",
                    path=str(parent_path),
                    error=str(on_disk.parse_error),
                )
                if graph.submodels:
                    raise ConflictError(
                        "Cannot safely save submodel changes because the current "
                        "pipeline cannot be parsed. Reload or repair it first."
                    ) from None
                return [], []
        else:
            persisted = PipelineGraph()

        previous = self._definition_file_map(persisted, parent_path=parent_path)
        submitted = self._definition_file_map(graph, parent_path=parent_path)
        for key in previous.keys() & submitted.keys():
            previous_definition = previous[key]
            submitted_definition = submitted[key]
            if previous_definition.definition_id != submitted_definition.definition_id:
                raise ConflictError(
                    "Submodel module path ownership changed for "
                    f"{submitted_definition.recorded_path!r} "
                    f"(persisted {previous_definition.recorded_path!r}): "
                    f"definition_id {previous_definition.definition_id!r} cannot be "
                    f"replaced by {submitted_definition.definition_id!r}. "
                    "Reload the pipeline before saving."
                )
        added = [submitted[key].recorded_path for key in sorted(submitted.keys() - previous.keys())]

        owned = [
            previous[key]
            for key in sorted(previous.keys() - submitted.keys())
            if self._is_managed_child(previous[key].resolved_path, parent_path=parent_path)
        ]
        if not owned:
            return added, []
        # One audit of the other pipelines however many definitions go.
        referenced = self._definition_files_declared_elsewhere(parent_path)
        if referenced is None:
            return added, []
        removed = [
            definition_file.recorded_path
            for definition_file in owned
            if str(definition_file.resolved_path.resolve()).casefold() not in referenced
        ]
        return added, removed

    def _definition_file_map(
        self,
        graph: PipelineGraph,
        *,
        parent_path: Path,
    ) -> dict[str, _DefinitionFile]:
        """Resolve canonical definition files to cross-platform-safe keys."""
        resolved: dict[str, _DefinitionFile] = {}
        for definition in (graph.submodels or {}).values():
            recorded_path = definition.file
            child_path, _config_base = resolve_definition_file(
                recorded_path, parent_path=parent_path, project_root=self._root
            )
            key = str(child_path.resolve()).casefold()
            existing = resolved.get(key)
            if existing is not None:
                raise ConflictError(
                    f"Submodel definitions {existing.definition_id!r} and "
                    f"{definition.definition_id!r} resolve to the same module file "
                    f"({existing.recorded_path!r}, {recorded_path!r}). "
                    "Give each definition its own module path."
                )
            resolved[key] = _DefinitionFile(
                recorded_path=recorded_path,
                resolved_path=child_path,
                definition_id=definition.definition_id,
            )
        return resolved

    def _is_managed_child(self, child_path: Path, *, parent_path: Path) -> bool:
        """Whether *child_path*'s sidecar records *parent_path* as the pipeline owning it."""
        parent_relative = parent_path.relative_to(self._root).as_posix()
        return load_sidecar(child_path).get("managed_parent") == parent_relative

    def _definition_files_declared_elsewhere(self, parent_path: Path) -> frozenset[str] | None:
        """The resolved, casefolded definition files every other pipeline in the project
        declares, or ``None`` when one cannot be read: a managed child is deleted only
        once no reference to it is proven, so an incomplete audit deletes nothing."""
        from haute.discovery import discover_pipelines
        from haute.routes import _helpers

        try:
            candidates = discover_pipelines(self._root)
        except Exception:
            logger.warning("submodel_reference_audit_failed", exc_info=True)
            return None

        parent_key = str(parent_path.resolve()).casefold()
        referenced: set[str] = set()
        for candidate in candidates:
            candidate = candidate.resolve()
            if str(candidate).casefold() == parent_key:
                continue
            try:
                sibling = _helpers.parse_pipeline_to_graph(
                    candidate,
                    project_root=self._root,
                )
                sibling_paths = self._definition_file_map(
                    sibling,
                    parent_path=candidate,
                )
            except Exception:
                logger.warning(
                    "submodel_reference_audit_incomplete",
                    file=str(candidate),
                    exc_info=True,
                )
                return None
            referenced.update(sibling_paths)
        return frozenset(referenced)

    @staticmethod
    def _validate_edge_join_roles(flattened: PipelineGraph) -> None:
        """Refuse an Edge Join whose inputs are not one ``base`` and one ``join``.

        Its config is its model's (``_validate_node_configs``); its roles are the
        graph's. Flattening supplies the connected role handles for root and
        submodel joins, including cross-boundary inputs.
        """

        from haute._edge_join import resolve_edge_join_role_indices

        incoming_by_target: dict[str, list[GraphEdge]] = defaultdict(list)
        for edge in flattened.edges:
            incoming_by_target[edge.target].append(edge)

        for node in flattened.nodes:
            if not node_spec(node.data.nodeType).input_roles:
                continue
            incoming = incoming_by_target[node.id]
            resolve_edge_join_role_indices(
                [edge.targetHandle for edge in incoming],
            )

    @staticmethod
    def _validate_node_config_inputs(flattened: PipelineGraph) -> None:
        """Hold each node's config to the rules that need its connected input names.

        The Optimiser's and Optimiser Apply's exact input selectors, named against the
        flattened graph's physical edge names.
        """
        from haute._graph_utils import incoming_edge_bindings
        from haute._node_config_models import NODE_CONFIG_MODELS

        try:
            for node in flattened.nodes:
                check_inputs = NODE_CONFIG_MODELS[node.data.nodeType].check_inputs
                if check_inputs is None:
                    continue
                source_names = [
                    input_name for _edge, input_name in incoming_edge_bindings(flattened, node.id)
                ]
                # A refusal names the node as the canvas does (FEG-07).
                check_inputs(node.data.config, source_names, node.data.label or node.id)
        except (ConfigError, ValueError) as exc:
            raise InvalidRequestError(str(exc)) from None

    @staticmethod
    def _validate_singletons(graph: PipelineGraph) -> None:
        """Ensure each singleton group appears at most once in an executable graph."""
        try:
            validate_singleton_groups(graph)
        except ValueError as exc:
            raise InvalidRequestError(str(exc)) from None

    @staticmethod
    def _validate_nothing_leaves_a_sink(flattened: PipelineGraph) -> None:
        """Refuse an edge out of a node type that has no output."""
        # An edge naming an unknown node is refused by codegen's strict topology.
        nodes = flattened.node_map
        for edge in flattened.edges:
            source = nodes.get(edge.source)
            if source is None or source.data.nodeType not in SINK_ONLY_NODE_TYPES:
                continue
            target = nodes.get(edge.target)
            target_label = target.data.label if target is not None else edge.target
            raise InvalidRequestError(
                f"Node {source.data.label!r} ({source.data.nodeType.value}) has no "
                f"output, so it cannot feed {target_label!r}. "
                "Remove that edge. Nothing was saved."
            )

    def _adopt_disk_global_constants_state(self, graph: PipelineGraph, py_path: Path) -> None:
        """Take the global constants load state from the file on disk.

        A request's ``global_constants_error`` is ignored. While the declared
        file on disk fails to load, codegen keeps naming it, the file is
        neither rewritten nor deleted, and a request that carries constants is
        refused rather than overwriting what could not be read.
        """
        error = self._disk_global_constants_error(py_path)
        if error is not None and graph.global_constants:
            raise InvalidRequestError(
                f"Global constants could not be loaded from {GLOBAL_CONSTANTS_FILE}: "
                f"{error} Fix or remove the file, then save again."
            )
        graph.global_constants_error = error

    @staticmethod
    def _disk_global_constants_error(py_path: Path) -> str | None:
        """Why the on-disk pipeline's declared constants file fails to load, or ``None``.

        Only the constructor is read, so an unparseable source (which no save
        can be based on) reports nothing here.
        """
        from haute.parser import load_declared_global_constants

        if not py_path.is_file():
            return None
        try:
            tree = ast.parse(py_path.read_bytes())
        except (SyntaxError, ValueError):
            return None
        try:
            declared = _extract_global_constants_declaration(tree, receiver="pipeline")
        except ParseError as exc:
            return str(exc)
        if not declared:
            return None
        _constants, error = load_declared_global_constants(py_path.parent)
        return error

    @staticmethod
    def _refuse_preamble_global_constants_binding(preamble: str | None, *, label: str) -> None:
        if preamble and preamble_binds_global_constants(preamble):
            raise InvalidRequestError(
                f"{label} binds {GLOBAL_CONSTANTS_NAME!r}, which is reserved for the "
                "pipeline's global constants. Rename it."
            )

    @staticmethod
    def _validate_global_constants(graph: PipelineGraph) -> None:
        """Refuse what would shadow ``global_constants`` or read an undefined constant.

        While the constants file fails to load the definitions are unavailable
        rather than absent, so reads are not checked against them.
        """
        SavePipelineService._refuse_preamble_global_constants_binding(
            graph.preamble, label="The preamble"
        )
        for definition_id, definition in (graph.submodels or {}).items():
            SavePipelineService._refuse_preamble_global_constants_binding(
                definition.graph.preamble, label=f"Submodel {definition_id!r}'s preamble"
            )
        constants_by_name = {constant.name: constant for constant in graph.global_constants}
        defined = set(constants_by_name)
        check_reads = graph.global_constants_error is None
        for node in SavePipelineService._iter_nodes_recursive(graph):
            label = node.data.label
            config = node.data.config
            if any(code_binds_global_constants(code) for code in node_code_sources(config)):
                raise InvalidRequestError(
                    f"Node {label!r}'s code binds {GLOBAL_CONSTANTS_NAME!r}, which is "
                    "reserved for the pipeline's global constants. Rename the variable."
                )
            if not check_reads:
                continue
            step_problems = node_step_constant_problems(node, constants_by_name)
            if step_problems:
                step_index, reason = step_problems[0]
                raise InvalidRequestError(f"Node {label!r}, step {step_index + 1}: {reason}")
            reads = node_constant_reads(config)
            undefined = sorted(reads - defined) if isinstance(reads, frozenset) else []
            if undefined:
                raise InvalidRequestError(
                    f"Node {label!r} reads global constant(s) {undefined} that the "
                    "pipeline does not define. Define them in the Constants pane or "
                    "correct the names."
                )

    @staticmethod
    def _global_constant_source_warnings(
        graph: PipelineGraph,
        sources: Sequence[str],
    ) -> list[str]:
        """One warning per split constant and pipeline source it holds no value for."""
        return [
            f"Global constant {constant.name!r} has no value for source {source!r}."
            for constant in graph.global_constants
            if constant.by_source is not None
            for source in sources
            if source not in constant.by_source
        ]

    def _validate_support_code_names(self, graph: PipelineGraph) -> None:
        """Refuse names that collide with support code, or support code with itself.

        The utility files are read where the executor imports them from: the
        pipeline directory, then the project root.
        """
        from haute._executable_names import format_name_violations
        from haute._support_code_names import support_code_violations, utility_reader

        violations = support_code_violations(graph, utility_reader(self._pipeline_root, self._root))
        if violations:
            raise InvalidRequestError(format_name_violations(violations))

    @staticmethod
    def _validate_executable_names(graph: PipelineGraph) -> None:
        """Refuse what codegen's executable-name check refuses, before generating.

        Node and occurrence names are unique ignoring case across the pipeline
        and its submodels. That is a policy, not an execution need (submodel
        children run under qualified ids): one name means one node in labels,
        traces, messages and generated files. Reserved and built-in names, and
        reserved inputs, would rebind what the generated module binds itself.
        """
        from haute.codegen import check_executable_names

        try:
            check_executable_names(graph)
        except ParseError as exc:
            raise InvalidRequestError(str(exc)) from None

    @staticmethod
    def _validate_node_configs(graph: PipelineGraph) -> None:
        """Hold every node's config to its node type's config model before anything is written.

        The root graph and each embedded submodel graph: an undeclared key a write would
        lose, a workbench node's tables or sample (given from the form, never saved), and
        a value of the wrong type or one its engine refuses. An unfinished config saves.
        """
        from haute._config_validation import CONFIG_REFUSALS, validate_node_config

        graphs = [graph, *SavePipelineService._iter_embedded_submodel_graphs(graph)]
        for scoped_graph in graphs:
            for node in scoped_graph.nodes:
                try:
                    validate_node_config(
                        node.data.nodeType,
                        node.data.config,
                        require_complete=False,
                        node_label=node.data.label,
                    )
                except (ConfigError, ParseError) as exc:
                    if exc.context.get("unrecognized_config_keys") or exc.context.get(
                        "removed_config_keys"
                    ):
                        raise InvalidRequestError(f"{exc.message} Nothing was saved.") from None
                    raise InvalidRequestError(
                        f"Invalid {node.data.nodeType.value} config for "
                        f"node {node.data.label!r}: {exc}"
                    ) from exc
                except CONFIG_REFUSALS as exc:
                    raise InvalidRequestError(
                        f"Invalid {node.data.nodeType.value} config for "
                        f"node {node.data.label!r}: {exc}"
                    ) from exc

    def _validate_portable_paths(self, graph: PipelineGraph, py_path: Path) -> None:
        """Refuse a node's path that another checkout of the project would not read as this
        one does (:func:`haute._path_resolution.portable_path_refusal`): one outside the
        project, an absolute one, one with a Windows drive letter, and one spelled in
        another letter case than the file on disk. Every path setting of every node, the
        root graph's and each submodel's, is checked, and each refusal names its node and
        what to write. A save that stored such a path would run here and fail on a
        computer or system that reads it otherwise, a Linux CI job among them.
        """
        from haute.execution import node_path_refusals

        problems = [
            problem
            for scoped_graph in [graph, *self._iter_embedded_submodel_graphs(graph)]
            for node in scoped_graph.nodes
            for problem in node_path_refusals(
                node, pipeline_dir=py_path.parent, project_root=self._root
            )
        ]
        if problems:
            raise InvalidRequestError(" ".join([*problems, "Nothing was saved."]))

    @staticmethod
    def _validate_quote_input_tables_do_not_shadow_nodes(graph: PipelineGraph) -> None:
        """Refuse a Quote Input table labelled like another node's function name.

        A table's label is its frame handle, the input name a consumer's
        parameter carries. The parser also infers an edge from any parameter
        named like a node, so a consumer of frame ``quotes`` beside a node
        ``quotes`` would be bound to both and the saved file would not reload.
        Names are global across the pipeline and its submodels (see
        :meth:`_validate_executable_names`); the Quote Input's own name
        is exempt, since its explicit connection already covers that edge.
        A Workbench Input holds no tables, being given the form's where it
        runs, so the tables its connections take are the ones checked.
        """
        scoped = [
            graph,
            *(g for _, g in SavePipelineService._iter_named_embedded_submodel_graphs(graph)),
        ]
        labels_by_name = {
            _sanitize_func_name(node.data.label): node.data.label
            for scoped_graph in scoped
            for node in scoped_graph.nodes
            if node.data.nodeType not in STRUCTURAL_NODE_TYPES
        }
        for scoped_graph in scoped:
            for node in scoped_graph.nodes:
                if node.data.nodeType not in REQUEST_INPUT_NODE_TYPES:
                    continue
                spec = node_spec(node.data.nodeType)
                kind = spec.display_name
                if spec.workbench:
                    labels = [
                        edge.sourceHandle for edge in scoped_graph.edges if edge.source == node.id
                    ]
                else:
                    tables = node.data.config.get("tables")
                    if not isinstance(tables, list):
                        continue
                    labels = [
                        table.get("label") if isinstance(table, dict) else None for table in tables
                    ]
                own_name = _sanitize_func_name(node.data.label)
                for label in labels:
                    if not isinstance(label, str) or label == own_name:
                        continue
                    clashing = labels_by_name.get(label)
                    if clashing is None:
                        continue
                    raise InvalidRequestError(
                        f"{kind} {node.data.label!r} has a table {label!r} named "
                        f"like the node {clashing!r}. A step or parameter reading "
                        f"{label!r} would read both, so the pipeline could not be "
                        "reloaded. Rename the table or the node. Nothing was saved."
                    )

    @staticmethod
    def _iter_named_embedded_submodel_graphs(
        graph: PipelineGraph,
    ) -> Iterator[tuple[str, PipelineGraph]]:
        """Yield canonical ``(definition_id, definition_graph)`` pairs."""
        for definition_id, definition in (graph.submodels or {}).items():
            yield definition_id, definition.graph

    @staticmethod
    def _iter_nodes_recursive(graph: PipelineGraph) -> Iterator[GraphNode]:
        yield from graph.nodes
        for nested in SavePipelineService._iter_embedded_submodel_graphs(graph):
            yield from SavePipelineService._iter_nodes_recursive(nested)

    def _resolve_source_file(self, source_file: str) -> Path:
        """Resolve and validate the main ``.py`` path."""
        if not source_file:
            raise InvalidRequestError(
                "source_file is required \u2014 the frontend must track"
                " and send the original pipeline file path"
            )
        return contained_path(self._root, source_file)

    def _validate_source_file_matches_pipeline_root(self, py_path: Path) -> None:
        """Reject saves whose source file does not belong to ``pipeline_root``."""
        if not is_contained(self._pipeline_root, py_path):
            raise InvalidRequestError(
                "source_file must be under the active pipeline directory; "
                "refusing to write modules/config for a different pipeline."
            )

    # ------------------------------------------------------------------
    # Path allowlist
    # ------------------------------------------------------------------

    def _validate_output_rel_path(self, rel_path: str, source_file: str) -> Path:
        """Return the absolute output path for *rel_path* after safety checks.

        Accepts only two families of codegen output paths:

        * The main pipeline file, matching *source_file* exactly
          (normalised POSIX form).
        * Module files under ``modules/`` (no nested escapes — the
          normalised path must still start with ``modules/``).

        Any other shape — absolute path, traversal (``..``), alternative
        prefixes, symlink-escape candidates — raises HTTP 400 and the
        surrounding save transaction rolls back.  We fail loudly rather
        than silently skipping so a malformed codegen output cannot
        produce a half-saved pipeline.
        """
        normalised = _project_relative(rel_path, what="Codegen output path")

        # Reserved device names are rejected on EVERY platform, mirroring the
        # casefold collision guards: a generated ``modules/NUL.py`` (or a main
        # file named ``CON.py``) names a device, not a file, on Windows — any
        # extension, any casing. Rejecting on every platform keeps a pipeline
        # saved on Linux/macOS loadable on a Windows checkout.
        from haute._config_io import is_windows_reserved_filename

        filename = normalised.rsplit("/", 1)[-1]
        if is_windows_reserved_filename(filename):
            raise InvalidRequestError(
                f"Codegen output filename {filename!r} is a reserved "
                "device name on Windows. Windows treats a filename whose "
                "stem is CON, PRN, AUX, NUL, COM1-COM9 or LPT1-LPT9 (any "
                "casing, any extension) as a device, not a file, so it "
                "cannot be written or checked out there. The name is "
                "rejected on every platform so a pipeline saved here "
                "stays loadable on a Windows checkout. Rename the node "
                "or submodel before saving."
            )

        allowed_main = (source_file or "").replace("\\", "/")

        out_path: Path | None
        is_main = bool(allowed_main) and normalised == allowed_main
        if is_main:
            out_path = (self._root / normalised).resolve()
        else:
            out_path = self._resolve_module_output_path(normalised)
        if out_path is None:
            logger.warning(
                "save_reject_output_path",
                rel_path=rel_path,
                allowed_main=allowed_main,
            )
            raise InvalidRequestError(
                "Codegen produced an output path outside the allowed set "
                "(main pipeline file or 'modules/<name>.py')."
            )

        # Defence in depth: even after the prefix check, the resolved path
        # must still sit under the project root.  A symlink inside
        # ``modules/`` pointing outside the repo would bypass the string
        # check but fail here.  Codegen output is not request input, so this
        # stays a 400 rather than the containment check's 403.
        try:
            contained_path(self._root, out_path)
        except PathOutsideProjectError:
            logger.warning(
                "save_reject_output_path_resolve",
                rel_path=rel_path,
                resolved=str(out_path),
            )
            raise InvalidRequestError(
                "Codegen output path resolves outside the project root."
            ) from None
        return out_path

    def _resolve_module_output_path(self, normalised: str) -> Path | None:
        """Resolve an allowed submodel output path, or return ``None``."""
        modules_dir = (self._pipeline_root / "modules").resolve()
        if normalised.startswith(_MODULES_PREFIX) and normalised.count("/") == 1:
            out_path = (modules_dir / normalised.removeprefix(_MODULES_PREFIX)).resolve()
        else:
            out_path = (self._root / normalised).resolve()

        try:
            contained_path(self._root, out_path)
        except PathOutsideProjectError:
            return None
        try:
            relative_to_modules = out_path.relative_to(modules_dir)
        except ValueError:
            return None
        if len(relative_to_modules.parts) != 1 or out_path.suffix != ".py":
            return None
        return out_path

    def _resolve_module_delete_file(self, rel_path: str) -> Path:
        """Resolve a module file scheduled for deletion through the module allowlist."""
        normalised = _project_relative(rel_path, what="Submodel delete path")
        target = self._resolve_module_output_path(normalised)
        if target is None:
            raise InvalidRequestError(
                "Submodel delete path must resolve to a direct child of "
                "the active pipeline's modules/ directory."
            )

        return target

    def _resolve_existing_module_delete_file(self, rel_path: str) -> Path:
        """Resolve a module deletion to the existing parser-compatible file."""
        normalised = _project_relative(rel_path, what="Submodel delete path")

        target, _base = resolve_submodel_reference(
            normalised,
            pipeline_dir=self._pipeline_root,
            project_root=self._root,
        )
        if target.exists():
            return target
        return self._resolve_module_delete_file(normalised)

    def _require_module_files_absent(self, rel_paths: Sequence[str]) -> set[str]:
        """Reject source/sidecar collisions and return canonical target keys."""
        targets = [self._resolve_module_delete_file(rel_path) for rel_path in rel_paths]
        seen: set[str] = set()
        for target in targets:
            # Fully resolved, casefolded keys — the same normalisation
            # `_prepare_managed_child_sidecars` applies to metadata paths.
            folded_target = str(target.resolve()).casefold()
            if folded_target in seen:
                raise ConflictError("The requested submodel module path is duplicated.")
            seen.add(folded_target)
            parent = target.parent
            if not parent.exists():
                continue
            if not parent.is_dir():
                raise ConflictError("The submodel modules path is already occupied by a file.")
            candidates = {candidate.name.casefold(): candidate for candidate in parent.iterdir()}
            protected_names = (
                ("module", target.name),
                ("sidecar", target.with_suffix(".haute.json").name),
            )
            for kind, protected_name in protected_names:
                collision = candidates.get(protected_name.casefold())
                if collision is None:
                    continue
                relative = collision.relative_to(self._root).as_posix()
                raise ConflictError(
                    f"Submodel {kind} {relative!r} already exists. "
                    "Choose a different submodel name."
                )
        return seen

    def _resolve_managed_module_claims(
        self,
        rel_paths: Sequence[str],
        *,
        absent_module_paths: set[str],
    ) -> set[str]:
        """Validate that ownership claims are exactly no-clobber targets."""
        claimed: set[str] = set()
        for rel_path in rel_paths:
            target = self._resolve_module_delete_file(rel_path)
            key = str(target.resolve()).casefold()
            if key in claimed:
                raise ValueError("A managed submodel module claim was duplicated.")
            if key not in absent_module_paths:
                raise ValueError("Managed submodel module claims must also be no-clobber targets.")
            claimed.add(key)
        return claimed

    def _prepare_managed_child_sidecars(
        self,
        *,
        parent_path: Path,
        graph: PipelineGraph,
        claimed_module_paths: set[str],
    ) -> list[_ManagedChildSidecar]:
        """Resolve child ownership from disk or an explicit-Save new-file claim."""
        parent_relative = parent_path.relative_to(self._root).as_posix()
        remaining_claims = set(claimed_module_paths)
        prepared: list[_ManagedChildSidecar] = []
        seen: set[str] = set()

        for name, definition in (graph.submodels or {}).items():
            recorded_path = definition.file
            child_path, _config_base = resolve_definition_file(
                recorded_path, parent_path=parent_path, project_root=self._root
            )
            key = str(child_path.resolve()).casefold()
            if key in seen:
                continue
            seen.add(key)

            is_claimed = key in claimed_module_paths
            existing_owner = load_sidecar(child_path).get("managed_parent")
            is_existing_owner = existing_owner == parent_relative

            if not (is_claimed or is_existing_owner):
                continue

            remaining_claims.discard(key)
            prepared.append(
                _ManagedChildSidecar(
                    source_path=child_path,
                    graph=definition.graph,
                    port_inputs=_port_inputs(definition),
                )
            )

        if remaining_claims:
            # Client-reachable: a parent pipeline nested below the pipeline
            # root records "modules/<name>.py" relative to its own directory,
            # which never matches the allowlist target under the root's
            # modules/ directory. Fail cleanly before any write.
            raise InvalidRequestError(
                "Submodel module claim does not match the pipeline's recorded "
                "module path. The parent pipeline must live directly in the "
                "active pipeline directory."
            )
        return prepared

    # ------------------------------------------------------------------
    # Writes — route every disk write through Writer for self-write safety
    # ------------------------------------------------------------------

    def _stage_write(
        self,
        out_path: Path,
        code: str,
        touched: list[_TouchedFile],
    ) -> None:
        """Commit one file through Writer, recording rollback state first.

        Writer's mark_self_write callback fires immediately before the
        rename so the file-watcher sees a coherent self-write event for
        every file, not just the last one of a long save.
        """
        self._require_artifact_identity(out_path)
        _stage_artifact_write_bytes(out_path, code.encode("utf-8"), touched)

    def _stage_delete(self, target: Path, touched: list[_TouchedFile]) -> None:
        """Delete one file after recording enough state to restore it."""
        self._require_artifact_identity(target)
        _stage_artifact_delete(target, touched)

    # ------------------------------------------------------------------
    # Code generation
    # ------------------------------------------------------------------

    def _generate_code(
        self,
        body: SavePipelineRequest,
        graph: PipelineGraph,
        py_path: Path,
    ) -> list[tuple[Path, str]]:
        """The ``.py`` files the save writes, by absolute path: the generated code through
        the output allowlist, then an empty package marker in each ``modules/`` folder a
        definition module is written into that has none. Nothing is written here, so the
        save's record can name every file before the first is replaced."""
        from haute._io import read_user_source
        from haute.codegen import graph_to_code, graph_to_code_multi

        self._validate_source_file_matches_pipeline_root(py_path.resolve())

        def read_existing(rel_path: str) -> str | None:
            # The file a generated path overwrites, so its functions keep their order
            # (READ-12); a path refused here is refused again when it is resolved.
            try:
                out_path = self._validate_output_rel_path(rel_path, body.source_file)
            except (HauteError, ValueError):
                return None
            return read_user_source(out_path)[1] if out_path.is_file() else None

        if graph.submodels:
            files = graph_to_code_multi(
                graph,
                pipeline_name=body.name,
                description=body.description,
                preamble=body.preamble or "",
                source_file=body.source_file,
                preserved_blocks=body.preserved_blocks or None,
                read_existing=read_existing,
            )
        else:
            files = {
                body.source_file: graph_to_code(
                    graph,
                    pipeline_name=body.name,
                    description=body.description,
                    preamble=body.preamble or "",
                    preserved_blocks=body.preserved_blocks or None,
                    existing_source=read_existing(body.source_file),
                )
            }
        return self._resolve_generated_code_files(files, body.source_file)

    def _resolve_generated_code_files(
        self, files: dict[str, str], source_file: str
    ) -> list[tuple[Path, str]]:
        """Generated ``.py`` files by absolute path, through the shared output allowlist."""
        from haute._io import read_user_source
        from haute.codegen import keep_module_docstring

        # Resolve and collision-check every path BEFORE any write, comparing
        # casefolded for the same reason as the config-sidecar guards:
        # distinct rel-paths like ``modules/Pricing.py`` / ``modules/pricing.py``
        # are the SAME file on the case-insensitive filesystems macOS and
        # Windows default to, where the second write silently overwrites the
        # first. Rejecting on every platform keeps a pipeline saved on Linux
        # loadable on a macOS/Windows checkout.
        resolved: list[tuple[Path, str]] = []
        seen: dict[str, str] = {}
        for rel_path, code in files.items():
            out_path = self._validate_output_rel_path(rel_path, source_file)
            folded = str(out_path).casefold()
            if folded in seen:
                raise InvalidRequestError(
                    f"Codegen produced duplicate output path: {seen[folded]!r} "
                    f"and {rel_path!r} name the same file on the "
                    "case-insensitive filesystems macOS and Windows "
                    "default to. Rename one of the modules before saving."
                )
            seen[folded] = rel_path
            if out_path.is_file():
                # A docstring the analyst wrote is kept; codegen's is written only
                # for a file that has none (READ-02).
                code = keep_module_docstring(code, read_user_source(out_path)[1])
            resolved.append((out_path, code))
        # A regular package, so ``from modules import x`` imports the module beside this
        # pipeline and never a ``modules`` folder found elsewhere on ``sys.path``. One
        # that exists is the project's, and is left as it is.
        packages = {
            out_path.parent
            for (rel_path, _code), (out_path, _) in zip(files.items(), resolved, strict=True)
            if rel_path.replace("\\", "/").startswith(f"{SUBMODEL_PACKAGE}/")
        }
        for package in sorted(packages):
            if not (package / "__init__.py").exists():
                resolved.append((package / "__init__.py", ""))
        return resolved

    def _write_code(
        self, code_files: Sequence[tuple[Path, str]], touched: list[_TouchedFile]
    ) -> None:
        """Write the generated ``.py`` files, each through ``Writer`` (a per-rename
        mark_self_write callback) with its rollback state recorded in *touched*."""
        for out_path, code in code_files:
            self._stage_write(out_path, code, touched)

    def _project_file(self, path: Path) -> str:
        """*path*, inside the project, as its record names it: relative, ``/``-separated."""
        return path.resolve().relative_to(self._root).as_posix()

    # ------------------------------------------------------------------
    # JSON apiInput schema validation (no on-disk mutation)
    # ------------------------------------------------------------------

    def _validate_api_inputs_have_schemas(self, graph: PipelineGraph, warnings: list[str]) -> None:
        """Emit a non-blocking warning per Quote Input with its file chosen and no ``tables[]``.

        Per D2 / B5: empty ``tables`` is a non-blocking state. The
        pipeline can be saved without being functional; the warning is
        a navigational aid pointing the user at the next step.
        """
        for node in graph.nodes:
            if node.data.nodeType not in REQUEST_INPUT_NODE_TYPES:
                continue
            cfg = node.data.config
            # No file chosen yet (a Workbench Input reads none): no tables to ask for.
            if not quote_input_reads_tables(cfg):
                continue
            tables = cfg.get("tables")
            if isinstance(tables, list) and tables:
                continue
            label = node.data.label or node.id
            warnings.append(
                f"API Input node {label!r} has no tables yet. "
                "Open the node and click Infer Tables to populate the schema."
            )

    def _validate_transforms_are_runnable(self, graph: PipelineGraph, warnings: list[str]) -> None:
        """Emit a non-blocking warning per transform that has no code yet.

        A transform's output is whatever its code assigns to ``df``; with no
        code there is nothing to return, whatever the input count — there is
        no implicit passthrough. That is an ordinary state for a graph the
        user is still building, so — as with an API Input that has no tables
        yet — it does not block the save. Codegen emits a placeholder body that
        raises if the pipeline is actually run, and this warning points at the
        node so the user is not surprised by that later.
        """
        from haute._builders import stepped_code_problem
        from haute._graph_utils import edge_input_name
        from haute._node_specs import node_spec
        from haute._polars_steps import is_stepped_config, step_input_names

        scoped_graphs = [graph, *self._iter_embedded_submodel_graphs(graph)]
        for scoped_graph in scoped_graphs:
            node_map = {node.id: node for node in scoped_graph.nodes}
            upstream_counts: dict[str, int] = {}
            incoming: dict[str, list] = {}
            for edge in scoped_graph.edges:
                upstream_counts[edge.target] = upstream_counts.get(edge.target, 0) + 1
                incoming.setdefault(edge.target, []).append(edge)

            for node in scoped_graph.nodes:
                node_type = node.data.nodeType
                config = node.data.config
                if is_stepped_config(node_type, config):
                    edge_names = [
                        edge_input_name(edge, node_map[edge.source], submodels=graph.submodels)
                        for edge in incoming.get(node.id, [])
                        if edge.source in node_map
                    ]
                    problem = stepped_code_problem(
                        config, node_type, step_input_names(node_type, edge_names)
                    )
                    if problem is not None:
                        label = node.data.label or node.id
                        warnings.append(
                            f"{node_spec(node_type).display_name} node {label!r} has an incomplete "
                            f"step list ({problem}). It will save, but running the pipeline "
                            "will fail until the step is completed."
                        )
                    continue
                if node_spec(node_type).code != "transform":
                    continue
                if str(config.get("code") or "").strip():
                    continue
                count = upstream_counts.get(node.id, 0)
                label = node.data.label or node.id
                if count == 0:
                    detail = "has no inputs connected and no code"
                elif count == 1:
                    detail = "has no code to transform its input"
                else:
                    detail = f"combines {count} inputs but has no code to combine them"
                warnings.append(
                    f"Transform node {label!r} {detail}. It will save, but running "
                    "the pipeline will fail until you add code to the node."
                )

    # ------------------------------------------------------------------
    # Config file I/O
    # ------------------------------------------------------------------

    def _config_files(self, graph: PipelineGraph) -> dict[Path, str]:
        """The per-node config JSON files the save writes, by absolute path, and the
        constants file when it loads; nothing is written here."""
        # `_prev_config_files` is set at the top of `save()` from the
        # on-disk graph, not rotated from the previous `_last`.  See
        # `_compute_disk_prev_config_files` for rationale.
        self._last_config_files = self._collect_node_configs_recursive(graph)
        if graph.global_constants and graph.global_constants_error is None:
            from haute._config_io import global_constants_json

            self._last_config_files[GLOBAL_CONSTANTS_FILE] = global_constants_json(
                graph.global_constants
            )
        files: dict[Path, str] = {}
        for rel_path, json_content in self._last_config_files.items():
            out_path = (self._pipeline_root / rel_path).resolve()
            if not is_contained(self._pipeline_root, out_path):
                # A link out of the pipeline folder: writing would leave it,
                # and skipping would drop the edit while the save succeeds.
                raise InvalidRequestError(
                    f"Cannot save {rel_path}: it resolves outside the pipeline folder. "
                    "Replace the link with a folder inside the project, then save again."
                )
            files[out_path] = json_content
        return files

    def _write_config_files(
        self, config_files: Mapping[Path, str], touched: list[_TouchedFile]
    ) -> None:
        """Write the per-node config JSON files, recording rollback state in *touched*."""
        for out_path, json_content in config_files.items():
            self._stage_write(out_path, json_content, touched)

    @staticmethod
    def _iter_embedded_submodel_graphs(graph: PipelineGraph) -> Iterator[PipelineGraph]:
        for definition in (graph.submodels or {}).values():
            yield definition.graph

    @staticmethod
    def _collect_node_configs_recursive(graph: PipelineGraph) -> dict[str, str]:
        """Collect configs from the parent graph and embedded submodel graphs."""
        from haute._config_io import collect_node_configs

        SavePipelineService._validate_unique_config_paths_in_graph(graph)
        configs: dict[str, str] = dict(collect_node_configs(graph))
        for nested in SavePipelineService._iter_embedded_submodel_graphs(graph):
            SavePipelineService._merge_config_maps(
                configs,
                SavePipelineService._collect_node_configs_recursive(nested),
            )
        return configs

    @staticmethod
    def _validate_unique_config_paths_in_graph(graph: PipelineGraph) -> None:
        from haute._config_io import (
            config_path_for_node,
            is_windows_reserved_filename,
            node_emits_sidecar,
        )

        # Compare paths casefolded: labels differing only in case (``Foo`` /
        # ``foo``) sanitize to distinct Python identifiers, but their sidecars
        # (``Foo.json`` / ``foo.json``) are the SAME file on the
        # case-insensitive filesystems macOS and Windows default to, where the
        # second write silently overwrites the first. Rejecting the collision
        # on every platform keeps a pipeline saved on Linux loadable on a
        # macOS/Windows checkout.
        #
        # Reserved device names get the same all-platform treatment: a label
        # like ``CON`` sanitizes to a valid identifier, but its sidecar
        # ``CON.json`` names the console device, not a file, on Windows —
        # regardless of extension. Rejecting on every platform keeps a
        # pipeline saved on Linux/macOS loadable on a Windows checkout.
        seen: dict[str, str] = {}
        duplicates: set[str] = set()
        reserved: set[str] = set()
        for node in graph.nodes:
            nt = node.data.nodeType
            if not node_emits_sidecar(node):
                continue
            func_name = _sanitize_func_name(node.data.label)
            rel_path = config_path_for_node(nt, func_name).as_posix()
            if is_windows_reserved_filename(f"{func_name}.json"):
                reserved.add(rel_path)
            folded = rel_path.casefold()
            if folded in seen:
                duplicates.update((seen[folded], rel_path))
            else:
                seen[folded] = rel_path
        SavePipelineService._raise_reserved_device_filenames(reserved)
        SavePipelineService._raise_config_path_conflicts(duplicates)

    @staticmethod
    def _merge_config_maps(target: dict[str, str], incoming: dict[str, str]) -> None:
        # Casefolded comparison for the same reason as
        # ``_validate_unique_config_paths_in_graph``: a parent node and a
        # submodel child whose sidecar paths differ only in case would
        # silently clobber each other on a case-insensitive filesystem.
        duplicates: set[str] = set()
        folded_target = {key.casefold(): key for key in target}
        for rel_path, content in incoming.items():
            folded = rel_path.casefold()
            if folded in folded_target:
                duplicates.update((folded_target[folded], rel_path))
                continue
            target[rel_path] = content
            folded_target[folded] = rel_path
        SavePipelineService._raise_config_path_conflicts(duplicates)

    @staticmethod
    def _raise_reserved_device_filenames(paths: set[str]) -> None:
        if not paths:
            return
        formatted = ", ".join(repr(path) for path in sorted(paths))
        raise InvalidRequestError(
            f"Filename is a reserved device name on Windows: {formatted}. "
            "Windows treats a filename whose stem is CON, PRN, AUX, NUL, "
            "COM1-COM9 or LPT1-LPT9 (any casing, any extension) as a "
            "device, not a file, so it cannot be written or checked out "
            "there. The name is rejected on every platform so a pipeline "
            "saved here stays loadable on a Windows checkout. Rename the "
            "node before saving."
        )

    @staticmethod
    def _raise_config_path_conflicts(paths: set[str]) -> None:
        if not paths:
            return
        formatted = ", ".join(repr(path) for path in sorted(paths))
        raise InvalidRequestError(
            f"Duplicate config sidecar path detected: {formatted}. "
            "Sidecar filenames are compared case-insensitively, because "
            "case-insensitive filesystems (macOS, Windows) treat names "
            "differing only in case as the same file. Rename one of the "
            "nodes before saving."
        )

    def _stale_config_files(self) -> list[Removal]:
        """The config JSON files THIS pipeline owned on disk and the save no longer writes,
        each with the digest of the bytes it holds now, for the save to remove once it has
        committed.

        Only files in the diff (prev - current) are named.  Prev is the
        set of configs the on-disk pipeline graph referenced before this
        save ran (computed at the top of `save()` via
        `_compute_disk_prev_config_files`).  This preserves files that
        haute did not write — manual edits, files from other tools, or
        residue from older haute versions we don't recognise — per the
        Bundle 6 trust model (`notes-haute/security/SECURITY.md` §3
        "Stable-layer file ownership").

        Before Bundle 6 sub-task C, a missing `_prev_config_files`
        triggered a full-scan fallback that deleted any unknown JSON in
        every `config/<type>/` folder — actively violating the trust
        model.  That fallback is gone; the safe answer when we can't
        compute prev (no .py yet, .py unparseable) is to delete nothing
        and let the user clean up via the file tree if desired.
        """
        prev = getattr(self, "_prev_config_files", {}) or {}
        current = getattr(self, "_last_config_files", {})

        # Compute the stale diff casefolded, mirroring the collision guards in
        # `_validate_unique_config_paths_in_graph` / `_merge_config_maps`:
        # after a case-only node rename (``Foo`` → ``FOO``), prev's
        # ``Foo.json`` and current's ``FOO.json`` are the SAME on-disk file on
        # the case-insensitive filesystems macOS and Windows default to — this
        # save has just rewritten it in place, so unlinking the prev casing
        # would delete the freshly written survivor. Excluding casefold matches on
        # every platform means a case-only rename on case-SENSITIVE Linux
        # leaves the old-cased file behind as harmless residue; data safety on
        # macOS/Windows wins over Linux tidiness.
        keep_folded = {rel.casefold() for rel in current}
        stale: list[Removal] = []
        for rel in sorted(prev):
            if rel.casefold() in keep_folded:
                continue
            stale_path = (self._pipeline_root / rel).resolve()
            if not is_contained(self._pipeline_root, stale_path) or not stale_path.is_file():
                continue
            stale.append(Removal(self._project_file(stale_path), _artifact_digest(stale_path)))
        return stale

    def _compute_disk_prev_config_files(self, on_disk: _OnDisk) -> dict[str, str]:
        """Return the rel-path → JSON map for configs the on-disk graph
        references, used as the stale-cleanup diff baseline.

        Bundle 6 sub-task C — this is THE source of truth for "what
        does haute currently own on disk".  It's computed at the top of
        `save()` before any writes start, so it captures the graph
        haute previously persisted (rather than the new graph the save
        is about to write).

        Returns an empty mapping when:
          - the .py file doesn't exist yet (truly first save of a brand
            new pipeline — nothing on disk to own);
          - the .py file can't be parsed (mid-edit corruption, encoding
            issue, etc. — we have no evidence of ownership, so the
            safe answer is "delete nothing").

        Both cases produce ``stale = {} - current = {}``, so
        `_stale_config_files` names nothing.  Hand-added
        configs, configs from other tools, and configs from older
        haute versions are preserved by virtue of never appearing in
        any parsed graph's reference set.
        """
        if on_disk.document is None:
            return {}
        disk_graph = on_disk.graph
        if disk_graph is None:
            logger.warning(
                "stale_cleanup_baseline_unavailable",
                path=on_disk.document.source_file,
                error=str(on_disk.parse_error),
                detail=(
                    "on-disk pipeline could not be parsed; stale-config "
                    "cleanup will preserve all unknown files this save"
                ),
            )
            return {}
        try:
            prev = self._collect_node_configs_recursive(disk_graph)
            # A declared constants file that loads is this pipeline's to retire
            # when its last constant goes; one that fails to load is left alone.
            constants_path = self._pipeline_root / GLOBAL_CONSTANTS_FILE
            if (
                disk_graph._parser_global_constants_declared
                and disk_graph.global_constants_error is None
                and constants_path.is_file()
            ):
                prev[GLOBAL_CONSTANTS_FILE] = constants_path.read_text(encoding="utf-8")
            return prev
        except RequestRefusedError as exc:
            logger.warning(
                "stale_cleanup_baseline_unavailable",
                path=on_disk.document.source_file,
                error=str(exc.detail),
                detail=(
                    "on-disk pipeline has ambiguous config ownership; "
                    "stale-config cleanup will preserve all unknown files this save"
                ),
            )
            return {}

    # ------------------------------------------------------------------
    # Sidecar persistence
    # ------------------------------------------------------------------

    @staticmethod
    def _write_sidecar(
        py_path: Path,
        graph: PipelineGraph,
        sources: list[str],
        active_source: str,
        touched: list[_TouchedFile] | None = None,
        *,
        managed_parent: str | None = None,
        port_inputs: Mapping[str, Sequence[str]] | None = None,
        identity_check: Callable[[Path], None] | None = None,
    ) -> list[str]:
        """Persist node positions and source state to ``.haute.json``.

        Returns the list of non-fatal warnings emitted by
        ``save_sidecar`` (sanitized-name collisions).
        *touched* records rollback state when called from the
        transactional save path; unit tests can omit it.
        """
        graph.sources = sources
        graph.active_source = active_source
        sidecar_path = py_path.with_suffix(".haute.json")
        if touched is not None:
            # Snapshot for rollback: the transactional save needs to
            # restore the previous sidecar bytes if a later step fails.
            if identity_check is not None:
                identity_check(sidecar_path)
            previous_bytes: bytes | None = None
            if sidecar_path.exists():
                previous_bytes = sidecar_path.read_bytes()
            touched.append(_TouchedFile(target=sidecar_path, previous_bytes=previous_bytes))
        warnings = save_sidecar(
            py_path, graph, managed_parent=managed_parent, port_inputs=port_inputs
        )
        if touched is not None:
            # Record the committed identity so rollback restores only our bytes; a sidecar
            # that already held them was not written.
            previous = touched[-1].previous_bytes
            touched[-1] = touched[-1]._replace(
                written_digest=_artifact_digest(sidecar_path),
                unchanged=previous is not None and previous == sidecar_path.read_bytes(),
            )
        return warnings

    def _write_managed_submodel_sidecars(
        self,
        *,
        parent_path: Path,
        managed_children: Sequence[_ManagedChildSidecar],
        touched: list[_TouchedFile],
    ) -> list[str]:
        """Persist positions for children whose ownership passed preflight."""
        parent_relative = parent_path.relative_to(self._root).as_posix()
        warnings: list[str] = []
        for child in managed_children:
            warnings.extend(
                self._write_sidecar(
                    child.source_path,
                    child.graph,
                    child.graph.sources,
                    child.graph.active_source,
                    touched,
                    managed_parent=parent_relative,
                    port_inputs=child.port_inputs,
                    identity_check=self._require_artifact_identity,
                )
            )
        return warnings
