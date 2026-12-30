"""Automatic snapshot preparation planned before an execution runs.

Acquisition stays a distinct, contained operation: this module never invents a
new read path. It checks the store's freshness, decides whether the same
explicit build (:func:`haute._input_providers.build_input_snapshot` for a Data
Input, :func:`haute._json_shred._snapshots.build_api_input_tables` for a
structured API Input's tables) has to run, and then runs it under a hard memory
cap — in the current process when that process already runs inside an isolated
worker, otherwise in a spawned hard-capped worker admitted from the execution's
own budget.
"""

from __future__ import annotations

import contextlib
import dataclasses
import multiprocessing
import threading
import time
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from haute._execution_admission import (
    IsolatedExecutionBudget,
    create_admitted_execution_context,
    create_isolated_execution_context,
    isolated_execution_budget,
)
from haute._execution_context import (
    ExecutionCancellationToken,
    ExecutionCancelledError,
    ExecutionContext,
    ExecutionProfile,
)
from haute._failure_answers import display_file
from haute._file_ops import PATH_TOO_LONG_REMEDIATION, path_too_long_error
from haute._logging import get_logger
from haute._memory_errors import memory_error_in
from haute._native_memory_limit import current_native_memory_backend
from haute._node_specs import node_type_table
from haute._node_type import NodeType
from haute._pipeline_settings import project_pipeline_settings
from haute._polars_io_registry import data_input_is_direct
from haute._source_cache import (
    SourceCacheBuildError,
    SourceCacheCorruptError,
    SourceCacheGeneration,
    SourceCacheIdentity,
    SourceCacheStatus,
    SourceCacheStore,
    new_staging_token,
)
from haute._worker_failures import (
    WorkerTerminalReason,
    worker_failure_is_cap_unavailable,
    worker_failure_is_memory,
    worker_failure_is_path_too_long,
)
from haute._worker_isolation import (
    IsolatedWorkerConfig,
    process_memory_caps_supported,
    resolve_worker_memory_enforcement,
    run_isolated_worker,
    worker_config_for_memory_policy,
)
from haute.errors import InputPreparationError

logger = get_logger(component="input_preparation")

PreparationAction = Literal["reused", "built", "refreshed"]
PreparationExecution = Literal["in_process", "worker"]

_REMEDIATION = (
    "Build this Data Input's snapshot from the Data Input panel, or give the "
    "execution more memory headroom, and try again."
)
# A host without a native memory cap and a cancelled build need different
# actions from the operator.
_REMEDIATION_BY_REASON: Mapping[str, str] = {
    "cap_unavailable": (
        "HAUTE_WORKER_MEMORY_ENFORCEMENT=required asks for a native memory cap "
        "this host cannot install. Set it to best_effort, or unset it, to build "
        "this Data Input's snapshot under memory supervision instead."
    ),
    "memory_limited": (
        "Preparing this Data Input's snapshot ran out of memory. Give the "
        "execution more memory headroom, or build the snapshot explicitly from "
        "the Data Input panel, and try again."
    ),
    "cancelled": "Preparing this Data Input's snapshot was cancelled. Try again.",
    "timed_out": (
        "Preparing this Data Input's snapshot exceeded its time budget. Build it "
        "from the Data Input panel, or raise the preparation timeout, and try again."
    ),
    "path_too_long": PATH_TOO_LONG_REMEDIATION,
    "source_invalid": (
        "Correct what the message names in this Data Input's file or settings, then try again."
    ),
}
_API_INPUT_REMEDIATION = (
    "Build this input's tables from its panel, or give the "
    "execution more memory headroom, and try again."
)
_API_INPUT_REMEDIATION_BY_REASON: Mapping[str, str] = {
    "cap_unavailable": (
        "HAUTE_WORKER_MEMORY_ENFORCEMENT=required asks for a native memory cap "
        "this host cannot install. Set it to best_effort, or unset it, to build "
        "this input's tables under memory supervision instead."
    ),
    "memory_limited": (
        "Preparing this input's tables ran out of memory. Give the execution "
        "more memory headroom, or build them explicitly from its "
        "panel, and try again."
    ),
    "cancelled": "Preparing this input's tables was cancelled. Try again.",
    "timed_out": (
        "Preparing this input's tables exceeded its time budget. Build them "
        "from its panel, or raise the preparation timeout, and try again."
    ),
    "path_too_long": PATH_TOO_LONG_REMEDIATION,
    "source_invalid": (
        "Correct what the message names in this input's file or tables, then try again."
    ),
}


@dataclass(slots=True)
class _SingleFlightEntry:
    """The in-flight slot for one identity, carrying the owner's outcome."""

    event: threading.Event = dataclasses.field(default_factory=threading.Event)
    error: BaseException | None = None


_SINGLE_FLIGHT_LOCK = threading.Lock()
_SINGLE_FLIGHT: dict[str, _SingleFlightEntry] = {}


def _build_timeout_seconds() -> float:
    """Wall-clock budget for one automatic snapshot build: the pipeline time limit."""
    return project_pipeline_settings().pipeline_time_limit_seconds


def _build_deadline() -> float:
    """Monotonic deadline for one automatic snapshot build."""
    return time.monotonic() + _build_timeout_seconds()


def preparation_base_dir(graph: Any) -> Path | None:
    """Anchor directory used by preparation, matching ``resolve_data_input``."""
    from haute._project_context import current_project, graph_pipeline_dir

    return graph_pipeline_dir(graph) or current_project().pipeline_dir


def _cache_root() -> Path:
    from haute._project_context import current_project

    return current_project().root


@dataclass(frozen=True, slots=True)
class InputPreparationRecord:
    """Per-input diagnostic record of one execution's automatic preparation."""

    node_id: str
    identity_digest: str
    action: PreparationAction
    build_class: str
    execution: PreparationExecution
    memory_limit_bytes: int | None
    elapsed_seconds: float
    row_count: int | None
    size_bytes: int | None
    generation_id: str | None
    warning_code: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "identity_digest": self.identity_digest,
            "action": self.action,
            "build_class": self.build_class,
            "execution": self.execution,
            "memory_limit_bytes": self.memory_limit_bytes,
            "elapsed_seconds": self.elapsed_seconds,
            "row_count": self.row_count,
            "size_bytes": self.size_bytes,
            "generation_id": self.generation_id,
            "warning_code": self.warning_code,
        }


class BuildProgressCounter:
    """The rows and batches a spawned build has written, in memory its parent reads.

    Two signed 64-bit slots shared with the child when it is spawned. They have
    no lock: the child is the only writer, and a lock that a capped child was
    killed holding would block its parent for good. The parent reads each slot
    on its own; a read between the child's two writes is off by one batch until
    the next read.
    """

    def __init__(self) -> None:
        self._slots = multiprocessing.get_context("spawn").RawArray("q", 2)

    def advance(self, rows: int) -> None:
        """Count one written batch of *rows* (the child's build progress callback)."""
        self._slots[0] += rows
        self._slots[1] += 1

    def read(self) -> tuple[int, int]:
        """The rows and batches counted so far."""
        return self._slots[0], self._slots[1]


@contextlib.contextmanager
def _relayed_progress(
    counter: BuildProgressCounter,
    progress: Callable[[int, int], None],
    *,
    interval_seconds: float = 0.25,
) -> Iterator[None]:
    """Pass the counter's increase to *progress* while the build runs, and once after."""
    stopped = threading.Event()
    reported = (0, 0)

    def relay() -> None:
        nonlocal reported
        current = counter.read()
        if current != reported:
            progress(current[0] - reported[0], current[1] - reported[1])
            reported = current

    def poll() -> None:
        while not stopped.wait(interval_seconds):
            relay()

    from haute._project_context import context_thread

    # The caller's callback runs on this thread, in the caller's project.
    poller = context_thread(poll, daemon=True, name="haute-input-build-progress")
    poller.start()
    try:
        yield
    finally:
        stopped.set()
        poller.join()
        relay()


@dataclass(frozen=True, slots=True)
class InputPreparationRequest:
    """Picklable request handed to the spawned build worker.

    *progress*, when present, is shared with the child as it is spawned, so the
    request is only ever pickled by the spawn itself.
    """

    config: dict[str, Any]
    base_dir: str
    cache_root: str
    profile: ExecutionProfile
    refresh: bool
    generation_id: str
    staging_token: str
    progress: BuildProgressCounter | None = None


@dataclass(frozen=True, slots=True)
class InputPreparationOutcome:
    """Picklable outcome of one spawned build."""

    generation_id: str
    row_count: int
    size_bytes: int

    @classmethod
    def of(cls, generation: SourceCacheGeneration) -> InputPreparationOutcome:
        """What a build that published *generation* reports."""
        return cls(
            generation_id=generation.generation_id,
            row_count=generation.metadata.row_count,
            size_bytes=generation.metadata.size_bytes,
        )


def build_input_snapshot_worker(
    request: InputPreparationRequest,
    budget: IsolatedExecutionBudget,
) -> InputPreparationOutcome:
    """Spawn entrypoint: run the explicit build under the child's own hard cap."""
    from haute._input_providers import build_input_snapshot

    context: ExecutionContext | None = None
    try:
        context = create_isolated_execution_context(budget)
        context.checkpoint(label="input_snapshot_preparation")
        generation = build_input_snapshot(
            request.config,
            store=SourceCacheStore(request.cache_root),
            base_dir=request.base_dir,
            profile=request.profile,
            refresh=request.refresh,
            execution_context=context,
            generation_id=request.generation_id,
            staging_token=request.staging_token,
            progress=None if request.progress is None else request.progress.advance,
            allow_admitted_eager=True,
            defer_retirement=True,
        )
        return InputPreparationOutcome(
            generation_id=generation.generation_id,
            row_count=generation.metadata.row_count,
            size_bytes=generation.metadata.size_bytes,
        )
    finally:
        if context is not None:
            context.release_admission(preserve_primary_error=True)


InputKind = Literal["data_input", "api_input"]

#: The kind of input snapshot a node type executes from, when it can: a request
#: input's tables (a structured one's) or a Data Input's source (a snapshot-backed
#: one's); ``None`` for every other type.
_SNAPSHOT_INPUT_KIND: Mapping[NodeType, InputKind | None] = node_type_table(
    "input snapshot kind",
    {
        NodeType.API_INPUT: "api_input",
        NodeType.WORKBENCH_INPUT: "api_input",
        NodeType.WORKBENCH_OUTPUT: None,
        NodeType.DATA_INPUT: "data_input",
        NodeType.DATA_OUTPUT: None,
        NodeType.POLARS: None,
        NodeType.EDGE_JOIN: None,
        NodeType.MODEL_SCORE: None,
        NodeType.BANDING: None,
        NodeType.RATING_STEP: None,
        NodeType.OUTPUT: None,
        NodeType.EXPLORE: None,
        NodeType.EXTERNAL_FILE: None,
        NodeType.LIVE_SWITCH: None,
        NodeType.MODELLING: None,
        NodeType.OPTIMISER: None,
        NodeType.SCENARIO_EXPANDER: None,
        NodeType.OPTIMISER_APPLY: None,
        NodeType.CONSTANT: None,
        NodeType.SUBMODEL: None,
        NodeType.SUBMODEL_PORT: None,
    },
)


def _is_structured_api_input(config: Mapping[str, Any]) -> bool:
    """A JSON, JSONL, NDJSON, or XML API Input with a v2 table schema."""
    from haute._api_input_schema import is_json_api_input_path

    path = config.get("path")
    return (
        isinstance(path, str)
        and bool(path)
        and is_json_api_input_path(path)
        and isinstance(config.get("tables"), list)
    )


def snapshot_backed_inputs(
    order: Iterable[str],
    node_map: Mapping[str, Any],
) -> list[tuple[str, InputKind, Mapping[str, Any]]]:
    """The inputs in *order* that execute from input snapshots, in execution order.

    Snapshot-backed Data Inputs and structured API Inputs, each with its
    runtime path resolved through the node builder's project-root guard.
    """
    from haute._builders import _config_with_resolved_data_path

    found: list[tuple[str, InputKind, Mapping[str, Any]]] = []
    for node_id in order:
        node = node_map.get(node_id)
        if node is None:
            continue
        kind = _SNAPSHOT_INPUT_KIND[node.data.nodeType]
        if kind == "api_input":
            if _is_structured_api_input(node.data.config):
                found.append(
                    (node_id, "api_input", _config_with_resolved_data_path(node.data.config))
                )
            continue
        if kind != "data_input":
            continue
        config = node.data.config
        if not config.get("input_type"):
            # A config that names no provider is not a resolvable Data Input;
            # the node builder owns that rejection, not preparation.
            continue
        if data_input_is_direct(config):
            continue
        # Resolve the runtime path through the same project-root guard the node
        # builder uses, so a path escape is refused here — with its own error —
        # rather than inside a build the guard never saw.
        found.append((node_id, "data_input", _config_with_resolved_data_path(config)))
    return found


def _acquire_single_flight(digest: str) -> _SingleFlightEntry | None:
    """Own the in-flight slot for *digest*, or return the entry to wait on."""
    with _SINGLE_FLIGHT_LOCK:
        waiting = _SINGLE_FLIGHT.get(digest)
        if waiting is not None:
            return waiting
        _SINGLE_FLIGHT[digest] = _SingleFlightEntry()
        return None


def input_preparation_running(digest: str) -> bool:
    """Whether this process is preparing the snapshot keyed by *digest* right now.

    A read-only probe of the preparation single-flight (an input's identity
    digest, or a structured API Input's group digest); it never waits.
    """
    with _SINGLE_FLIGHT_LOCK:
        return digest in _SINGLE_FLIGHT


def _release_single_flight(digest: str, error: BaseException | None = None) -> None:
    with _SINGLE_FLIGHT_LOCK:
        entry = _SINGLE_FLIGHT.pop(digest, None)
    if entry is not None:
        # Record before waking: a waiter reads the owner's failure rather than
        # repeating a build that has already been refused.
        entry.error = error
        entry.event.set()


def _reused_record(
    *,
    node_id: str,
    digest: str,
    build_class: str,
    generation: SourceCacheGeneration,
    elapsed_seconds: float,
    warning_code: str | None,
) -> InputPreparationRecord:
    return InputPreparationRecord(
        node_id=node_id,
        identity_digest=digest,
        action="reused",
        build_class=build_class,
        execution="in_process",
        memory_limit_bytes=None,
        elapsed_seconds=elapsed_seconds,
        row_count=generation.metadata.row_count,
        size_bytes=generation.metadata.size_bytes,
        generation_id=generation.generation_id,
        warning_code=warning_code,
    )


def _built_record(
    *,
    node_id: str,
    digest: str,
    action: PreparationAction,
    build_class: str,
    execution: PreparationExecution,
    memory_limit_bytes: int | None,
    built: InputPreparationOutcome,
    elapsed_seconds: float,
    warning_code: str | None,
) -> InputPreparationRecord:
    return InputPreparationRecord(
        node_id=node_id,
        identity_digest=digest,
        action=action,
        build_class=build_class,
        execution=execution,
        memory_limit_bytes=memory_limit_bytes,
        elapsed_seconds=elapsed_seconds,
        row_count=built.row_count,
        size_bytes=built.size_bytes,
        generation_id=built.generation_id,
        warning_code=warning_code,
    )


def _cap_required_but_unavailable() -> bool:
    """Whether the worker policy requires a native cap this host cannot install.

    Only an explicit ``required`` on such a host (macOS) refuses a spawned build;
    its unset default there supervises the worker instead.
    """
    return resolve_worker_memory_enforcement() == "required" and not (
        process_memory_caps_supported()
    )


def capped_worker_config(
    budget: IsolatedExecutionBudget,
    *,
    timeout_seconds: float,
    stop_reason: Callable[[], WorkerTerminalReason | None],
    process_name: str,
) -> IsolatedWorkerConfig:
    """A spawned snapshot build's worker config: the budget's memory limit.

    It is enforced as the worker memory policy says: a native cap the host must
    install under ``required``, the parent's RSS watchdog (and any cap the host
    can install) under ``best_effort``, the default of a host without a cap.
    """
    return worker_config_for_memory_policy(
        memory_limit_bytes=budget.memory_limit_bytes,
        timeout_seconds=timeout_seconds,
        stop_reason=stop_reason,
        process_name=process_name,
    )


@dataclass(frozen=True, slots=True)
class SupervisedBuild:
    """What a supervised build came to, once any reconciliation has run.

    ``failure`` is the worker's own failure when the build published nothing.
    Otherwise the build published, and ``outcome`` is what the worker returned,
    or ``None`` when it died after publishing.
    """

    outcome: object | None = None
    failure: Exception | None = None


def supervise_build(
    spawn: Callable[..., Any],
    worker: Callable[..., Any],
    request: Any,
    budget: IsolatedExecutionBudget,
    *,
    config: IsolatedWorkerConfig,
    reconcile: Callable[[], bool],
) -> SupervisedBuild:
    """Run one snapshot build in a spawned hard-capped worker and settle exactly that build.

    The parent chose every generation id and staging token *request* carries, so
    after the worker fails or dies *reconcile* settles exactly those and reports
    whether the build had published everything: a generation the child already
    published stays current, and anything unpublished is removed without touching
    a previous current generation.

    The worker's failure is returned, never raised, so whatever does raise here
    (the reconciliation's own failure) is this process's and is never taken for
    the worker's. A base exception (an interrupt, a system exit) is re-raised after
    the reconciliation, never turned into this build's success. The child deferred
    retirement, because only this process knows which generations its own
    executions still lease: the caller retires a build that published.
    """
    try:
        return SupervisedBuild(outcome=spawn(worker, request, budget, config=config))
    except BaseException as exc:
        published = reconcile()
        if not isinstance(exc, Exception):
            raise
        return SupervisedBuild() if published else SupervisedBuild(failure=exc)


def run_supervised_data_input_build(
    spawn: Callable[..., Any],
    config: Mapping[str, Any],
    *,
    store: SourceCacheStore,
    identity: SourceCacheIdentity,
    base_dir: Path,
    profile: ExecutionProfile,
    refresh: bool,
    budget: IsolatedExecutionBudget,
    worker_config: IsolatedWorkerConfig,
    progress: Callable[[int, int], None] | None = None,
) -> SupervisedBuild:
    """Build one Data Input's snapshot in a spawned worker under parent-chosen ids.

    See :func:`supervise_build`; :func:`published_data_input` settles a build
    that published. *progress*, when given, receives the rows and batches the
    child has written since its last call, while the worker runs and once after.
    """
    generation_id = str(uuid.uuid4())
    staging_token = new_staging_token()
    counter: BuildProgressCounter | None = None
    relay: contextlib.AbstractContextManager[None] = contextlib.nullcontext()
    if progress is not None:
        counter = BuildProgressCounter()
        relay = _relayed_progress(counter, progress)
    request = InputPreparationRequest(
        config=dict(config),
        base_dir=str(base_dir),
        cache_root=str(store.root),
        profile=profile,
        refresh=refresh,
        generation_id=generation_id,
        staging_token=staging_token,
        progress=counter,
    )
    with relay:
        return supervise_build(
            spawn,
            build_input_snapshot_worker,
            request,
            budget,
            config=worker_config,
            reconcile=lambda: (
                store.reconcile_unpublished(identity, generation_id, staging_token) == "published"
            ),
        )


def published_data_input(
    store: SourceCacheStore, identity: SourceCacheIdentity, build: SupervisedBuild
) -> InputPreparationOutcome:
    """Retire for a supervised Data Input build that published, and say what it published.

    The child deferred retirement; this process, whose own leases count, retires now.
    """
    store.retire_unleased(identity)
    outcome = build.outcome
    if outcome is None:
        # The worker died after publishing: the build succeeded.
        return InputPreparationOutcome.of(store.open_generation(identity))
    if not isinstance(outcome, InputPreparationOutcome):
        raise RuntimeError("input snapshot build worker returned an unexpected outcome")
    return outcome


def _preparation_worker_config(
    budget: IsolatedExecutionBudget, token: ExecutionCancellationToken, deadline: float
) -> IsolatedWorkerConfig:
    """An automatic build's worker config, stopped when its execution is cancelled.

    One deadline covers the whole preparation, including any time already spent
    waiting on another execution's build.
    """

    def stop_reason() -> WorkerTerminalReason | None:
        return "cancelled" if token.cancelled else None

    return capped_worker_config(
        budget,
        timeout_seconds=max(1.0, deadline - time.monotonic()),
        stop_reason=stop_reason,
        process_name="haute-input-prep",
    )


@dataclass(frozen=True, slots=True)
class _DataInputTarget:
    """One snapshot-backed Data Input, and the execution that prepares it."""

    node_id: str
    config: Mapping[str, Any]
    identity: SourceCacheIdentity
    signature: str | None
    build_class: str
    warning_code: str | None
    store: SourceCacheStore
    profile: ExecutionProfile
    execution_context: ExecutionContext
    base_dir: str | Path | None
    spawn: Any


def prepare_input_snapshots(
    order: Iterable[str],
    node_map: Mapping[str, Any],
    *,
    profile: ExecutionProfile | None,
    execution_context: ExecutionContext | None,
    base_dir: str | Path | None,
    schema_only: bool,
    store: SourceCacheStore | None = None,
    spawn: Any = None,
    deadline: float | None = None,
) -> tuple[InputPreparationRecord, ...]:
    """Reuse, build, or refresh every snapshot-backed input in *order*.

    Returns the per-input records, which are also recorded on the execution
    context so the terminal diagnostics carry them. *deadline* is the
    caller's monotonic deadline, which bounds every build and wait.
    """
    if schema_only:
        return ()
    if execution_context is None or execution_context.admission is None:
        return ()

    from haute._input_providers import (
        input_snapshot_build_class,
        input_snapshot_warning_code,
        source_cache_identity,
        source_signature,
    )

    candidates = snapshot_backed_inputs(order, node_map)
    if not candidates:
        return ()

    effective_profile = profile if profile is not None else execution_context.profile
    cache_store = store or _open_cache_store(
        candidates[0], base_dir=base_dir, profile=effective_profile
    )
    records: list[InputPreparationRecord] = []
    for node_id, kind, config in candidates:
        if kind == "api_input":
            for record in _prepare_api_input(
                node_id=node_id,
                config=config,
                store=cache_store,
                profile=effective_profile,
                execution_context=execution_context,
                spawn=spawn or run_isolated_worker,
                deadline=deadline,
            ):
                records.append(record)
                execution_context.record_input_preparation(record)
            continue
        record = _prepare_one(
            _DataInputTarget(
                node_id=node_id,
                config=config,
                identity=source_cache_identity(config, base_dir=base_dir),
                signature=source_signature(config, base_dir=base_dir),
                build_class=input_snapshot_build_class(
                    config,
                    base_dir=base_dir,
                    profile=effective_profile,
                    allow_admitted_eager=True,
                ),
                warning_code=input_snapshot_warning_code(config, base_dir=base_dir),
                store=cache_store,
                profile=effective_profile,
                execution_context=execution_context,
                base_dir=base_dir,
                spawn=spawn or run_isolated_worker,
            ),
            deadline=deadline,
        )
        records.append(record)
        execution_context.record_input_preparation(record)
    return tuple(records)


def prepare_snapshots_before_reading(
    node_map: Mapping[str, Any],
    *,
    operation: str,
    base_dir: str | Path | None,
) -> tuple[InputPreparationRecord, ...]:
    """Prepare the snapshot of every input in *node_map* for a read outside an execution.

    A caller that reads a snapshot-backed input without running the graph executor
    (``Pipeline.run()`` or ``score()``, deploy's resolution) prepares it as an execution
    prepares its inputs: a missing snapshot is built, a stale one refreshed, inside a hard
    memory cap, admitted on its own and released once preparation ends. A clean checkout
    holds no snapshot, so without this such a caller could only refuse.
    """
    if not snapshot_backed_inputs(node_map, node_map):
        return ()
    context = create_admitted_execution_context(
        operation=operation, profile=ExecutionProfile.LAZY_SINK
    )
    try:
        return prepare_input_snapshots(
            list(node_map),
            node_map,
            profile=ExecutionProfile.LAZY_SINK,
            execution_context=context,
            base_dir=base_dir,
            schema_only=False,
        )
    finally:
        context.release_admission(preserve_primary_error=True)


def _open_cache_store(
    first: tuple[str, InputKind, Mapping[str, Any]],
    *,
    base_dir: str | Path | None,
    profile: ExecutionProfile,
) -> SourceCacheStore:
    """The project's input cache, its folder created on first use.

    Creating that folder is the preparation's first write under the project, so a
    folder Windows refuses for its length fails here, before any build: it is reported
    for *first*, the first input that needed the cache, as its builds report theirs.
    """
    try:
        return SourceCacheStore(_cache_root())
    except OSError as exc:
        if path_too_long_error(exc) is None:
            raise
        from haute._input_providers import input_snapshot_build_class, source_cache_identity

        node_id, kind, config = first
        if kind == "api_input":
            from haute._json_shred._snapshots import api_input_snapshot_source

            digest = api_input_snapshot_source(config, str(config["path"])).group_digest
            build_class = "bounded"
            message = "Preparing this API Input's tables failed."
        else:
            digest = source_cache_identity(config, base_dir=base_dir).digest
            build_class = input_snapshot_build_class(
                config, base_dir=base_dir, profile=profile, allow_admitted_eager=True
            )
            message = "Preparing this Data Input's snapshot failed."
        raise _failure(
            node_id=node_id,
            digest=digest,
            build_class=build_class,
            reason_code="path_too_long",
            message=message,
            kind=kind,
        ) from exc


def _prepare_one(target: _DataInputTarget, *, deadline: float | None) -> InputPreparationRecord:
    started_at = time.monotonic()
    # A caller's own deadline (a job's) bounds the build as well: preparing an
    # input never outlasts the run it prepares for.
    deadline = _build_deadline() if deadline is None else min(_build_deadline(), deadline)
    node_id, digest, build_class = target.node_id, target.identity.digest, target.build_class
    while True:
        status = target.store.status(target.identity, source_signature=target.signature)
        if status.state == "corrupt":
            raise SourceCacheCorruptError(
                "source-cache generation is corrupt; clear and rebuild this Data Input snapshot"
            )
        generation = status.generation
        if target.signature == "missing":
            # An absent local source cannot refresh anything. A published
            # generation stays authoritative; without one there is nothing to
            # run from, and this is refused before any slot or worker is taken.
            if status.state == "ready" and generation is not None:
                logger.warning(
                    "input_snapshot_source_unavailable",
                    node_id=node_id,
                    identity_digest=digest,
                    generation_id=generation.generation_id,
                )
                return _reused_record(
                    node_id=node_id,
                    digest=digest,
                    build_class=build_class,
                    generation=generation,
                    elapsed_seconds=time.monotonic() - started_at,
                    warning_code="source_unavailable",
                )
            raise _failure(
                node_id=node_id,
                digest=digest,
                build_class=build_class,
                reason_code="source_invalid",
                message=_missing_source_message(target),
            )
        if (
            status.state == "ready"
            and status.freshness in ("fresh", "unknown")
            and generation is not None
        ):
            return _reused_record(
                node_id=node_id,
                digest=digest,
                build_class=build_class,
                generation=generation,
                elapsed_seconds=time.monotonic() - started_at,
                warning_code=target.warning_code,
            )
        refresh = status.state == "ready"
        waiting = _acquire_single_flight(digest)
        if waiting is None:
            break
        # Another execution in this process is building the same identity;
        # wait for it and re-read status rather than building again. The wait
        # is polled so this execution's own cancellation and time budget still
        # apply while another execution owns the build.
        _wait_for_single_flight(
            waiting.event,
            execution_context=target.execution_context,
            node_id=node_id,
            digest=digest,
            build_class=build_class,
            deadline=deadline,
        )
        owner_error = waiting.error
        if isinstance(owner_error, InputPreparationError):
            # The owner's refusal is this execution's refusal too: rebuilding
            # would repeat exactly the failure that has just been recorded.
            raise _failure(
                node_id=node_id,
                digest=digest,
                build_class=build_class,
                reason_code=owner_error.reason_code,
                message=(
                    f"Another execution's snapshot build of this Data Input failed: {owner_error}"
                ),
            ) from owner_error

    build_error: BaseException | None = None
    try:
        return _run_build(
            target,
            refresh=refresh,
            started_at=started_at,
            deadline=deadline,
            current_generation=generation,
        )
    except BaseException as exc:
        build_error = exc
        raise
    finally:
        _release_single_flight(digest, build_error)


def _missing_source_message(target: _DataInputTarget) -> str:
    """A Data Input's refusal when its file is not there and it has no snapshot, naming
    the path from the project root, as a save and ``haute lint`` name a misspelt one."""
    from haute._input_providers import local_source_path

    path = local_source_path(target.config, target.base_dir)
    named = "This Data Input's source" if path is None else display_file(path)
    return (
        f"{named} names no file: it may have been moved, renamed or deleted, and this Data "
        "Input has no published snapshot to run from."
    )


def _failure(
    *,
    node_id: str,
    digest: str,
    build_class: str,
    reason_code: str,
    message: str,
    kind: InputKind = "data_input",
    cause: BaseException | None = None,
) -> InputPreparationError:
    """The preparation's refusal. A build that failed (*cause*, with *reason_code*
    ``build_failed``) for a reason Haute names is ``source_invalid`` and says that
    reason after *message* (:func:`_named_failure`); one nothing names keeps *message*
    alone, since its text may hold a provider's locator or secret."""
    named = None if cause is None or reason_code != "build_failed" else _named_failure(cause)
    if named is not None:
        reason_code = "source_invalid"
        message = f"{message.removesuffix('.')}: {named}"
    remediation = (
        _API_INPUT_REMEDIATION_BY_REASON.get(reason_code, _API_INPUT_REMEDIATION)
        if kind == "api_input"
        else _REMEDIATION_BY_REASON.get(reason_code, _REMEDIATION)
    )
    return InputPreparationError(
        message,
        node_id=node_id,
        identity_digest=digest,
        build_class=build_class,
        reason_code=reason_code,
        remediation=remediation,
    )


def _wait_for_single_flight(
    event: threading.Event,
    *,
    execution_context: ExecutionContext,
    node_id: str,
    digest: str,
    build_class: str,
    deadline: float,
    kind: InputKind = "data_input",
) -> None:
    """Wait for another execution's build, staying cancellable and bounded."""
    noun = "input's tables" if kind == "api_input" else "Data Input's snapshot"
    while not event.wait(timeout=0.1):
        if time.monotonic() > deadline:
            raise _failure(
                node_id=node_id,
                digest=digest,
                build_class=build_class,
                reason_code="timed_out",
                message=(
                    f"Waiting for another execution's build of this {noun} "
                    "exceeded its time budget."
                ),
                kind=kind,
            )
        try:
            execution_context.checkpoint(label="input_snapshot_preparation_wait")
        except ExecutionCancelledError as exc:
            raise _failure(
                node_id=node_id,
                digest=digest,
                build_class=build_class,
                reason_code="cancelled",
                message=f"Preparing this {noun} was cancelled.",
                kind=kind,
            ) from exc


def _named_failure(exc: BaseException) -> str | None:
    """What every edge says of a build's own failure when Haute names it, else ``None``.

    Named in the words :mod:`haute._failure_answers` gives it, the words the input's
    panel gives a build it starts: a file whose bytes cannot be read, a value its
    column's type does not hold, a setting or a reader package Haute refuses, a file the
    operating system refused. A worker's failure is the one the child named where it
    was raised. A worker that could not run the build, or was stopped, is not the
    input's failure, and a failure nothing names is never said: a provider's message
    can hold a connection string.
    """
    from haute._failure_answers import answer_from_remote, classify_failure
    from haute._worker_failures import WorkerError, WorkerRemoteError

    if isinstance(exc, WorkerRemoteError):
        answer = answer_from_remote(exc, operation="input_snapshot_build")
    elif isinstance(exc, WorkerError):
        return None
    else:
        answer = classify_failure(exc)
    if answer is None or answer.terminal_reason == "memory_limited":
        return None
    return answer.message


def _classify_local_failure(
    exc: BaseException,
    *,
    deadline: float,
    cancelled: bool,
) -> str:
    if isinstance(exc, ExecutionCancelledError):
        return "cancelled"
    if memory_error_in(exc) is not None:
        return "memory_limited"
    if path_too_long_error(exc) is not None:
        return "path_too_long"
    if isinstance(exc, SourceCacheBuildError):
        if time.monotonic() > deadline:
            return "timed_out"
        if cancelled:
            return "cancelled"
    return "build_failed"


def _classify_worker_failure(exc: BaseException) -> str:
    # A worker exception arrives as ``WorkerRemoteError`` carrying the
    # child's exception type name, so classify on that name before falling back
    # to the generic memory heuristic.
    if worker_failure_is_cap_unavailable(exc):
        return "cap_unavailable"
    if worker_failure_is_path_too_long(exc):
        return "path_too_long"
    if worker_failure_is_memory(exc):
        return "memory_limited"
    reason = getattr(exc, "terminal_reason", None)
    if reason in ("timed_out", "cancelled"):
        return str(reason)
    return "build_failed"


def _run_build(
    target: _DataInputTarget,
    *,
    refresh: bool,
    started_at: float,
    deadline: float,
    current_generation: SourceCacheGeneration | None,
) -> InputPreparationRecord:
    from haute._input_providers import build_input_snapshot

    node_id, store, identity = target.node_id, target.store, target.identity
    digest, build_class = identity.digest, target.build_class
    execution_context = target.execution_context
    action: PreparationAction = "refreshed" if refresh else "built"
    in_process = current_native_memory_backend() is not None
    execution: PreparationExecution = "in_process" if in_process else "worker"
    budget = None if in_process else isolated_execution_budget(execution_context)
    memory_limit_bytes = (
        execution_context.memory_limit_bytes if budget is None else budget.memory_limit_bytes
    )

    # Spawned build: only a `required` policy on a host that cannot install the
    # cap stops here (elsewhere the worker is capped, or supervised by its
    # parent). A ready-but-stale generation is still served; only a missing one
    # is refused typed, before any provider access.
    if not in_process and _cap_required_but_unavailable():
        if refresh and current_generation is not None:
            logger.warning(
                "input_snapshot_cap_unavailable_stale_reused",
                node_id=node_id,
                identity_digest=digest,
                generation_id=current_generation.generation_id,
            )
            return _reused_record(
                node_id=node_id,
                digest=digest,
                build_class=build_class,
                generation=current_generation,
                elapsed_seconds=time.monotonic() - started_at,
                warning_code="cap_unavailable_stale_reused",
            )
        raise _failure(
            node_id=node_id,
            digest=digest,
            build_class=build_class,
            reason_code="cap_unavailable",
            message=(
                "This host cannot install the native memory cap an automatic "
                "snapshot build requires."
            ),
        )

    # Announced only once a build actually starts: a refusal or a reuse above
    # never reports an automatic build that did not happen.
    logger.warning(
        "input_snapshot_auto_build",
        node_id=node_id,
        identity_digest=digest,
        build_class=build_class,
        action=action,
        execution=execution,
        memory_limit_bytes=memory_limit_bytes,
    )

    def built(outcome: InputPreparationOutcome) -> InputPreparationRecord:
        return _built_record(
            node_id=node_id,
            digest=digest,
            action=action,
            build_class=build_class,
            execution=execution,
            memory_limit_bytes=memory_limit_bytes,
            built=outcome,
            elapsed_seconds=time.monotonic() - started_at,
            warning_code=target.warning_code,
        )

    if in_process:
        token = execution_context.cancellation_token
        try:
            generation = build_input_snapshot(
                target.config,
                store=store,
                base_dir=target.base_dir,
                profile=target.profile,
                refresh=refresh,
                cancellation=lambda: token.cancelled,
                deadline=deadline,
                execution_context=execution_context,
                allow_admitted_eager=True,
            )
        except SourceCacheCorruptError:
            raise
        except Exception as exc:
            raise _failure(
                node_id=node_id,
                digest=digest,
                build_class=build_class,
                reason_code=_classify_local_failure(
                    exc, deadline=deadline, cancelled=token.cancelled
                ),
                message="Preparing this Data Input's snapshot failed.",
                cause=exc,
            ) from exc
        return built(InputPreparationOutcome.of(generation))

    if budget is None:
        raise RuntimeError("a spawned snapshot build requires an admitted budget")
    from haute._project_context import current_project

    base_dir = target.base_dir
    build = run_supervised_data_input_build(
        target.spawn,
        target.config,
        store=store,
        identity=identity,
        base_dir=Path(base_dir).resolve() if base_dir is not None else current_project().root,
        profile=target.profile,
        refresh=refresh,
        budget=budget,
        worker_config=_preparation_worker_config(
            budget, execution_context.cancellation_token, deadline
        ),
    )
    if build.failure is not None:
        successor = store.status(identity, source_signature=target.signature)
        successor_generation = successor.generation
        if (
            successor.state == "ready"
            and successor.freshness in ("fresh", "unknown")
            and successor_generation is not None
        ):
            return _reused_record(
                node_id=node_id,
                digest=digest,
                build_class=build_class,
                generation=successor_generation,
                elapsed_seconds=time.monotonic() - started_at,
                warning_code=target.warning_code,
            )
        raise _failure(
            node_id=node_id,
            digest=digest,
            build_class=build_class,
            reason_code=_classify_worker_failure(build.failure),
            message="Preparing this Data Input's snapshot failed.",
            cause=build.failure,
        ) from build.failure
    return built(published_data_input(store, identity, build))


def _api_input_reused_records(
    node_id: str,
    statuses: Iterable[tuple[Any, SourceCacheStatus]],
    *,
    started_at: float,
    warning_code: str | None,
) -> list[InputPreparationRecord]:
    records: list[InputPreparationRecord] = []
    for table, status in statuses:
        assert status.generation is not None
        records.append(
            _reused_record(
                node_id=node_id,
                digest=table.identity.digest,
                build_class="bounded",
                generation=status.generation,
                elapsed_seconds=time.monotonic() - started_at,
                warning_code=warning_code,
            )
        )
    return records


def _prepare_api_input(
    *,
    node_id: str,
    config: Mapping[str, Any],
    store: SourceCacheStore,
    profile: ExecutionProfile,
    execution_context: ExecutionContext,
    spawn: Any,
    deadline: float | None,
) -> list[InputPreparationRecord]:
    """Reuse, build, or refresh every emitting table of one structured API Input.

    Every table the node emits is prepared. When any is missing or stale the
    source is shredded once and each missing or stale table is written in
    that pass; fresh tables are left as they are. One record per table.
    """
    from haute._json_shred._snapshots import (
        api_input_snapshot_source,
        api_input_source_signature,
        api_input_table_statuses,
    )

    started_at = time.monotonic()
    deadline = _build_deadline() if deadline is None else min(_build_deadline(), deadline)
    source = api_input_snapshot_source(config, str(config["path"]))
    if not source.tables:
        # The node builder owns the rejection of an API Input that emits nothing.
        return []
    group = source.group_digest
    while True:
        signature = api_input_source_signature(source.data_path)
        statuses = api_input_table_statuses(source, store, source_signature=signature)
        if any(status.state == "corrupt" for _table, status in statuses):
            raise SourceCacheCorruptError(
                "source-cache generation is corrupt; clear and rebuild this API Input's tables"
            )
        if signature == "missing":
            # An absent source refreshes nothing. Published tables stay
            # authoritative; a table without one has nothing to run from.
            if all(status.state == "ready" for _table, status in statuses):
                logger.warning(
                    "input_snapshot_source_unavailable",
                    node_id=node_id,
                    identity_digest=group,
                )
                return _api_input_reused_records(
                    node_id, statuses, started_at=started_at, warning_code="source_unavailable"
                )
            raise _failure(
                node_id=node_id,
                digest=group,
                build_class="bounded",
                reason_code="source_invalid",
                message=(
                    f"{display_file(source.data_path)} is not there: it may have been moved, "
                    "renamed or deleted, and not every table of this API Input has a published "
                    "snapshot to run from."
                ),
                kind="api_input",
            )
        to_build = [
            table.label
            for table, status in statuses
            if not (
                status.state == "ready"
                and status.freshness in ("fresh", "unknown")
                and status.generation is not None
            )
        ]
        if not to_build:
            return _api_input_reused_records(
                node_id, statuses, started_at=started_at, warning_code=None
            )
        waiting = _acquire_single_flight(group)
        if waiting is None:
            break
        # Another execution in this process is building this node's tables;
        # wait, then read every status again rather than building twice.
        _wait_for_single_flight(
            waiting.event,
            execution_context=execution_context,
            node_id=node_id,
            digest=group,
            build_class="bounded",
            deadline=deadline,
            kind="api_input",
        )
        owner_error = waiting.error
        if isinstance(owner_error, InputPreparationError):
            raise _failure(
                node_id=node_id,
                digest=group,
                build_class="bounded",
                reason_code=owner_error.reason_code,
                message=(
                    f"Another execution's build of this API Input's tables failed: {owner_error}"
                ),
                kind="api_input",
            ) from owner_error

    build_error: BaseException | None = None
    try:
        return _run_api_input_build(
            node_id=node_id,
            source=source,
            statuses=statuses,
            to_build=to_build,
            signature=signature,
            store=store,
            profile=profile,
            execution_context=execution_context,
            spawn=spawn,
            started_at=started_at,
            deadline=deadline,
        )
    except BaseException as exc:
        build_error = exc
        raise
    finally:
        _release_single_flight(group, build_error)


def _run_api_input_build(
    *,
    node_id: str,
    source: Any,
    statuses: tuple[tuple[Any, SourceCacheStatus], ...],
    to_build: list[str],
    signature: str,
    store: SourceCacheStore,
    profile: ExecutionProfile,
    execution_context: ExecutionContext,
    spawn: Any,
    started_at: float,
    deadline: float,
) -> list[InputPreparationRecord]:
    from haute._json_shred._snapshots import (
        api_input_table_statuses,
        build_api_input_tables,
        run_supervised_api_input_build,
    )

    group = source.group_digest
    building = set(to_build)
    refreshed = {
        table.identity.digest
        for table, status in statuses
        if table.label in building and status.state == "ready"
    }
    in_process = current_native_memory_backend() is not None
    execution: PreparationExecution = "in_process" if in_process else "worker"
    budget = None if in_process else isolated_execution_budget(execution_context)
    memory_limit_bytes = (
        execution_context.memory_limit_bytes if budget is None else budget.memory_limit_bytes
    )

    if not in_process and _cap_required_but_unavailable():
        # Without a cap only already-published tables can serve: stale ones
        # are reused, and a missing one is refused before the source is read.
        if all(
            status.generation is not None for table, status in statuses if table.label in building
        ):
            logger.warning(
                "input_snapshot_cap_unavailable_stale_reused",
                node_id=node_id,
                identity_digest=group,
            )
            return _api_input_reused_records(
                node_id,
                statuses,
                started_at=started_at,
                warning_code="cap_unavailable_stale_reused",
            )
        raise _failure(
            node_id=node_id,
            digest=group,
            build_class="bounded",
            reason_code="cap_unavailable",
            message=(
                "This host cannot install the native memory cap an automatic "
                "snapshot build requires."
            ),
            kind="api_input",
        )

    logger.warning(
        "input_snapshot_auto_build",
        node_id=node_id,
        identity_digest=group,
        build_class="bounded",
        action="refreshed" if refreshed else "built",
        execution=execution,
        memory_limit_bytes=memory_limit_bytes,
        tables=to_build,
    )

    if in_process:
        token = execution_context.cancellation_token
        try:
            build_api_input_tables(
                source,
                to_build,
                store=store,
                profile=profile,
                cancellation=lambda: token.cancelled,
                deadline=deadline,
                execution_context=execution_context,
            )
        except SourceCacheCorruptError:
            raise
        except Exception as exc:
            raise _failure(
                node_id=node_id,
                digest=group,
                build_class="bounded",
                reason_code=_classify_local_failure(
                    exc, deadline=deadline, cancelled=token.cancelled
                ),
                message="Preparing this API Input's tables failed.",
                kind="api_input",
                cause=exc,
            ) from exc
    else:
        if budget is None:
            raise RuntimeError("a spawned snapshot build requires an admitted budget")
        try:
            run_supervised_api_input_build(
                source,
                to_build,
                store=store,
                profile=profile,
                budget=budget,
                worker_config=_preparation_worker_config(
                    budget, execution_context.cancellation_token, deadline
                ),
                spawn=spawn,
            )
        except Exception as exc:
            reason_code = _classify_worker_failure(exc)
            successors = api_input_table_statuses(source, store, source_signature=signature)
            if all(
                status.state == "ready"
                and status.freshness in ("fresh", "unknown")
                and status.generation is not None
                for _table, status in successors
            ):
                return _api_input_reused_records(
                    node_id, successors, started_at=started_at, warning_code=None
                )
            raise _failure(
                node_id=node_id,
                digest=group,
                build_class="bounded",
                reason_code=reason_code,
                message="Preparing this API Input's tables failed.",
                kind="api_input",
                cause=exc,
            ) from exc

    records: list[InputPreparationRecord] = []
    for table, status in api_input_table_statuses(source, store, source_signature=signature):
        generation = status.generation
        if generation is None:
            raise RuntimeError(f"API Input table {table.label!r} has no generation after its build")
        digest = table.identity.digest
        records.append(
            _reused_record(
                node_id=node_id,
                digest=digest,
                build_class="bounded",
                generation=generation,
                elapsed_seconds=time.monotonic() - started_at,
                warning_code=None,
            )
            if table.label not in building
            else _built_record(
                node_id=node_id,
                digest=digest,
                action="refreshed" if digest in refreshed else "built",
                build_class="bounded",
                execution=execution,
                memory_limit_bytes=memory_limit_bytes,
                built=InputPreparationOutcome.of(generation),
                elapsed_seconds=time.monotonic() - started_at,
                warning_code=None,
            )
        )
    return records
