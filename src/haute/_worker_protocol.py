"""Version-one transport for supervised spawn workers.

The protocol deliberately carries only immutable, plain-data DTOs between the
parent and child.  The parent remains responsible for artifact publication.
"""

from __future__ import annotations

import hashlib
import importlib
import math
import multiprocessing as mp
import os
import pickle
import queue
import re
import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Literal, cast

from haute._cpu_performance import configure_process_high_qos
from haute._failure_answers import FAILURE_ANSWER_PAYLOAD_KEY, worker_failure_payload
from haute._memory_errors import memory_error_in
from haute._native_memory_limit import (
    NativeMemoryLease,
    NativeMemoryLimitUnsupportedError,
    cleanup_private_cgroups_for_pid,
    memory_error_for_thread_start_failure,
    native_memory_backend_scope,
)
from haute._parent_watch import exit_with_parent
from haute._polars_environment import release_polars_spill_dir
from haute._project_context import ProjectContext, current_project, project_scope
from haute._sandbox import contained_path
from haute._worker_failures import (
    WorkerCrashedError,
    WorkerError,
    WorkerMemoryLimitUnsupportedError,
    WorkerProtocolError,
    WorkerRemoteError,
    WorkerStartError,
    WorkerStoppedError,
    WorkerTerminalReason,
    WorkerTerminationError,
    WorkerTimeoutError,
    exitcode_looks_memory_limited,
)
from haute._worker_isolation import (
    IsolatedWorkerConfig,
    _create_worker_rss_watchdog,
    _terminate_process,
    _WorkerRssWatchdog,
    await_worker_ready,
    create_worker_queue,
    note_teardown_failure,
    prepare_worker_for_job,
    process_memory_caps_supported,
    report_worker_ready,
    start_process_with_environment,
    start_worker_queue_feeder,
)
from haute.errors import PathOutsideProjectError

SCHEMA_VERSION = 1
# Curated-message routing key. A failure payload whose ``fields`` carry this
# key marks the value as the message the child produced for the user; the
# parent supervisor surfaces it verbatim as the job's terminal message instead
# of the typed wrapper text ("Isolated worker raised {type}: {message}").
# The key routes the child's wording across the boundary — the content
# expectations (name the user-model objects involved, carry a call to action,
# no secrets or raw tracebacks) are enforced by the producing components at
# their curation sites, not by this transport. The key name is reserved under
# schema version 1: the change is additive (payloads that never set it keep
# the wrapper surface), and no version-1 producer used the name before the
# reservation.
WORKER_USER_MESSAGE_FIELD = "user_message"
WORKER_EVENT_QUEUE_CAPACITY = 64
WORKER_MAX_EVENTS = 10_000
WORKER_MAX_EVENT_BYTES = 64 * 1024
WORKER_MAX_METADATA_BYTES = 4 * 1024 * 1024
WORKER_MAX_ARTIFACTS = 64
WORKER_MAX_MESSAGE_LENGTH = 512
WORKER_MAX_IDENTIFIER_LENGTH = 512
WORKER_MAX_PATH_LENGTH = 4_096
WORKER_MAX_PLAIN_DATA_DEPTH = 64
WORKER_MAX_TRACEBACK_LENGTH = 64 * 1024
_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
_LIFETIMES = frozenset(("staged", "job", "durable"))
_TERMINAL_REASONS = frozenset(
    (
        "completed",
        "superseded",
        "timed_out",
        "cancelled",
        "memory_limited",
        "contract_error",
        "error",
    )
)


class WorkerRemoteFailureError(WorkerRemoteError):
    """A validated child failure, preserving protocol terminal details."""

    def __init__(self, payload: WorkerFailurePayload) -> None:
        answer = payload.fields.get(FAILURE_ANSWER_PAYLOAD_KEY)
        super().__init__(
            remote_type=payload.error_type,
            remote_message=payload.message,
            remote_traceback=payload.traceback,
            is_memory=payload.terminal_reason == "memory_limited",
            public_payload={FAILURE_ANSWER_PAYLOAD_KEY: answer}
            if isinstance(answer, dict)
            else None,
        )
        self.terminal_reason = cast(WorkerTerminalReason, payload.terminal_reason)
        self.fields = payload.fields


@dataclass(frozen=True, slots=True, init=False)
class WorkerRequest:
    request_id: str
    kind: str
    _payload_bytes: bytes = field(repr=False)
    schema_version: int = SCHEMA_VERSION

    def __init__(
        self,
        request_id: str,
        kind: str,
        payload: Any,
        schema_version: int = SCHEMA_VERSION,
    ) -> None:
        _require_version(schema_version)
        _require_identifier(request_id, "request_id")
        _require_identifier(kind, "kind")
        _validate_plain_data(payload, "payload")
        payload_bytes = _serialize_bounded(
            payload,
            limit=WORKER_MAX_METADATA_BYTES,
            error_message="serialized request payload exceeds byte limit",
        )
        object.__setattr__(self, "request_id", request_id)
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "_payload_bytes", payload_bytes)
        object.__setattr__(self, "schema_version", schema_version)

    @property
    def payload(self) -> Any:
        """Return a fresh plain-data value decoded from the immutable transport."""
        return _decode_request_payload(self._payload_bytes)


@dataclass(frozen=True, slots=True)
class WorkerProgressEvent:
    sequence: int
    progress: float
    message: str
    kind: str
    fields: Any
    dropped_events: int = 0
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        _require_version(self.schema_version)
        if type(self.sequence) is not int or self.sequence < 0:
            raise WorkerProtocolError("sequence must be a non-negative integer")
        if (
            type(self.progress) not in (int, float)
            or not math.isfinite(self.progress)
            or not 0 <= self.progress <= 1
        ):
            raise WorkerProtocolError("progress must be finite and in [0, 1]")
        _require_message(self.message, "message")
        _require_identifier(self.kind, "kind")
        _validate_plain_data(self.fields, "fields")
        _require_nonnegative_integer(self.dropped_events, "dropped_events")


@dataclass(frozen=True, slots=True)
class WorkerProgressEnd:
    sequence: int
    dropped_events: int
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        _require_version(self.schema_version)
        _require_nonnegative_integer(self.sequence, "sequence")
        _require_nonnegative_integer(self.dropped_events, "dropped_events")


@dataclass(frozen=True, slots=True)
class WorkerArtifactManifest:
    kind: str
    relative_path: str
    size_bytes: int
    sha256: str
    lifetime: Literal["staged", "job", "durable"]
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        _require_version(self.schema_version)
        _require_identifier(self.kind, "kind")
        _validate_relative_path(self.relative_path)
        if type(self.size_bytes) is not int or self.size_bytes < 0:
            raise WorkerProtocolError("size_bytes must be a non-negative integer")
        if type(self.sha256) is not str or _SHA256_RE.fullmatch(self.sha256) is None:
            raise WorkerProtocolError("sha256 must be a lowercase SHA-256 hex digest")
        if type(self.lifetime) is not str or self.lifetime not in _LIFETIMES:
            raise WorkerProtocolError("artifact lifetime is unknown")


@dataclass(frozen=True, slots=True)
class WorkerResultManifest:
    metadata: Any
    artifacts: tuple[WorkerArtifactManifest, ...] = ()
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        _require_version(self.schema_version)
        _validate_plain_data(self.metadata, "metadata")
        if (
            len(pickle.dumps(self.metadata, protocol=pickle.HIGHEST_PROTOCOL))
            > WORKER_MAX_METADATA_BYTES
        ):
            raise WorkerProtocolError("serialized metadata exceeds byte limit")
        if not isinstance(self.artifacts, tuple) or len(self.artifacts) > WORKER_MAX_ARTIFACTS:
            raise WorkerProtocolError("artifacts must be a tuple within the artifact limit")
        if not all(isinstance(artifact, WorkerArtifactManifest) for artifact in self.artifacts):
            raise WorkerProtocolError("artifacts must contain WorkerArtifactManifest values")


@dataclass(frozen=True, slots=True)
class WorkerFailurePayload:
    terminal_reason: str
    error_type: str
    message: str
    traceback: str
    fields: Any
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        _require_version(self.schema_version)
        if type(self.terminal_reason) is not str:
            raise WorkerProtocolError("failure terminal_reason is unknown")
        if self.terminal_reason not in _TERMINAL_REASONS - {"completed"}:
            raise WorkerProtocolError("failure terminal_reason is unknown")
        _require_identifier(self.error_type, "error_type")
        _require_message(self.message, "message")
        _require_bounded_text(self.traceback, "traceback", WORKER_MAX_TRACEBACK_LENGTH)
        _validate_plain_data(self.fields, "fields")
        # A curated user-facing message is promoted to the job's terminal
        # message by the parent supervisor, so it carries the same bound as
        # the payload message itself.
        if type(self.fields) is dict and WORKER_USER_MESSAGE_FIELD in self.fields:
            _require_message(self.fields[WORKER_USER_MESSAGE_FIELD], "fields.user_message")
        if len(pickle.dumps(self, protocol=pickle.HIGHEST_PROTOCOL)) > WORKER_MAX_METADATA_BYTES:
            raise WorkerProtocolError("serialized failure payload exceeds byte limit")


class WorkerRuntime:
    """Child-only capability for emitting progress and allocating staged files."""

    def __init__(self, progress_queue: Any, artifact_root: str) -> None:
        self._progress_queue = progress_queue
        self._artifact_root = Path(artifact_root).resolve()
        self._sequence = 0
        self._dropped_events = 0
        self._closed = False
        self._lock = threading.Lock()

    def emit_progress(
        self, *, progress: float, message: str, kind: str, fields: Any = None
    ) -> bool:
        """Attempt to emit one event without allowing telemetry to stall work."""
        with self._lock:
            if self._closed:
                raise WorkerProtocolError("progress runtime is closed")
            event = WorkerProgressEvent(
                sequence=self._sequence,
                progress=progress,
                message=message,
                kind=kind,
                fields=fields,
                dropped_events=self._dropped_events,
            )
            if self._sequence >= WORKER_MAX_EVENTS:
                self._dropped_events += 1
                return False
            serialized = _serialize_progress_item(event)
            try:
                self._progress_queue.put_nowait(serialized)
            except queue.Full:
                self._dropped_events += 1
                return False
            self._sequence += 1
            self._dropped_events = 0
            return True

    def close(self) -> None:
        """Close the progress stream exactly once after all worker callbacks return."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            end = WorkerProgressEnd(
                sequence=self._sequence,
                dropped_events=self._dropped_events,
            )
            self._progress_queue.put(_serialize_progress_item(end))

    def staged_path(self, relative_path: str) -> Path:
        _validate_relative_path(relative_path)
        try:
            path = contained_path(self._artifact_root, relative_path)
        except PathOutsideProjectError:
            raise WorkerProtocolError("staged path escapes artifact root") from None
        path.parent.mkdir(parents=True, exist_ok=True)
        return path


WorkerFunction = Callable[
    [WorkerRuntime, WorkerRequest], WorkerResultManifest | WorkerFailurePayload
]


def run_worker_protocol(
    function: WorkerFunction,
    request: WorkerRequest,
    *,
    artifact_root: Path,
    artifact_kinds: frozenset[str],
    max_artifact_size_bytes: int,
    on_progress: Callable[[WorkerProgressEvent], None] | None = None,
    config: IsolatedWorkerConfig | None = None,
) -> WorkerResultManifest:
    """Run a protocol worker, forwarding validated progress and validated result."""
    _validate_worker_request(request)
    if type(max_artifact_size_bytes) is not int or max_artifact_size_bytes < 0:
        raise ValueError("max_artifact_size_bytes must be non-negative")
    if any(type(kind) is not str or not kind for kind in artifact_kinds):
        raise ValueError("artifact_kinds must contain only non-empty names")
    worker_config = config or IsolatedWorkerConfig()
    if (
        worker_config.require_memory_limit
        and worker_config.memory_limit_bytes is not None
        and not process_memory_caps_supported()
    ):
        raise WorkerMemoryLimitUnsupportedError(memory_limit_bytes=worker_config.memory_limit_bytes)
    root = artifact_root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    ctx = mp.get_context("spawn")
    result_queue: Any = create_worker_queue(ctx, 1)
    progress_queue: Any = create_worker_queue(ctx, WORKER_EVENT_QUEUE_CAPACITY)
    go = ctx.Event()
    process = ctx.Process(
        target=_protocol_entrypoint,
        name=worker_config.process_name,
        args=(
            result_queue,
            progress_queue,
            go,
            function,
            request,
            str(root),
            worker_config.memory_limit_bytes,
            worker_config.require_memory_limit,
            worker_config.address_space_allowance_bytes,
            worker_config.preload_modules,
            # The caller's project, which the child installs for the job.
            current_project(),
        ),
    )
    primary_error: BaseException | None = None
    result: WorkerResultManifest | None = None
    queued_result: tuple[Any, Any] | None = None
    expected_sequence = 0
    progress_ended = False
    deadline = (
        None
        if worker_config.timeout_seconds is None
        else time.monotonic() + worker_config.timeout_seconds
    )
    try:
        try:
            start_process_with_environment(process, worker_config.environment)
        except Exception as exc:  # pragma: no cover - multiprocessing dependent
            raise WorkerStartError(f"Failed to start isolated worker: {exc}") from exc
        startup, early = await_worker_ready(
            process,
            result_queue,
            is_ready=lambda message: message == ("ready", process.pid),
            config=worker_config,
            deadline=deadline,
        )
        rss_watchdog = _WorkerRssWatchdog(None, None, worker_config.require_memory_limit, False)
        if startup == "ready":
            rss_watchdog = _create_worker_rss_watchdog(
                process,
                memory_limit_bytes=worker_config.memory_limit_bytes,
                require_memory_limit=worker_config.require_memory_limit,
            )
            go.set()
        elif early is not None:
            queued_result = _validate_result_envelope(early)
        while process.is_alive():
            rss_watchdog.checkpoint()
            if not progress_ended:
                expected_sequence, progress_ended = _drain_progress(
                    progress_queue,
                    expected_sequence,
                    on_progress,
                )
            if queued_result is None:
                try:
                    queued_result = _validate_result_envelope(result_queue.get_nowait())
                except queue.Empty:
                    pass
            if (
                worker_config.stop_reason is not None
                and (reason := worker_config.stop_reason()) is not None
            ):
                _terminate_and_confirm(process)
                raise WorkerStoppedError(terminal_reason=reason)
            if deadline is not None and time.monotonic() >= deadline:
                _terminate_and_confirm(process)
                raise WorkerTimeoutError(timeout_seconds=cast(float, worker_config.timeout_seconds))
            process.join(timeout=worker_config.stop_poll_interval_seconds)
        if process.exitcode not in (0, None):
            raise WorkerCrashedError(
                process.exitcode,
                memory_limited=exitcode_looks_memory_limited(
                    process.exitcode, worker_config.memory_limit_bytes
                ),
            )
        if not progress_ended:
            _drain_progress_until_end(progress_queue, expected_sequence, on_progress)
        if queued_result is None:
            try:
                queued_result = _validate_result_envelope(result_queue.get(timeout=1.0))
            except queue.Empty as exc:
                raise WorkerCrashedError(
                    process.exitcode,
                    memory_limited=exitcode_looks_memory_limited(
                        process.exitcode, worker_config.memory_limit_bytes
                    ),
                ) from exc
        status, payload = queued_result
        if status == "ok":
            if not isinstance(payload, WorkerResultManifest):
                raise WorkerProtocolError("worker returned a non-manifest result")
            validate_result_manifest(
                payload,
                artifact_root=root,
                artifact_kinds=artifact_kinds,
                max_artifact_size_bytes=max_artifact_size_bytes,
            )
            result = payload
        elif status == "error":
            if not isinstance(payload, WorkerFailurePayload):
                raise WorkerProtocolError("worker returned a non-failure error payload")
            failure = WorkerFailurePayload(
                payload.terminal_reason,
                payload.error_type,
                payload.message,
                payload.traceback,
                payload.fields,
                payload.schema_version,
            )
            raise WorkerRemoteFailureError(failure)
        else:
            raise WorkerProtocolError(f"worker returned unknown result status {status!r}")
    except BaseException as exc:
        primary_error = exc
    finally:
        if process.is_alive():
            try:
                _terminate_and_confirm(process)
            except BaseException as exc:
                primary_error = note_teardown_failure(primary_error, exc, step="process cleanup")
        teardown: tuple[tuple[str, Callable[[], object]], ...] = (
            ("process join", lambda: process.join(timeout=2.0)),
            ("progress queue close", progress_queue.close),
            ("progress queue feeder join", progress_queue.join_thread),
            ("result queue close", result_queue.close),
            ("result queue feeder join", result_queue.join_thread),
        )
        for step, action in teardown:
            try:
                action()
            except BaseException as exc:
                primary_error = note_teardown_failure(primary_error, exc, step=step)
        try:
            pid = getattr(process, "pid", None)
            if pid is not None and not process.is_alive():
                cleanup_private_cgroups_for_pid(pid)
                release_polars_spill_dir(pid)
        except BaseException as exc:
            primary_error = note_teardown_failure(
                primary_error, exc, step="native memory resource cleanup"
            )
    if primary_error is not None:
        raise primary_error
    if result is None:
        raise WorkerCrashedError(
            process.exitcode,
            memory_limited=exitcode_looks_memory_limited(
                process.exitcode, worker_config.memory_limit_bytes
            ),
        )
    return result


def validate_result_manifest(
    manifest: WorkerResultManifest,
    *,
    artifact_root: Path,
    artifact_kinds: frozenset[str],
    max_artifact_size_bytes: int,
) -> None:
    """Validate artifact containment and integrity before parent publication."""
    # Reconstructing validates fields even if a hostile child bypassed __post_init__.
    WorkerResultManifest(manifest.metadata, manifest.artifacts, manifest.schema_version)
    root = artifact_root.resolve()
    for artifact in manifest.artifacts:
        WorkerArtifactManifest(
            artifact.kind,
            artifact.relative_path,
            artifact.size_bytes,
            artifact.sha256,
            artifact.lifetime,
            artifact.schema_version,
        )
        if artifact.kind not in artifact_kinds:
            raise WorkerProtocolError(f"unknown artifact kind: {artifact.kind}")
        if artifact.size_bytes > max_artifact_size_bytes:
            raise WorkerProtocolError("artifact exceeds declared maximum size")
        path = root / artifact.relative_path
        try:
            resolved = contained_path(root, artifact.relative_path)
        except PathOutsideProjectError:
            raise WorkerProtocolError("artifact is not a contained regular file") from None
        if path.is_symlink() or not resolved.is_file():
            raise WorkerProtocolError("artifact is not a contained regular file")
        if resolved.stat().st_size != artifact.size_bytes:
            raise WorkerProtocolError("artifact size does not match manifest")
        if _sha256_file(resolved) != artifact.sha256:
            raise WorkerProtocolError("artifact digest does not match manifest")


def build_artifact_manifest(
    *,
    artifact_root: Path,
    path: Path,
    kind: str,
    lifetime: Literal["staged", "job", "durable"],
) -> WorkerArtifactManifest:
    """Build an integrity manifest for a contained, regular staged artifact."""
    root = artifact_root.resolve()
    try:
        resolved = contained_path(root, path.resolve())
    except PathOutsideProjectError:
        raise WorkerProtocolError("artifact is not a contained regular file") from None
    if path.is_symlink() or not resolved.is_file():
        raise WorkerProtocolError("artifact is not a contained regular file")
    relative_path = resolved.relative_to(root).as_posix()
    return WorkerArtifactManifest(
        kind=kind,
        relative_path=relative_path,
        size_bytes=resolved.stat().st_size,
        sha256=_sha256_file(resolved),
        lifetime=lifetime,
    )


def _protocol_entrypoint(
    result_queue: Any,
    progress_queue: Any,
    go: Any,
    function: WorkerFunction,
    request: WorkerRequest,
    artifact_root: str,
    memory_limit_bytes: int | None,
    require_memory_limit: bool,
    address_space_allowance_bytes: int,
    preload_modules: tuple[str, ...],
    project: ProjectContext,
) -> None:
    from haute._polars_utils import apply_spawned_streaming_chunk_size

    exit_with_parent()
    apply_spawned_streaming_chunk_size()
    runtime = WorkerRuntime(progress_queue, artifact_root)
    lease = NativeMemoryLease()
    applied = False
    try:
        configure_process_high_qos()
        start_worker_queue_feeder(result_queue)
        start_worker_queue_feeder(progress_queue)
        # Imported under an RLIMIT_AS cap, a model library's code and data would
        # spend the job's budget, and a short one fails the import itself.
        for module in preload_modules:
            try:
                importlib.import_module(module)
            except Exception as preload_error:
                result_queue.put(("error", _preload_failure_payload(module, preload_error)))
                return
        prepare_worker_for_job(memory_limit_bytes)
        if memory_limit_bytes is not None:
            applied = lease.apply(
                memory_limit_bytes,
                required=require_memory_limit,
                address_space_allowance_bytes=address_space_allowance_bytes,
            )
        report_worker_ready(result_queue, ("ready", os.getpid()), go)
        with (
            native_memory_backend_scope(lease.backend if applied else None, lease),
            project_scope(project),
        ):
            result = function(runtime, request)
        if isinstance(result, WorkerFailurePayload):
            result_queue.put(("error", result))
            return
        if not isinstance(result, WorkerResultManifest):
            raise WorkerProtocolError("worker function must return WorkerResultManifest")
        result_queue.put(("ok", result))
    except BaseException as raised:
        exc = memory_error_for_thread_start_failure(raised) if applied else raised
        # Classified in the job's project, so a file in it is named as the parent names it.
        with project_scope(project):
            failed = _failure_payload_for(exc)
        result_queue.put(("error", failed))
    finally:
        runtime.close()


def _failure_payload_for(exc: BaseException) -> WorkerFailurePayload:
    """A job function's own failure as the child sends it. A failure Haute names here,
    where it was raised, carries its words as the job's message and its answer for the
    parent (``haute._failure_answers.failure_payload``); any other its type, message and
    traceback, which the parent answers with an incident."""
    sent = worker_failure_payload(exc)
    answer = None if sent is None else sent.get(FAILURE_ANSWER_PAYLOAD_KEY)
    worded: dict[str, Any] = {}
    if isinstance(answer, dict):
        worded = {
            FAILURE_ANSWER_PAYLOAD_KEY: answer,
            WORKER_USER_MESSAGE_FIELD: str(answer["message"])[:WORKER_MAX_MESSAGE_LENGTH],
        }
    terminal = answer.get("terminal_reason") if isinstance(answer, dict) else None
    payload = partial(
        WorkerFailurePayload,
        # The end state the answer gives it, as the parent's answer will.
        terminal_reason=terminal
        if isinstance(terminal, str) and terminal
        else _terminal_reason_for_exception(exc),
        error_type=type(exc).__name__,
        message=str(exc)[:WORKER_MAX_MESSAGE_LENGTH] or type(exc).__name__,
        traceback="".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[
            :WORKER_MAX_TRACEBACK_LENGTH
        ],
    )
    try:
        return payload(fields=worded)
    except WorkerProtocolError:
        # An answer the transport cannot carry: the failure still crosses, unworded.
        return payload(fields={})


def _preload_failure_payload(module: str, exc: Exception) -> WorkerFailurePayload:
    """A preload that failed, in curated wording the job can show as its message.

    The module name is Haute's own; the library's message, which can carry internal
    paths, stays in the diagnostic ``error`` field and the traceback.
    """
    message = (
        f"Haute could not load {module} ({type(exc).__name__}). "
        "The full error is recorded in the job's error details."
    )
    return WorkerFailurePayload(
        terminal_reason="error",
        error_type=type(exc).__name__,
        message=message,
        traceback="".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[
            :WORKER_MAX_TRACEBACK_LENGTH
        ],
        fields={
            "error": str(exc)[:WORKER_MAX_MESSAGE_LENGTH] or type(exc).__name__,
            WORKER_USER_MESSAGE_FIELD: message,
        },
    )


def _drain_progress(
    progress_queue: Any, expected: int, callback: Callable[[WorkerProgressEvent], None] | None
) -> tuple[int, bool]:
    for _ in range(WORKER_EVENT_QUEUE_CAPACITY):
        try:
            item = _decode_progress_item(progress_queue.get_nowait())
        except queue.Empty:
            return expected, False
        expected, ended = _consume_progress_item(item, expected, callback)
        if ended:
            return expected, True
    return expected, False


def _drain_progress_until_end(
    progress_queue: Any,
    expected: int,
    callback: Callable[[WorkerProgressEvent], None] | None,
) -> None:
    """Consume the child end marker, including feeder-thread-delayed events."""
    while True:
        expected, ended = _drain_progress(progress_queue, expected, callback)
        if ended:
            return
        try:
            item = _decode_progress_item(progress_queue.get(timeout=1.0))
        except queue.Empty as exc:
            raise WorkerProtocolError("worker progress stream ended without an end marker") from exc
        expected, ended = _consume_progress_item(item, expected, callback)
        if ended:
            return


def _consume_progress_item(
    item: WorkerProgressEvent | WorkerProgressEnd,
    expected: int,
    callback: Callable[[WorkerProgressEvent], None] | None,
) -> tuple[int, bool]:
    if item.sequence != expected:
        raise WorkerProtocolError(
            f"progress sequence {item.sequence} does not match expected {expected}"
        )
    if isinstance(item, WorkerProgressEnd):
        return expected, True
    if expected >= WORKER_MAX_EVENTS:
        raise WorkerProtocolError("progress event limit exceeded")
    if callback is not None:
        callback(item)
    return expected + 1, False


def _serialize_progress_item(item: WorkerProgressEvent | WorkerProgressEnd) -> bytes:
    return _serialize_bounded(
        item,
        limit=WORKER_MAX_EVENT_BYTES,
        error_message="serialized progress event exceeds byte limit",
    )


def _decode_progress_item(value: Any) -> WorkerProgressEvent | WorkerProgressEnd:
    if type(value) is not bytes:
        raise WorkerProtocolError("progress queue contains a non-event payload")
    if len(value) > WORKER_MAX_EVENT_BYTES:
        raise WorkerProtocolError("serialized progress event exceeds byte limit")
    try:
        item = pickle.loads(value)
    except Exception as exc:
        raise WorkerProtocolError("progress queue contains an undecodable payload") from exc
    if isinstance(item, WorkerProgressEvent):
        return WorkerProgressEvent(
            sequence=item.sequence,
            progress=item.progress,
            message=item.message,
            kind=item.kind,
            fields=item.fields,
            dropped_events=item.dropped_events,
            schema_version=item.schema_version,
        )
    if isinstance(item, WorkerProgressEnd):
        return WorkerProgressEnd(
            sequence=item.sequence,
            dropped_events=item.dropped_events,
            schema_version=item.schema_version,
        )
    raise WorkerProtocolError("progress queue contains a non-event payload")


def _validate_worker_request(request: WorkerRequest) -> None:
    if not isinstance(request, WorkerRequest):
        raise WorkerProtocolError("worker request has an invalid type")
    _require_version(cast(int, getattr(request, "schema_version", None)))
    _require_identifier(cast(str, getattr(request, "request_id", None)), "request_id")
    _require_identifier(cast(str, getattr(request, "kind", None)), "kind")
    _decode_request_payload(getattr(request, "_payload_bytes", None))


def _decode_request_payload(value: Any) -> Any:
    if type(value) is not bytes:
        raise WorkerProtocolError("serialized request payload is invalid")
    if len(value) > WORKER_MAX_METADATA_BYTES:
        raise WorkerProtocolError("serialized request payload exceeds byte limit")
    try:
        payload = pickle.loads(value)
    except Exception as exc:
        raise WorkerProtocolError("serialized request payload is invalid") from exc
    _validate_plain_data(payload, "payload")
    return payload


def _serialize_bounded(value: Any, *, limit: int, error_message: str) -> bytes:
    try:
        serialized = pickle.dumps(value, protocol=pickle.HIGHEST_PROTOCOL)
    except Exception as exc:
        raise WorkerProtocolError("protocol payload could not be serialized") from exc
    if len(serialized) > limit:
        raise WorkerProtocolError(error_message)
    return serialized


def _validate_plain_data(value: Any, name: str, *, depth: int = 0) -> None:
    if depth > WORKER_MAX_PLAIN_DATA_DEPTH:
        raise WorkerProtocolError(f"{name} exceeds plain-data nesting depth")
    if value is None or type(value) in (str, bool):
        return
    if type(value) in (int, float):
        if type(value) is float and not math.isfinite(value):
            raise WorkerProtocolError(f"{name} contains a non-finite number")
        return
    if type(value) in (list, tuple):
        for item in value:
            _validate_plain_data(item, name, depth=depth + 1)
        return
    if type(value) is dict:
        for key, item in value.items():
            if type(key) is not str:
                raise WorkerProtocolError(f"{name} mapping keys must be strings")
            _validate_plain_data(item, name, depth=depth + 1)
        return
    raise WorkerProtocolError(f"{name} is not plain data")


def _require_version(version: int) -> None:
    if type(version) is not int or version != SCHEMA_VERSION:
        raise WorkerProtocolError("unsupported schema version")


def _require_nonnegative_integer(value: Any, name: str) -> None:
    if type(value) is not int or value < 0:
        raise WorkerProtocolError(f"{name} must be a non-negative integer")


def _require_nonempty(value: str, name: str) -> None:
    if type(value) is not str or not value:
        raise WorkerProtocolError(f"{name} must be a non-empty string")


def _require_message(value: str, name: str) -> None:
    _require_bounded_text(value, name, WORKER_MAX_MESSAGE_LENGTH)


def _require_identifier(value: str, name: str) -> None:
    _require_bounded_text(value, name, WORKER_MAX_IDENTIFIER_LENGTH)


def _require_bounded_text(value: str, name: str, limit: int) -> None:
    _require_nonempty(value, name)
    if len(value) > limit:
        raise WorkerProtocolError(f"{name} exceeds length limit")


def _validate_relative_path(value: str) -> None:
    _require_bounded_text(value, "relative_path", WORKER_MAX_PATH_LENGTH)
    path = PurePosixPath(value)
    windows_path = PureWindowsPath(value)
    if (
        path.is_absolute()
        or windows_path.is_absolute()
        or bool(windows_path.drive)
        or "\\" in value
        or "\0" in value
        or any(part in (".", "..") for part in path.parts)
        or str(path) != value
    ):
        raise WorkerProtocolError("relative_path must be normalized and relative")


def _validate_result_envelope(value: Any) -> tuple[Any, Any]:
    if type(value) is not tuple or len(value) != 2:
        raise WorkerProtocolError("worker result queue contains a malformed envelope")
    return value


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _terminal_reason_for_exception(exc: BaseException) -> str:
    if isinstance(exc, WorkerError):
        return exc.terminal_reason
    if isinstance(exc, NativeMemoryLimitUnsupportedError):
        # The same outcome as a parent-side WorkerMemoryLimitUnsupportedError.
        return "contract_error"
    return "error" if memory_error_in(exc) is None else "memory_limited"


def _terminate_and_confirm(process: Any) -> None:
    _terminate_process(process)
    if process.is_alive():
        raise WorkerTerminationError()
