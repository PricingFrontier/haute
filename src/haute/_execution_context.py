"""Shared execution context for long-running graph work."""

from __future__ import annotations

import contextlib
import contextvars
import math
import os
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from functools import cache
from typing import TYPE_CHECKING, Any, cast

from haute._logging import get_logger
from haute._process_memory import current_process_rss_bytes

if TYPE_CHECKING:
    from types import TracebackType

    from haute._chunked_writes import ChunkedWrite
    from haute._step_progress import StepProgressReporter

EXECUTION_METRICS_SCHEMA_VERSION = 1
EXECUTION_TELEMETRY_SCHEMA_VERSION = 1
_DEFAULT_MAX_RETAINED_STAGES = 200
_DEFAULT_MAX_RETAINED_MEMORY_PRESSURE_EVENTS = 32
_MAX_RETAINED_COLUMN_WIDTHS = 128
_MAX_STREAMABILITY_EVIDENCE = 32
_MAX_TELEMETRY_ATTRIBUTES = 48
_MAX_TELEMETRY_STRING_LENGTH = 128
_MEMORY_PRESSURE_THRESHOLDS: tuple[float, ...] = (0.50, 0.75, 0.90)
_TERMINAL_NON_STATES = frozenset({"pending", "queued", "running"})
_STREAMING_STRATEGIES = frozenset(
    {"projected", "schema-all-except", "unprojected-streaming-boundary"}
)
# A conservative run still materialises at its group-by boundary; only the
# estimate that would have sized it is missing.
_MATERIALISING_STRATEGIES = frozenset(
    {"full-width-admitted-eager", "materialisation-boundary", "full-width-conservative"}
)
_CURRENT_EXECUTION_CONTEXT: contextvars.ContextVar[ExecutionContext | None] = (
    contextvars.ContextVar("haute_current_execution_context", default=None)
)
# The flattened graph a walk or its planning runs, for naming its nodes in messages only.
_NAMING_GRAPH: contextvars.ContextVar[Any] = contextvars.ContextVar(
    "haute_naming_graph", default=None
)
# The execution that work outside its stages reads for (a walk given one, a trace), for its
# reads only.
_READING_FOR: contextvars.ContextVar[ExecutionContext | None] = contextvars.ContextVar(
    "haute_reading_for", default=None
)
logger = get_logger(component="execution_context")


class ExecutionProfile(StrEnum):
    """Named execution profiles shared by execution, routes, and metrics."""

    PREVIEW_EAGER = "preview_eager"
    LAZY_SINK = "lazy_sink"
    TRAINING_PREP = "training_prep"
    OPTIMISER_SETUP = "optimiser_setup"
    OPTIMISER_SOLVE = "optimiser_solve"
    EXPLORE_ANALYSIS = "explore_analysis"
    DEPLOY_LIVE = "deploy_live"
    DEPLOY_BATCH = "deploy_batch"
    NODE_SNAPSHOT = "node_snapshot"


@dataclass(frozen=True, slots=True)
class ExecutionTelemetryEvent:
    """Bounded terminal telemetry event with no request identifiers."""

    schema_version: int
    event: str
    attributes: Mapping[str, str | int | float | bool | None]

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "event": self.event,
            "attributes": dict(self.attributes),
        }


@cache
def _execution_telemetry_enabled() -> bool:
    """Parse the process-wide telemetry toggle once."""
    raw = os.environ.get("HAUTE_EXECUTION_TELEMETRY")
    if raw is None:
        return False
    normalised = raw.strip().lower()
    if normalised in {"1", "true", "yes", "on"}:
        return True
    if normalised in {"", "0", "false", "no", "off"}:
        return False
    raise ValueError(
        "HAUTE_EXECUTION_TELEMETRY must be an explicit boolean (true/false, yes/no, on/off, or 1/0)"
    )


def configure_execution_telemetry() -> bool:
    """Validate and warm telemetry configuration after server environment loading."""
    _execution_telemetry_enabled.cache_clear()
    return _execution_telemetry_enabled()


def _bounded_telemetry_attributes(
    raw_attributes: Mapping[str, object],
) -> dict[str, str | int | float | bool | None]:
    """Normalise one complete bounded telemetry allow-list without truncation."""
    if len(raw_attributes) > _MAX_TELEMETRY_ATTRIBUTES:
        raise ValueError(
            f"Execution telemetry attribute allow-list exceeds {_MAX_TELEMETRY_ATTRIBUTES} entries"
        )
    attributes: dict[str, str | int | float | bool | None] = {}
    for name, value in raw_attributes.items():
        if value is None or isinstance(value, (bool, int)):
            attributes[name] = value
        elif isinstance(value, float):
            attributes[name] = value if math.isfinite(value) else None
        elif isinstance(value, str):
            attributes[name] = value[:_MAX_TELEMETRY_STRING_LENGTH]
        else:
            attributes[name] = None
    return attributes


class ExecutionCancelledError(RuntimeError):
    """Raised when an execution context has been cancelled."""

    def __init__(
        self,
        operation: str,
        *,
        job_id: str | None = None,
        cancellation_latency_ms: float | None = None,
    ) -> None:
        detail = f"Execution {operation!r} was cancelled"
        if job_id:
            detail = f"{detail} (job_id={job_id!r})"
        super().__init__(detail)
        self.operation = operation
        self.job_id = job_id
        self.cancellation_latency_ms = cancellation_latency_ms


class ExecutionMemoryLimitExceededError(MemoryError):
    """Raised when a sampled memory checkpoint exceeds the configured budget."""

    def __init__(
        self,
        operation: str,
        *,
        rss_bytes: int | None,
        limit_bytes: int,
        job_id: str | None = None,
        baseline_rss_bytes: int | None = None,
        rss_limit_bytes: int | None = None,
        reason: str = "rss_exceeds_memory_limit",
    ) -> None:
        if reason == "memory_sampler_unavailable":
            detail = (
                f"Execution {operation!r} could not enforce its memory budget "
                "because the RSS sampler became unavailable"
            )
        else:
            if rss_bytes is None:
                raise ValueError(
                    "rss_bytes may be None only when reason is 'memory_sampler_unavailable'"
                )
            if baseline_rss_bytes is None:
                detail = (
                    f"Execution {operation!r} exceeded its memory budget: "
                    f"{rss_bytes} bytes used > {limit_bytes} bytes allowed"
                )
            elif reason == "process_rss_limit_exceeded":
                detail = (
                    f"Execution {operation!r} exceeded its process RSS cap: "
                    f"{rss_bytes} bytes used > {rss_limit_bytes} bytes allowed"
                )
            else:
                rss_growth_bytes = rss_bytes - baseline_rss_bytes
                detail = (
                    f"Execution {operation!r} exceeded its memory growth budget: "
                    f"{rss_growth_bytes} bytes over admission baseline > "
                    f"{limit_bytes} bytes allowed"
                )
        if job_id:
            detail = f"{detail} (job_id={job_id!r})"
        super().__init__(detail)
        self.operation = operation
        self.job_id = job_id
        self.rss_bytes = rss_bytes
        self.limit_bytes = limit_bytes
        self.baseline_rss_bytes = baseline_rss_bytes
        self.rss_limit_bytes = rss_limit_bytes
        self.reason = reason

    def to_payload(self) -> dict[str, object]:
        return {
            "error_code": "memory_limit",
            "operation": self.operation,
            "job_id": self.job_id,
            "memory_limit_bytes": self.limit_bytes,
            "rss_bytes": self.rss_bytes,
            "baseline_rss_bytes": self.baseline_rss_bytes,
            "rss_limit_bytes": self.rss_limit_bytes,
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class ExecutionAdmission:
    """Decision metadata captured before a bounded execution starts."""

    operation: str
    profile: ExecutionProfile
    memory_limit_bytes: int
    rss_at_admission_bytes: int | None
    rss_limit_bytes: int | None
    headroom_bytes: int | None
    config_key: str
    process_rss_limit_bytes: int | None = None
    budget_policy: str = "fixed_default"
    available_ram_bytes: int | None = None
    os_reserve_bytes: int | None = None
    admitted: bool = True
    reason: str = "within_memory_budget"
    # Whether the run keeps in memory a frame it would otherwise stage on disk: a
    # request of one quote, or a preview under the ``in_memory`` pipeline setting.
    in_memory: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "admitted": self.admitted,
            "operation": self.operation,
            "profile": self.profile.value,
            "memory_limit_bytes": self.memory_limit_bytes,
            "rss_at_admission_bytes": self.rss_at_admission_bytes,
            "rss_limit_bytes": self.rss_limit_bytes,
            "process_rss_limit_bytes": self.process_rss_limit_bytes,
            "headroom_bytes": self.headroom_bytes,
            "config_key": self.config_key,
            "budget_policy": self.budget_policy,
            "available_ram_bytes": self.available_ram_bytes,
            "os_reserve_bytes": self.os_reserve_bytes,
            "reason": self.reason,
            "in_memory": self.in_memory,
        }


@dataclass(frozen=True, slots=True)
class ExecutionStageMetric:
    """One timed execution stage with RSS samples at the stage boundary."""

    name: str
    elapsed_ms: float
    operation: str
    profile: ExecutionProfile
    node_id: str | None = None
    job_id: str | None = None
    rss_start_bytes: int | None = None
    rss_end_bytes: int | None = None
    rss_peak_bytes: int | None = None
    n_collects: int = 0
    n_checkpoints: int = 0
    schema_version: int = EXECUTION_METRICS_SCHEMA_VERSION

    @property
    def rss_delta_bytes(self) -> int | None:
        if self.rss_start_bytes is None or self.rss_end_bytes is None:
            return None
        return self.rss_end_bytes - self.rss_start_bytes

    def to_summary(self) -> ExecutionStageSummary:
        return ExecutionStageSummary(
            name=self.name,
            operation=self.operation,
            profile=self.profile,
            elapsed_ms=self.elapsed_ms,
            node_id=self.node_id,
            job_id=self.job_id,
            rss_start_bytes=self.rss_start_bytes,
            rss_end_bytes=self.rss_end_bytes,
            rss_delta_bytes=self.rss_delta_bytes,
            rss_peak_bytes=self.rss_peak_bytes,
            n_collects=self.n_collects,
            n_checkpoints=self.n_checkpoints,
            schema_version=self.schema_version,
        )


@dataclass(frozen=True, slots=True)
class ExecutionStageSummary:
    """Serializable public shape for one retained execution stage."""

    name: str
    operation: str
    profile: ExecutionProfile
    elapsed_ms: float
    node_id: str | None
    job_id: str | None
    rss_start_bytes: int | None
    rss_end_bytes: int | None
    rss_delta_bytes: int | None
    rss_peak_bytes: int | None
    n_collects: int = 0
    n_checkpoints: int = 0
    schema_version: int = EXECUTION_METRICS_SCHEMA_VERSION

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "name": self.name,
            "operation": self.operation,
            "profile": self.profile.value,
            "elapsed_ms": self.elapsed_ms,
            "node_id": self.node_id,
            "job_id": self.job_id,
            "rss_start_bytes": self.rss_start_bytes,
            "rss_end_bytes": self.rss_end_bytes,
            "rss_delta_bytes": self.rss_delta_bytes,
            "rss_peak_bytes": self.rss_peak_bytes,
            "n_collects": self.n_collects,
            "n_checkpoints": self.n_checkpoints,
        }


@dataclass(frozen=True, slots=True)
class ExecutionMemoryPressureEvent:
    """One bounded advisory memory-pressure event."""

    operation: str
    profile: ExecutionProfile
    threshold_ratio: float
    threshold_percent: int
    rss_bytes: int
    rss_limit_bytes: int
    headroom_bytes: int
    headroom_used_bytes: int
    rss_peak_bytes: int
    job_id: str | None = None
    node_id: str | None = None
    stage: str | None = None
    label: str | None = None
    memory_limit_bytes: int | None = None
    memory_baseline_bytes: int | None = None
    baseline_rss_bytes: int | None = None
    budget_policy: str | None = None
    config_key: str | None = None
    available_ram_bytes: int | None = None
    os_reserve_bytes: int | None = None
    pressure_ratio: float = 0.0
    event: str = "memory_pressure"
    schema_version: int = EXECUTION_METRICS_SCHEMA_VERSION

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "event": self.event,
            "operation": self.operation,
            "profile": self.profile.value,
            "job_id": self.job_id,
            "node_id": self.node_id,
            "stage": self.stage,
            "label": self.label,
            "threshold_ratio": self.threshold_ratio,
            "threshold_percent": self.threshold_percent,
            "rss_bytes": self.rss_bytes,
            "rss_limit_bytes": self.rss_limit_bytes,
            "headroom_bytes": self.headroom_bytes,
            "headroom_used_bytes": self.headroom_used_bytes,
            "rss_peak_bytes": self.rss_peak_bytes,
            "memory_limit_bytes": self.memory_limit_bytes,
            "memory_baseline_bytes": self.memory_baseline_bytes,
            "baseline_rss_bytes": self.baseline_rss_bytes,
            "budget_policy": self.budget_policy,
            "config_key": self.config_key,
            "available_ram_bytes": self.available_ram_bytes,
            "os_reserve_bytes": self.os_reserve_bytes,
            "pressure_ratio": self.pressure_ratio,
        }


@dataclass(frozen=True, slots=True)
class ExecutionTraceSummary:
    """Bounded, serializable summary safe to keep in job status metadata."""

    operation: str
    profile: ExecutionProfile
    job_id: str | None
    stages: tuple[ExecutionStageSummary, ...]
    stage_count: int
    total_elapsed_ms: float
    node_elapsed_ms: dict[str, float]
    stage_elapsed_ms: dict[str, float]
    rss_start_bytes: int | None = None
    rss_end_bytes: int | None = None
    rss_delta_bytes: int | None = None
    rss_peak_bytes: int | None = None
    n_collects: int = 0
    n_checkpoints: int = 0
    memory_pressure_events: tuple[ExecutionMemoryPressureEvent, ...] = ()
    memory_pressure_event_count: int = 0
    status: str | None = None
    terminal_reason: str | None = None
    schema_version: int = EXECUTION_METRICS_SCHEMA_VERSION

    @property
    def retained_stage_count(self) -> int:
        return len(self.stages)

    @property
    def truncated_stage_count(self) -> int:
        return max(0, self.stage_count - self.retained_stage_count)

    @property
    def retained_memory_pressure_event_count(self) -> int:
        return len(self.memory_pressure_events)

    @property
    def truncated_memory_pressure_event_count(self) -> int:
        return max(
            0,
            self.memory_pressure_event_count - self.retained_memory_pressure_event_count,
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "operation": self.operation,
            "profile": self.profile.value,
            "job_id": self.job_id,
            "status": self.status,
            "terminal_reason": self.terminal_reason,
            "stage_count": self.stage_count,
            "retained_stage_count": self.retained_stage_count,
            "truncated_stage_count": self.truncated_stage_count,
            "stages_truncated": self.truncated_stage_count > 0,
            "total_elapsed_ms": self.total_elapsed_ms,
            "node_elapsed_ms": dict(self.node_elapsed_ms),
            "stage_elapsed_ms": dict(self.stage_elapsed_ms),
            "rss_start_bytes": self.rss_start_bytes,
            "rss_end_bytes": self.rss_end_bytes,
            "rss_delta_bytes": self.rss_delta_bytes,
            "rss_peak_bytes": self.rss_peak_bytes,
            "max_rss_bytes": self.rss_peak_bytes,
            "n_collects": self.n_collects,
            "n_checkpoints": self.n_checkpoints,
            "stages": [stage.to_dict() for stage in self.stages],
            "memory_pressure_event_count": self.memory_pressure_event_count,
            "retained_memory_pressure_event_count": (self.retained_memory_pressure_event_count),
            "truncated_memory_pressure_event_count": (self.truncated_memory_pressure_event_count),
            "memory_pressure_events_truncated": (self.truncated_memory_pressure_event_count > 0),
            "memory_pressure_events": [event.to_dict() for event in self.memory_pressure_events],
        }


@dataclass(slots=True)
class _ActiveStage:
    """Mutable RSS peak tracker for stages active on the current thread."""

    name: str
    node_id: str | None
    rss_peak_bytes: int | None = None
    n_collects: int = 0
    n_checkpoints: int = 0


@dataclass(frozen=True, slots=True)
class ExecutionColumnWidths:
    """Observed or planned column widths for one execution node."""

    node_id: str
    input_width: int | None = None
    output_width: int | None = None
    requested_width: int | None = None
    physically_scanned_width: int | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "input_width": self.input_width,
            "output_width": self.output_width,
            "requested_width": self.requested_width,
            "physically_scanned_width": self.physically_scanned_width,
        }


class ExecutionMetricsRecorder:
    """Thread-safe in-memory recorder for execution timing and memory samples."""

    def __init__(
        self,
        *,
        max_stages: int = _DEFAULT_MAX_RETAINED_STAGES,
        max_memory_pressure_events: int = _DEFAULT_MAX_RETAINED_MEMORY_PRESSURE_EVENTS,
    ) -> None:
        if max_stages < 0:
            raise ValueError("max_stages must be >= 0")
        if max_memory_pressure_events < 0:
            raise ValueError("max_memory_pressure_events must be >= 0")
        self._max_stages = max_stages
        self._max_memory_pressure_events = max_memory_pressure_events
        self._lock = threading.RLock()
        self._stages: list[ExecutionStageMetric] = []
        self._memory_pressure_events: list[ExecutionMemoryPressureEvent] = []
        self._stage_count = 0
        self._memory_pressure_event_count = 0
        self._total_elapsed_ms = 0.0
        self._node_elapsed_ms: dict[str, float] = {}
        self._stage_elapsed_ms: dict[str, float] = {}
        self._rss_start_bytes: int | None = None
        self._rss_end_bytes: int | None = None
        self._rss_peak_bytes: int | None = None
        self._n_collects = 0
        self._n_checkpoints = 0

    def record(self, metric: ExecutionStageMetric) -> None:
        self._validate_metric(metric)
        with self._lock:
            self._stage_count += 1
            self._total_elapsed_ms = _round_ms(self._total_elapsed_ms + metric.elapsed_ms)
            self._stage_elapsed_ms[metric.name] = _round_ms(
                self._stage_elapsed_ms.get(metric.name, 0.0) + metric.elapsed_ms
            )
            if metric.node_id is not None:
                self._node_elapsed_ms[metric.node_id] = _round_ms(
                    self._node_elapsed_ms.get(metric.node_id, 0.0) + metric.elapsed_ms
                )
            if self._rss_start_bytes is None and metric.rss_start_bytes is not None:
                self._rss_start_bytes = metric.rss_start_bytes
            if metric.rss_end_bytes is not None:
                self._rss_end_bytes = metric.rss_end_bytes
            if metric.rss_peak_bytes is not None:
                self._rss_peak_bytes = (
                    metric.rss_peak_bytes
                    if self._rss_peak_bytes is None
                    else max(self._rss_peak_bytes, metric.rss_peak_bytes)
                )
            if len(self._stages) < self._max_stages:
                self._stages.append(metric)

    def record_memory_pressure_event(self, event: ExecutionMemoryPressureEvent) -> None:
        """Record a bounded advisory memory-pressure event."""
        self._validate_memory_pressure_event(event)
        with self._lock:
            self._memory_pressure_event_count += 1
            if len(self._memory_pressure_events) < self._max_memory_pressure_events:
                self._memory_pressure_events.append(event)

    def record_collect(self) -> None:
        """Record one materialisation attempt through a shared collect helper."""
        with self._lock:
            self._n_collects += 1

    def record_checkpoint(self) -> None:
        """Record one cooperative cancellation/memory checkpoint."""
        with self._lock:
            self._n_checkpoints += 1

    @staticmethod
    def _validate_metric(metric: ExecutionStageMetric) -> None:
        for field_name in (
            "rss_start_bytes",
            "rss_end_bytes",
            "rss_peak_bytes",
            "n_collects",
            "n_checkpoints",
        ):
            value = getattr(metric, field_name)
            if value is not None and not isinstance(value, int):
                raise TypeError(f"{field_name} must be an int or None")

    @staticmethod
    def _validate_memory_pressure_event(event: ExecutionMemoryPressureEvent) -> None:
        for field_name in (
            "rss_bytes",
            "rss_limit_bytes",
            "headroom_bytes",
            "headroom_used_bytes",
            "rss_peak_bytes",
            "memory_limit_bytes",
            "memory_baseline_bytes",
            "baseline_rss_bytes",
            "available_ram_bytes",
            "os_reserve_bytes",
            "threshold_percent",
        ):
            value = getattr(event, field_name)
            if value is not None and not isinstance(value, int):
                raise TypeError(f"{field_name} must be an int or None")

    def snapshot(self) -> tuple[ExecutionStageMetric, ...]:
        with self._lock:
            return tuple(self._stages)

    def summary(
        self,
        *,
        operation: str,
        profile: ExecutionProfile,
        job_id: str | None = None,
        status: str | None = None,
        terminal_reason: str | None = None,
        max_stages: int | None = None,
    ) -> ExecutionTraceSummary:
        """Return a bounded summary of retained stages plus full rollups."""
        if max_stages is not None and max_stages < 0:
            raise ValueError("max_stages must be >= 0")
        with self._lock:
            stage_limit = self._max_stages if max_stages is None else max_stages
            retained = tuple(metric.to_summary() for metric in self._stages[:stage_limit])
            rss_delta_bytes = (
                None
                if self._rss_start_bytes is None or self._rss_end_bytes is None
                else self._rss_end_bytes - self._rss_start_bytes
            )
            return ExecutionTraceSummary(
                operation=operation,
                profile=profile,
                job_id=job_id,
                status=status,
                terminal_reason=terminal_reason,
                stages=retained,
                stage_count=self._stage_count,
                total_elapsed_ms=self._total_elapsed_ms,
                node_elapsed_ms=dict(self._node_elapsed_ms),
                stage_elapsed_ms=dict(self._stage_elapsed_ms),
                rss_start_bytes=self._rss_start_bytes,
                rss_end_bytes=self._rss_end_bytes,
                rss_delta_bytes=rss_delta_bytes,
                rss_peak_bytes=self._rss_peak_bytes,
                n_collects=self._n_collects,
                n_checkpoints=self._n_checkpoints,
                memory_pressure_events=tuple(self._memory_pressure_events),
                memory_pressure_event_count=self._memory_pressure_event_count,
            )


@dataclass(slots=True)
class ExecutionCancellationToken:
    """Cooperative cancellation token shared by route jobs and executors."""

    monotonic_clock: Callable[[], float] = time.monotonic
    _event: threading.Event = field(default_factory=threading.Event, init=False)
    _lock: threading.RLock = field(default_factory=threading.RLock, init=False)
    _cancelled_at: float | None = field(default=None, init=False)
    _callbacks: list[Callable[[], None]] = field(default_factory=list, init=False)

    def cancel(self) -> None:
        with self._lock:
            if self._cancelled_at is None:
                self._cancelled_at = self.monotonic_clock()
            self._event.set()
            callbacks, self._callbacks = self._callbacks, []
        for callback in callbacks:
            callback()

    def on_cancel(self, callback: Callable[[], None]) -> None:
        """Run *callback* once when this token is cancelled, or now if it already is.

        Callbacks run outside the token's lock, on the thread that cancels. They
        forward a cancel to work the token cannot poll itself, such as a native
        library call running with the GIL released.
        """
        with self._lock:
            if not self._event.is_set():
                self._callbacks.append(callback)
                return
        callback()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def throw_if_cancelled(self, operation: str, *, job_id: str | None = None) -> None:
        if self.cancelled:
            with self._lock:
                cancelled_at = self._cancelled_at
            latency_ms = (
                None
                if cancelled_at is None
                else max(0.0, (self.monotonic_clock() - cancelled_at) * 1_000)
            )
            raise ExecutionCancelledError(
                operation,
                job_id=job_id,
                cancellation_latency_ms=latency_ms,
            )


def current_rss_bytes() -> int | None:
    """Return current process resident memory in bytes where the OS exposes it."""
    return current_process_rss_bytes()


class ExecutionMemoryBudget:
    """One execution's memory limits and the RSS probe that enforces them.

    It carries the admission decision when there was one, and needs no evidence
    recorder: :meth:`enforce` raises when a sample is over the effective limit,
    and :meth:`pressure_events` reports each advisory threshold the first time a
    sample crosses it.
    """

    __slots__ = (
        "memory_limit_bytes",
        "memory_baseline_bytes",
        "rss_limit_bytes",
        "admission",
        "sampler",
        "_pressure_lock",
        "_pressure_seen",
    )

    def __init__(
        self,
        *,
        memory_limit_bytes: int | None = None,
        memory_baseline_bytes: int | None = None,
        rss_limit_bytes: int | None = None,
        admission: ExecutionAdmission | None = None,
        sampler: Callable[[], int | None] = current_rss_bytes,
    ) -> None:
        self.memory_limit_bytes = memory_limit_bytes
        self.memory_baseline_bytes = memory_baseline_bytes
        self.rss_limit_bytes = rss_limit_bytes
        self.admission = admission
        self.sampler = sampler
        self._pressure_lock = threading.RLock()
        self._pressure_seen: set[int] = set()

    @property
    def effective_rss_limit_bytes(self) -> int | None:
        """The explicit RSS limit, else baseline plus growth, else growth alone."""
        if self.rss_limit_bytes is not None:
            return self.rss_limit_bytes
        if self.memory_limit_bytes is None:
            return None
        if self.memory_baseline_bytes is None:
            return self.memory_limit_bytes
        return self.memory_baseline_bytes + self.memory_limit_bytes

    def payload(self) -> dict[str, object]:
        """The limits and admission as metrics-payload fields."""
        return {
            "memory_limit_bytes": self.memory_limit_bytes,
            "memory_baseline_bytes": self.memory_baseline_bytes,
            "rss_limit_bytes": self.effective_rss_limit_bytes,
            "admission": self.admission.to_dict() if self.admission is not None else None,
        }

    def enforce(self, rss_bytes: int | None, *, operation: str, job_id: str | None) -> None:
        """Raise when a budgeted sample is over the limit, or could not be taken."""
        effective_limit = self.effective_rss_limit_bytes
        if effective_limit is None or (rss_bytes is not None and rss_bytes <= effective_limit):
            return
        if rss_bytes is None:
            reason = "memory_sampler_unavailable"
        elif (
            self.memory_baseline_bytes is not None
            and self.memory_limit_bytes is not None
            and effective_limit < self.memory_baseline_bytes + self.memory_limit_bytes
        ):
            reason = "process_rss_limit_exceeded"
        else:
            reason = "rss_exceeds_memory_limit"
        raise ExecutionMemoryLimitExceededError(
            operation,
            job_id=job_id,
            rss_bytes=rss_bytes,
            limit_bytes=(
                self.memory_limit_bytes if self.memory_limit_bytes is not None else effective_limit
            ),
            baseline_rss_bytes=self.memory_baseline_bytes,
            rss_limit_bytes=effective_limit,
            reason=reason,
        )

    def pressure_events(
        self,
        rss_bytes: int,
        *,
        operation: str,
        profile: ExecutionProfile,
        job_id: str | None,
        stage: str | None,
        node_id: str | None,
        label: str | None,
    ) -> Iterator[ExecutionMemoryPressureEvent]:
        """Yield an event for each threshold *rss_bytes* crosses for the first time."""
        effective_limit = self.effective_rss_limit_bytes
        if effective_limit is None or effective_limit <= 0:
            return
        baseline = self.memory_baseline_bytes or 0
        budget_window = effective_limit - baseline
        if budget_window <= 0:
            return
        headroom_used_bytes = max(0, rss_bytes - baseline)
        admission = self.admission
        for threshold in _MEMORY_PRESSURE_THRESHOLDS:
            threshold_percent = int(threshold * 100)
            if headroom_used_bytes < math.ceil(budget_window * threshold):
                continue
            with self._pressure_lock:
                if threshold_percent in self._pressure_seen:
                    continue
                self._pressure_seen.add(threshold_percent)
            yield ExecutionMemoryPressureEvent(
                operation=operation,
                profile=profile,
                job_id=job_id,
                node_id=node_id,
                stage=stage,
                label=label,
                threshold_ratio=threshold,
                threshold_percent=threshold_percent,
                rss_bytes=rss_bytes,
                rss_limit_bytes=effective_limit,
                headroom_bytes=effective_limit - rss_bytes,
                headroom_used_bytes=headroom_used_bytes,
                rss_peak_bytes=rss_bytes,
                memory_limit_bytes=self.memory_limit_bytes,
                memory_baseline_bytes=self.memory_baseline_bytes,
                baseline_rss_bytes=self.memory_baseline_bytes,
                budget_policy=admission.budget_policy if admission is not None else None,
                config_key=admission.config_key if admission is not None else None,
                available_ram_bytes=(
                    admission.available_ram_bytes if admission is not None else None
                ),
                os_reserve_bytes=admission.os_reserve_bytes if admission is not None else None,
                pressure_ratio=round(headroom_used_bytes / budget_window, 6),
            )


class ExecutionLease:
    """The runtime resources one execution holds, released once with its admission.

    Cleanup callbacks run in reverse registration order, then the admission
    release; each runs once however often :meth:`release` is called.
    """

    __slots__ = ("admission_release", "_lock", "_cleanups", "_cleanups_released", "released")

    def __init__(self, admission_release: Callable[[], None] | None = None) -> None:
        self.admission_release = admission_release
        self._lock = threading.RLock()
        self._cleanups: list[Callable[[], None]] = []
        self._cleanups_released = False
        self.released = False

    def add_cleanup(self, callback: Callable[[], None]) -> None:
        """Retain a runtime resource until this lease is released."""
        with self._lock:
            if self._cleanups_released:
                raise RuntimeError("cannot register a resource on a released execution context")
            self._cleanups.append(callback)

    def release(self, *, primary_error: BaseException | None = None) -> None:
        """Run the cleanups, then the admission release, once.

        Failures become notes on *primary_error* when one is propagating;
        otherwise the first is raised with the rest attached as notes.
        """
        with self._lock:
            callbacks = [] if self._cleanups_released else list(reversed(self._cleanups))
            self._cleanups_released = True
            self._cleanups.clear()
        errors: list[BaseException] = []
        for callback in callbacks:
            try:
                callback()
            except BaseException as exc:
                errors.append(exc)
        with self._lock:
            release = None if self.released else self.admission_release
            self.released = True
            self.admission_release = None
        if release is not None:
            try:
                release()
            except BaseException as exc:
                errors.append(exc)
        if not errors:
            return
        if primary_error is not None:
            for error in errors:
                primary_error.add_note(_cleanup_failure_note(error))
            return
        first_error, *later_errors = errors
        for error in later_errors:
            first_error.add_note(_cleanup_failure_note(error))
        raise first_error


@dataclass(frozen=True, slots=True)
class _EvidenceRecord:
    """A record reported by another process, kept in its payload form."""

    payload: Mapping[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return dict(self.payload)


class ExecutionEvidence:
    """The aggregate efficiency evidence one execution reports.

    Column widths, byte and chunk counts, cache-proof outcomes by closed
    reason, the observed RSS peak, and the first cancellation latency. It keeps
    counts and widths only, never paths, column names, or values, and it feeds
    one terminal estimate/observation pair to estimate calibration.
    """

    __slots__ = (
        "_lock",
        "_column_widths",
        "_bytes_written",
        "_chunk_count",
        "_observed_peak_rss_bytes",
        "_cancellation_latency_ms",
        "_cache_direct_fallbacks",
        "_calibration_recorded",
    )

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._column_widths: dict[str, ExecutionColumnWidths] = {}
        self._bytes_written: int | None = None
        self._chunk_count = 0
        self._observed_peak_rss_bytes: int | None = None
        self._cancellation_latency_ms: float | None = None
        self._cache_direct_fallbacks = 0
        self._calibration_recorded = False

    def record_column_widths(
        self,
        *,
        node_id: str,
        input_width: int | None = None,
        output_width: int | None = None,
        requested_width: int | None = None,
        physically_scanned_width: int | None = None,
    ) -> None:
        """Merge width evidence without collecting a frame solely for metrics."""
        if not isinstance(node_id, str) or not node_id:
            raise ValueError("column-width evidence requires a non-empty node_id")
        widths = {
            "input_width": input_width,
            "output_width": output_width,
            "requested_width": requested_width,
            "physically_scanned_width": physically_scanned_width,
        }
        for name, value in widths.items():
            if value is not None and (
                not isinstance(value, int) or isinstance(value, bool) or value < 0
            ):
                raise ValueError(f"{name} must be a non-negative integer or None")
        with self._lock:
            previous = self._column_widths.get(node_id, ExecutionColumnWidths(node_id=node_id))
            self._column_widths[node_id] = ExecutionColumnWidths(
                node_id,
                **{
                    name: getattr(previous, name) if value is None else value
                    for name, value in widths.items()
                },
            )

    def record_bytes_written(self, byte_count: int) -> None:
        _require_byte_count(byte_count)
        with self._lock:
            self._bytes_written = (self._bytes_written or 0) + byte_count

    def record_chunk(self) -> None:
        with self._lock:
            self._chunk_count += 1

    def record_cache_direct_fallback(self) -> None:
        with self._lock:
            self._cache_direct_fallbacks += 1

    def observe_rss(self, rss_bytes: int) -> None:
        """Raise the observed RSS peak to *rss_bytes* when it is higher."""
        with self._lock:
            peak = self._observed_peak_rss_bytes
            self._observed_peak_rss_bytes = rss_bytes if peak is None else max(peak, rss_bytes)

    def record_cancellation_latency(self, latency_ms: float | None) -> None:
        """Keep the first known latency of a cancellation this execution observed."""
        with self._lock:
            if self._cancellation_latency_ms is None:
                self._cancellation_latency_ms = latency_ms

    def payload(
        self,
        metrics_payload: Mapping[str, object],
        *,
        diagnostic: Any | None,
        memory_baseline_bytes: int | None,
    ) -> dict[str, object]:
        """This evidence as metrics-payload fields, next to the stage rollups."""
        with self._lock:
            widths = tuple(self._column_widths[node_id] for node_id in sorted(self._column_widths))
            observed_peak = self._observed_peak_rss_bytes
            cache_direct_fallbacks = self._cache_direct_fallbacks
            bytes_written = self._bytes_written
            chunk_count, cancellation_latency_ms = (
                self._chunk_count,
                self._cancellation_latency_ms,
            )
        retained_widths = widths[:_MAX_RETAINED_COLUMN_WIDTHS]
        baseline = memory_baseline_bytes
        if baseline is None:
            raw_rss_start = metrics_payload.get("rss_start_bytes")
            baseline = raw_rss_start if isinstance(raw_rss_start, int) else None
        return {
            "streamability": _streamability(diagnostic),
            "streamability_evidence": _streamability_evidence(diagnostic),
            "column_widths": {
                "state": "truncated" if len(widths) > len(retained_widths) else "available",
                "total_count": len(widths),
                "items": [item.to_dict() for item in retained_widths],
            },
            "requested_column_width_total": _width_total(widths, "requested_width"),
            "physically_scanned_column_width_total": _width_total(
                widths, "physically_scanned_width"
            ),
            "cache_direct_fallbacks": cache_direct_fallbacks,
            "bytes_written": bytes_written,
            "estimated_bytes": getattr(diagnostic, "estimated_peak_bytes", None),
            "raw_estimated_bytes": getattr(diagnostic, "raw_estimated_peak_bytes", None),
            "estimate_calibration_factor_basis_points": getattr(
                diagnostic, "estimate_calibration_factor_basis_points", None
            ),
            "estimate_admission_basis": getattr(diagnostic, "estimate_admission_basis", None),
            "checkpoint_count": metrics_payload["n_checkpoints"],
            "chunk_count": chunk_count,
            "observed_peak_rss_bytes": observed_peak,
            "observed_peak_rss_growth_bytes": (
                max(0, observed_peak - baseline)
                if observed_peak is not None and baseline is not None
                else None
            ),
            "cancellation_latency_ms": cancellation_latency_ms,
        }

    def record_estimate_calibration(
        self,
        payload: Mapping[str, object],
        *,
        profile: ExecutionProfile,
        diagnostic: Any | None,
    ) -> None:
        """Consume one terminal, positive estimate/observation pair at most once."""
        status = payload.get("status")
        if (
            not isinstance(status, str)
            or not status
            or status.lower() in _TERMINAL_NON_STATES
            or getattr(getattr(diagnostic, "strategy", None), "value", None)
            != "materialisation-boundary"
        ):
            return
        raw_estimate = payload.get("raw_estimated_bytes")
        observed_growth = payload.get("observed_peak_rss_growth_bytes")
        if (
            not isinstance(raw_estimate, int)
            or isinstance(raw_estimate, bool)
            or raw_estimate <= 0
            or not isinstance(observed_growth, int)
            or isinstance(observed_growth, bool)
            or observed_growth <= 0
        ):
            return
        with self._lock:
            if self._calibration_recorded:
                return
            self._calibration_recorded = True

        from haute._estimate_calibration import observe_materialisation_estimate

        observe_materialisation_estimate(
            profile,
            estimated_bytes=raw_estimate,
            observed_growth_bytes=observed_growth,
        )


_WORKER_RECORD_KEYS = (
    "input_preparation",
    "shared_snapshot_seeds",
    "shared_snapshot_captures",
    "shared_snapshot_capture_skips",
)


class FullTermTally:
    """What one Model Score priced as a full policy term while it scored.

    Scoring fills a missing or empty exposure in its own copy of each frame
    (``haute._model_scorer._full_term_offset``) and records it here, before any
    display projection can drop the column, so a preview can say so.
    """

    __slots__ = ("_lock", "column", "missing", "rows", "empty")

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.column: str | None = None
        self.missing = False
        self.rows = 0
        self.empty = 0

    def record(self, column: str, *, rows: int, empty: int, missing: bool) -> None:
        """Count one scored frame: its rows, those without an exposure, and a missing column."""
        with self._lock:
            self.column = column
            self.missing = self.missing or missing
            self.rows += rows
            self.empty += empty

    def facts(self) -> dict[str, Any] | None:
        """What was recorded, for a snapshot of the node's output to carry; None if nothing."""
        with self._lock:
            if self.column is None:
                return None
            return {
                "column": self.column,
                "rows": self.rows,
                "empty": self.empty,
                "missing": self.missing,
            }

    def notes(self) -> list[str]:
        """The note the node's preview shows, or none when every row had its exposure."""
        with self._lock:
            if self.column is None:
                return []
            if self.missing:
                return [f"Scored as a full policy term: the input has no {self.column!r} column."]
            if not self.empty:
                return []
            return [
                f"{self.empty:,} of the {self.rows:,} rows scored had no {self.column!r} and "
                "were scored as a full policy term."
            ]


class ExecutionProvenance:
    """What one execution prepared, read, captured, wrote, and warned about.

    A spawned worker returns its records (:meth:`worker_evidence`) and its
    supervising parent adopts them (:meth:`adopt`), so a job whose phases run
    in several processes reports all of them.
    """

    __slots__ = (
        "_lock",
        "_records",
        "_warnings",
        "_preview_seed_plan",
        "_write_outcomes",
        "_full_term",
        "_node_addresses",
    )

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._full_term: dict[str, FullTermTally] = {}
        # Every node of the graphs this execution walked, by runtime key: the address the
        # metrics give each key they name. A worker's travels to its parent with its evidence.
        self._node_addresses: dict[str, dict[str, Any]] = {}
        self._records: dict[str, list[Any]] = {key: [] for key in _WORKER_RECORD_KEYS}
        self._warnings: list[dict[str, str | None]] = []
        self._preview_seed_plan: tuple[Any, ...] = ()
        # Separate training and Data Output fields, because the payload is shared
        # by every operation: a preview carries both sets as nulls rather than
        # one set that means different things.
        self._write_outcomes: dict[str, object] = dict.fromkeys(
            (
                "training_write_strategy",
                "training_write_input_slices",
                "training_write_native_reason",
                "training_write_blocking_operator",
                "data_output_write_strategy",
                "data_output_write_input_slices",
                "data_output_write_native_reason",
            )
        )

    def record(self, key: str, record: Any) -> None:
        """Append one record under its metrics-payload key."""
        with self._lock:
            self._records[key].append(record)

    def record_warning(
        self, code: str, *, node_id: str | None = None, reason: str | None = None
    ) -> None:
        """Record one non-fatal condition the execution continued past."""
        with self._lock:
            self._warnings.append({"code": code, "node_id": node_id, "reason": reason})

    @property
    def preview_seed_plan(self) -> tuple[Any, ...]:
        """The snapshot generations a preview's rows were computed from, or none."""
        with self._lock:
            return self._preview_seed_plan

    @preview_seed_plan.setter
    def preview_seed_plan(self, generations: tuple[Any, ...]) -> None:
        with self._lock:
            self._preview_seed_plan = tuple(generations)

    def full_term_tally(self, node_id: str) -> FullTermTally:
        """The tally *node_id*'s scorer records what it priced as a full policy term in."""
        with self._lock:
            return self._full_term.setdefault(node_id, FullTermTally())

    def full_term_facts(self, node_id: str) -> dict[str, Any] | None:
        """What *node_id*'s scorer recorded, for its snapshot to carry; None if nothing."""
        with self._lock:
            tally = self._full_term.get(node_id)
        return None if tally is None else tally.facts()

    def full_term_notes(self) -> dict[str, list[str]]:
        """Each node's full-policy-term note, for the nodes that have one."""
        with self._lock:
            tallies = dict(self._full_term)
        return {node_id: notes for node_id, tally in tallies.items() if (notes := tally.notes())}

    def record_training_write(
        self, outcome: ChunkedWrite, *, native_reason: str | None = None
    ) -> None:
        """Record the outcome of one training frame write.

        ``native_reason`` is the caller's own reason for a write that could not
        take a recipe — a row-limit sample, or a recipe that did not match the
        frame. It is kept only when the write actually came back native: a
        sampled frame may still slice on its own, and a reason for a strategy
        that did not happen would be a false statement in the evidence.
        """
        native = outcome.strategy == "native"
        with self._lock:
            self._write_outcomes.update(
                training_write_strategy=outcome.strategy,
                training_write_input_slices=outcome.input_slices,
                training_write_native_reason=(
                    (native_reason or outcome.native_reason) if native else None
                ),
                training_write_blocking_operator=outcome.blocking_operator,
            )

    def record_data_output_write(
        self, *, strategy: str, native_reason: str | None = None, input_slices: int | None = None
    ) -> None:
        """Record how one Data Output's file was written, and why."""
        with self._lock:
            self._write_outcomes.update(
                data_output_write_strategy=strategy,
                data_output_write_input_slices=input_slices,
                data_output_write_native_reason=native_reason if strategy == "native" else None,
            )

    def record_node_addresses(self, flat: Any) -> None:
        """Address every node of *flat*, a flattened graph this execution walks, so the
        metrics can address any key they name (specs/server-api/low-level.md, "Node
        addresses"). Never raises: a node it cannot address is left out."""
        from haute._node_addresses import address_entry, expansion_of

        keys = [*getattr(flat, "node_map", {}), *expansion_of(flat).occurrences]
        entries: dict[str, dict[str, Any]] = {}
        for key in keys:
            try:
                entries[key] = address_entry(flat, key).model_dump(mode="json")
            except ValueError:
                continue
        with self._lock:
            for key, entry in entries.items():
                self._node_addresses.setdefault(key, entry)

    def node_name(self, key: str, default: str | None = None) -> str:
        """How a message names the node this execution runs under *key*: its label, and a
        submodel child's with its occurrence's (``haute._node_addresses.display_name``).
        A key the execution did not walk is named *default*, or as it is. Never raises."""
        from haute._node_addresses import display_name

        with self._lock:
            entry = self._node_addresses.get(key)
            occurrence_id = entry.get("occurrence") if entry is not None else None
            occurrence = self._node_addresses.get(occurrence_id) if occurrence_id else None
        label = entry.get("label") if entry is not None else None
        if not isinstance(label, str):
            return key if default is None else default
        if not isinstance(occurrence_id, str):
            return display_name(label, None)
        occurrence_label = occurrence.get("label") if occurrence is not None else None
        return display_name(
            label, occurrence_label if isinstance(occurrence_label, str) else occurrence_id
        )

    def addresses_for(self, payload: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
        """The address of every key *payload*, a metrics payload, names that this execution
        walked, and of each named child's occurrence: a reader without the graph (a job's
        status after a reload) names a child with its occurrence's label from it. Never
        raises: the metrics are reported on failure paths too."""
        from haute._execution_schemas import ExecutionMetricsPayload
        from haute._node_addresses import named_keys

        try:
            named = named_keys(ExecutionMetricsPayload, payload)
        except Exception:  # a diagnostic must never hide the run's own error
            return {}
        with self._lock:
            addresses = {
                key: dict(self._node_addresses[key]) for key in named if key in self._node_addresses
            }
            occurrences = [entry.get("occurrence") for entry in addresses.values()]
            while occurrences:
                occurrence = occurrences.pop()
                if not isinstance(occurrence, str) or occurrence in addresses:
                    continue
                entry = self._node_addresses.get(occurrence)
                if entry is not None:
                    addresses[occurrence] = dict(entry)
                    # A nested occurrence is a child of the occurrence holding it.
                    occurrences.append(entry.get("occurrence"))
        return dict(sorted(addresses.items()))

    def worker_evidence(self) -> dict[str, Any]:
        """The records a worker returns to its parent, under their payload keys, and the
        addresses of the nodes it walked."""
        with self._lock:
            evidence: dict[str, Any] = {
                key: [dict(record.to_dict()) for record in self._records[key]]
                for key in _WORKER_RECORD_KEYS
            }
            evidence["warnings"] = [dict(warning) for warning in self._warnings]
            evidence["node_addresses"] = {
                key: dict(entry) for key, entry in self._node_addresses.items()
            }
            return evidence

    def adopt(self, evidence: Mapping[str, Any]) -> None:
        """Report a worker's evidence, or its whole metrics payload, as this execution's own."""
        with self._lock:
            addresses = evidence.get("node_addresses")
            if isinstance(addresses, Mapping):
                for key, entry in addresses.items():
                    if isinstance(key, str) and isinstance(entry, Mapping):
                        self._node_addresses.setdefault(key, dict(entry))
            for key in _WORKER_RECORD_KEYS:
                self._records[key].extend(
                    _EvidenceRecord(dict(payload)) for payload in evidence.get(key, ())
                )
            self._warnings.extend(
                {
                    "code": warning.get("code"),
                    "node_id": warning.get("node_id"),
                    "reason": warning.get("reason"),
                }
                for warning in evidence.get("warnings", ())
            )

    def with_worker_metrics(self, worker_metrics: Mapping[str, Any]) -> dict[str, Any]:
        """Adopt a worker's metrics evidence and return them carrying all of it.

        A job whose phases run in separate processes persists the metrics of
        the process that reported last. Their evidence lists are replaced by
        this execution's accumulated evidence, so what the parent and every
        earlier worker prepared, read, wrote, and warned about is not lost.
        """
        self.adopt(worker_metrics)
        merged = {**worker_metrics, **self.worker_evidence()}
        merged["node_addresses"] = self.addresses_for(merged)
        return merged

    def payload(self) -> dict[str, object]:
        """The write outcomes, records, and warnings as metrics-payload fields."""
        with self._lock:
            return {
                **self._write_outcomes,
                **{
                    key: [record.to_dict() for record in self._records[key]]
                    for key in _WORKER_RECORD_KEYS
                },
                "warnings": [dict(warning) for warning in self._warnings],
            }


class ExecutionTelemetry:
    """Opt-in terminal telemetry: at most one event per terminal status and reason.

    A failure to assemble or deliver the event is logged and never changes the
    execution's outcome.
    """

    __slots__ = ("enabled", "sink", "_lock", "_emitted")

    def __init__(
        self,
        *,
        enabled: bool | None = None,
        sink: Callable[[ExecutionTelemetryEvent], None] | None = None,
    ) -> None:
        """``enabled=None`` follows the process's ``HAUTE_EXECUTION_TELEMETRY`` setting."""
        self.enabled = _execution_telemetry_enabled() if enabled is None else enabled
        self.sink = sink
        self._lock = threading.RLock()
        self._emitted: set[tuple[str, str | None]] = set()

    def emit_terminal(self, payload: Mapping[str, object]) -> None:
        if not self.enabled:
            return
        status = payload.get("status")
        if not isinstance(status, str) or not status or status.lower() in _TERMINAL_NON_STATES:
            return
        raw_reason = payload.get("terminal_reason")
        emission_key = (status, raw_reason if isinstance(raw_reason, str) else None)
        with self._lock:
            if emission_key in self._emitted:
                return
            self._emitted.add(emission_key)

        try:
            event = ExecutionTelemetryEvent(
                schema_version=EXECUTION_TELEMETRY_SCHEMA_VERSION,
                event="execution_terminal",
                attributes=_terminal_telemetry_attributes(payload),
            )
            sink = self.sink
            if sink is None:
                logger.info(
                    event.event,
                    schema_version=event.schema_version,
                    **dict(event.attributes),
                )
            else:
                sink(event)
        except Exception as exc:
            logger.warning(
                "execution_telemetry_sink_failed",
                error_type=type(exc).__name__,
            )


class _OpenStages(threading.local):
    """The stages open on one thread, innermost last, with their running totals."""

    def __init__(self) -> None:
        self.stack: list[_ActiveStage] = []

    @property
    def innermost(self) -> _ActiveStage | None:
        return self.stack[-1] if self.stack else None

    def push(self, stage: _ActiveStage) -> None:
        self.stack.append(stage)

    def pop(self, stage: _ActiveStage) -> None:
        if not self.stack or self.stack[-1] is not stage:
            raise RuntimeError("execution stage stack is unbalanced")
        self.stack.pop()

    def observe_rss(self, rss_bytes: int) -> None:
        for stage in self.stack:
            peak = stage.rss_peak_bytes
            stage.rss_peak_bytes = rss_bytes if peak is None else max(peak, rss_bytes)

    def record_collect(self) -> None:
        for stage in self.stack:
            stage.n_collects += 1

    def record_checkpoint(self) -> None:
        for stage in self.stack:
            stage.n_checkpoints += 1


class ExecutionContext:
    """Shared per-run execution controls, composed from separate parts.

    Every execution surface takes one context. It keeps the execution's
    identity and strategy, and delegates to the parts that do the work: the
    cancellation token, the memory ``budget``, the ``lease`` on runtime
    resources, the stage ``metrics``, ``evidence``, ``provenance``, and
    ``telemetry``.
    """

    __slots__ = (
        "operation",
        "profile",
        "job_id",
        "projection_plan",
        "cancellation_token",
        "memory_pressure_callback",
        "step_progress",  # where a preview walk reports its step progress, if anyone listens
        "budget",
        "lease",
        "metrics",
        "evidence",
        "provenance",
        "telemetry",
        "_open_stages",
        "__weakref__",
    )

    def __init__(
        self,
        operation: str,
        profile: ExecutionProfile,
        job_id: str | None = None,
        *,
        cancellation_token: ExecutionCancellationToken | None = None,
        memory_limit_bytes: int | None = None,
        memory_baseline_bytes: int | None = None,
        rss_limit_bytes: int | None = None,
        admission: ExecutionAdmission | None = None,
        projection_plan: Any | None = None,
        metrics: ExecutionMetricsRecorder | None = None,
        memory_sampler: Callable[[], int | None] = current_rss_bytes,
        memory_pressure_callback: Callable[[ExecutionMemoryPressureEvent], None] | None = None,
        admission_release: Callable[[], None] | None = None,
        telemetry_enabled: bool | None = None,
        telemetry_sink: Callable[[ExecutionTelemetryEvent], None] | None = None,
    ) -> None:
        self.operation = operation
        self.profile = profile
        self.job_id = job_id
        self.projection_plan = projection_plan
        self.cancellation_token = cancellation_token or ExecutionCancellationToken()
        self.memory_pressure_callback = memory_pressure_callback
        self.step_progress: StepProgressReporter | None = None
        self.budget = ExecutionMemoryBudget(
            memory_limit_bytes=memory_limit_bytes,
            memory_baseline_bytes=memory_baseline_bytes,
            rss_limit_bytes=rss_limit_bytes,
            admission=admission,
            sampler=memory_sampler,
        )
        self.lease = ExecutionLease(admission_release)
        self.metrics = ExecutionMetricsRecorder() if metrics is None else metrics
        self.evidence = ExecutionEvidence()
        self.provenance = ExecutionProvenance()
        self.telemetry = ExecutionTelemetry(enabled=telemetry_enabled, sink=telemetry_sink)
        self._open_stages = _OpenStages()

    @property
    def in_memory(self) -> bool:
        """Whether its admission keeps its frames in memory; a context never admitted does not."""
        admission = self.budget.admission
        return admission is not None and admission.in_memory

    @property
    def memory_limit_bytes(self) -> int | None:
        return self.budget.memory_limit_bytes

    @property
    def rss_limit_bytes(self) -> int | None:
        return self.budget.rss_limit_bytes

    @property
    def admission(self) -> ExecutionAdmission | None:
        return self.budget.admission

    @property
    def memory_sampler(self) -> Callable[[], int | None]:
        return self.budget.sampler

    @memory_sampler.setter
    def memory_sampler(self, sampler: Callable[[], int | None]) -> None:
        self.budget.sampler = sampler

    def cancel(self) -> None:
        self.cancellation_token.cancel()

    def add_cleanup(self, callback: Callable[[], None]) -> None:
        """Retain a runtime resource until this execution context is released."""
        self.lease.add_cleanup(callback)

    def release_admission(self, *, preserve_primary_error: bool = False) -> None:
        """Release resources, optionally preserving an exception propagating through ``finally``."""
        self.lease.release(primary_error=sys.exception() if preserve_primary_error else None)

    def checkpoint(self, *, label: str, node_id: str | None = None) -> None:
        self._throw_if_cancelled()
        self.metrics.record_checkpoint()
        self._open_stages.record_checkpoint()
        rss_bytes = (
            self.budget.sampler()
            if self.budget.effective_rss_limit_bytes is not None or self._open_stages.stack
            else None
        )
        self._observe_rss(rss_bytes, label=label, node_id=node_id)
        self._enforce(rss_bytes)

    def remaining_memory_bytes(self) -> int | None:
        """Return current RSS headroom after enforcing this context's limit."""
        effective_limit = self.budget.effective_rss_limit_bytes
        if effective_limit is None:
            return None
        sampled = self.budget.sampler()
        self._observe_rss(sampled)
        self._enforce(sampled)
        assert sampled is not None
        return max(0, effective_limit - sampled)

    def stage(
        self, name: str, *, node_id: str | None = None
    ) -> contextlib.AbstractContextManager[None]:
        """Time a block with RSS sampled and the budget checked at both ends."""
        return _TimedStage(self, _ActiveStage(name=name, node_id=node_id))

    def record_collect(self) -> None:
        """Record a Polars materialisation against active execution stages."""
        self.metrics.record_collect()
        self._open_stages.record_collect()

    # Recording calls go to the part that owns the record.

    def record_column_widths(
        self,
        *,
        node_id: str,
        input_width: int | None = None,
        output_width: int | None = None,
        requested_width: int | None = None,
        physically_scanned_width: int | None = None,
    ) -> None:
        self.evidence.record_column_widths(
            node_id=node_id,
            input_width=input_width,
            output_width=output_width,
            requested_width=requested_width,
            physically_scanned_width=physically_scanned_width,
        )

    def record_bytes_written(self, byte_count: int) -> None:
        self.evidence.record_bytes_written(byte_count)

    def record_chunk(self) -> None:
        self.evidence.record_chunk()

    def record_cache_direct_fallback(self) -> None:
        self.evidence.record_cache_direct_fallback()

    def record_input_preparation(self, record: Any) -> None:
        self.provenance.record("input_preparation", record)

    def record_shared_snapshot_seed(self, record: Any) -> None:
        self.provenance.record("shared_snapshot_seeds", record)

    def record_shared_snapshot_capture(self, record: Any) -> None:
        self.provenance.record("shared_snapshot_captures", record)

    def record_shared_snapshot_capture_skip(self, record: Any) -> None:
        self.provenance.record("shared_snapshot_capture_skips", record)

    def record_preview_seed_plan(self, generations: tuple[Any, ...]) -> None:
        self.provenance.preview_seed_plan = generations

    @property
    def preview_seed_plan(self) -> tuple[Any, ...]:
        return self.provenance.preview_seed_plan

    def record_training_write(
        self, outcome: ChunkedWrite, *, native_reason: str | None = None
    ) -> None:
        self.provenance.record_training_write(outcome, native_reason=native_reason)

    def record_data_output_write(
        self, *, strategy: str, native_reason: str | None = None, input_slices: int | None = None
    ) -> None:
        self.provenance.record_data_output_write(
            strategy=strategy, native_reason=native_reason, input_slices=input_slices
        )

    def record_execution_warning(
        self, code: str, *, node_id: str | None = None, reason: str | None = None
    ) -> None:
        self.provenance.record_warning(code, node_id=node_id, reason=reason)

    def worker_evidence(self) -> dict[str, list[dict[str, Any]]]:
        return self.provenance.worker_evidence()

    def adopt_worker_evidence(self, evidence: Mapping[str, Any]) -> None:
        self.provenance.adopt(evidence)

    def metrics_with_worker_evidence(self, worker_metrics: Mapping[str, Any]) -> dict[str, Any]:
        return self.provenance.with_worker_metrics(worker_metrics)

    def metrics_summary(
        self,
        *,
        status: str | None = None,
        terminal_reason: str | None = None,
        max_stages: int | None = None,
    ) -> ExecutionTraceSummary:
        return self.metrics.summary(
            operation=self.operation,
            profile=self.profile,
            job_id=self.job_id,
            status=status,
            terminal_reason=terminal_reason,
            max_stages=max_stages,
        )

    def metrics_payload(
        self,
        *,
        status: str | None = None,
        terminal_reason: str | None = None,
        max_stages: int | None = None,
    ) -> dict[str, object]:
        payload = self.metrics_summary(
            status=status,
            terminal_reason=terminal_reason,
            max_stages=max_stages,
        ).to_dict()
        payload.update(self.budget.payload())
        payload.update(self.provenance.payload())
        diagnostic = getattr(self.projection_plan, "diagnostic", None)
        payload["execution_strategy"] = (
            diagnostic.to_dict()
            if diagnostic is not None and hasattr(diagnostic, "to_dict")
            else None
        )
        payload.update(
            self.evidence.payload(
                payload,
                diagnostic=diagnostic,
                memory_baseline_bytes=self.budget.memory_baseline_bytes,
            )
        )
        self.evidence.record_estimate_calibration(
            payload, profile=self.profile, diagnostic=diagnostic
        )
        # The payload addresses every node it names, so whatever answer carries it does.
        payload["node_addresses"] = self.provenance.addresses_for(payload)
        self.telemetry.emit_terminal(payload)
        return payload

    def _throw_if_cancelled(self) -> None:
        try:
            self.cancellation_token.throw_if_cancelled(self.operation, job_id=self.job_id)
        except ExecutionCancelledError as exc:
            self.evidence.record_cancellation_latency(exc.cancellation_latency_ms)
            raise

    def _enforce(self, rss_bytes: int | None) -> None:
        self.budget.enforce(rss_bytes, operation=self.operation, job_id=self.job_id)

    def _observe_rss(
        self,
        rss_bytes: int | None,
        *,
        label: str | None = None,
        stage: str | None = None,
        node_id: str | None = None,
    ) -> None:
        if rss_bytes is None:
            return
        self.evidence.observe_rss(rss_bytes)
        self._open_stages.observe_rss(rss_bytes)
        innermost = self._open_stages.innermost
        for event in self.budget.pressure_events(
            rss_bytes,
            operation=self.operation,
            profile=self.profile,
            job_id=self.job_id,
            stage=stage if stage is not None else innermost.name if innermost else None,
            node_id=node_id if node_id is not None else innermost.node_id if innermost else None,
            label=label,
        ):
            self.metrics.record_memory_pressure_event(event)
            if self.memory_pressure_callback is not None:
                self.memory_pressure_callback(event)


class _TimedStage:
    """One :meth:`ExecutionContext.stage` block.

    Entry checks cancellation and the budget before the block runs, and makes
    the context current. Exit samples RSS, closes the stage, restores the
    previous context, and records the stage's metric, collecting every
    failure so that none hides another: they become notes on an exception the
    block raised, or else the first is raised with the rest as notes.
    """

    __slots__ = ("_context", "_stage", "_t0", "_rss_start", "_token")

    def __init__(self, context: ExecutionContext, stage: _ActiveStage) -> None:
        self._context = context
        self._stage = stage

    def __enter__(self) -> None:
        context, stage = self._context, self._stage
        self._t0 = time.perf_counter()
        context._throw_if_cancelled()
        self._rss_start = stage.rss_peak_bytes = context.budget.sampler()
        context._observe_rss(self._rss_start, stage=stage.name, node_id=stage.node_id)
        try:
            context._enforce(self._rss_start)
        except ExecutionMemoryLimitExceededError:
            self._record(rss_end=self._rss_start)
            raise
        context._open_stages.push(stage)
        self._token = _CURRENT_EXECUTION_CONTEXT.set(context)

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        primary_error: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        context, stage = self._context, self._stage
        rss_end = stage.rss_peak_bytes
        errors: list[BaseException] = []
        try:
            rss_end = context.budget.sampler()
            context._observe_rss(rss_end, stage=stage.name, node_id=stage.node_id)
        except BaseException as exc:
            errors.append(exc)
        for finish in (
            lambda: context._open_stages.pop(stage),
            lambda: _CURRENT_EXECUTION_CONTEXT.reset(self._token),
            lambda: self._record(rss_end=rss_end),
        ):
            try:
                finish()
            except BaseException as exc:
                errors.append(exc)
        if primary_error is None and not errors:
            context._enforce(rss_end)
        if not errors:
            return
        notes = [f"Execution stage finalization failed: {type(e).__name__}: {e}" for e in errors]
        if primary_error is not None:
            primary_error.add_note("\n".join(notes))
            return
        for note in notes[1:]:
            errors[0].add_note(note)
        raise errors[0]

    def _record(self, *, rss_end: int | None) -> None:
        context, stage = self._context, self._stage
        context.metrics.record(
            ExecutionStageMetric(
                name=stage.name,
                elapsed_ms=round((time.perf_counter() - self._t0) * 1000, 3),
                operation=context.operation,
                profile=context.profile,
                node_id=stage.node_id,
                job_id=context.job_id,
                rss_start_bytes=self._rss_start,
                rss_end_bytes=rss_end,
                rss_peak_bytes=stage.rss_peak_bytes,
                n_collects=stage.n_collects,
                n_checkpoints=stage.n_checkpoints,
            )
        )


def current_execution_context() -> ExecutionContext | None:
    return _CURRENT_EXECUTION_CONTEXT.get()


@contextlib.contextmanager
def reading_for(context: ExecutionContext) -> Iterator[None]:
    """Make the inputs read inside the block *context*'s, for work that runs for an execution
    without being a stage of it (a walk given an execution, a trace): a read's snapshot lease
    is released with *context*, not left to the garbage collector. It sets nothing else an
    execution reads: no stage opens, so no budget is checked and nothing is recorded."""
    token = _READING_FOR.set(context)
    try:
        yield
    finally:
        _READING_FOR.reset(token)


def reading_execution() -> ExecutionContext | None:
    """The execution an input read now belongs to: the running stage's, else the one
    :func:`reading_for` names, else ``None`` for a read outside any execution."""
    return current_execution_context() or _READING_FOR.get()


@contextlib.contextmanager
def naming_nodes_from(flat: Any) -> Iterator[None]:
    """Name nodes from *flat*, the flattened graph a walk or its planning runs, in the
    messages raised inside the block (:func:`execution_node_name`). A walk is not always a
    stage of its execution (a trace's is not, nor a preview's planning), so it names its
    nodes from its own graph. It sets nothing else an execution reads."""
    token = _NAMING_GRAPH.set(flat)
    try:
        yield
    finally:
        _NAMING_GRAPH.reset(token)


def current_node_namer() -> Callable[[str], str] | None:
    """How a message raised now names a node by key (:func:`execution_node_name`), or
    ``None`` when no walk or execution is running to name it."""
    if _NAMING_GRAPH.get() is None and current_execution_context() is None:
        return None
    return execution_node_name


def execution_node_name(
    key: str, default: str | None = None, *, context: ExecutionContext | None = None
) -> str:
    """How a message names the node under *key*, for code that has no flat graph to name it
    from (``haute._node_addresses.node_display_name``): through *context*, else the graph
    the running walk names its nodes from (:func:`naming_nodes_from`), else the current
    execution (:meth:`ExecutionProvenance.node_name`). A key none of them holds is named
    *default*, or as it is. Never raises."""
    if context is None:
        flat = _NAMING_GRAPH.get()
        if flat is not None:
            from haute._node_addresses import address_entry, node_display_name

            try:
                address_entry(flat, key)
            except ValueError:
                pass
            else:
                return node_display_name(flat, key)
        context = current_execution_context()
    if context is None:
        return key if default is None else default
    return context.provenance.node_name(key, default)


def _cleanup_failure_note(error: BaseException) -> str:
    return f"Execution cleanup failed: {type(error).__name__}: {error}"


def _require_byte_count(byte_count: int) -> None:
    if not isinstance(byte_count, int) or isinstance(byte_count, bool) or byte_count < 0:
        raise ValueError("supported byte counters must be non-negative integers")


def _streamability(diagnostic: Any | None) -> str | None:
    strategy = getattr(diagnostic, "strategy", None)
    strategy_value = getattr(strategy, "value", strategy)
    if strategy_value in _STREAMING_STRATEGIES:
        return "streaming"
    if strategy_value in _MATERIALISING_STRATEGIES:
        return "materialising"
    return None


def _streamability_evidence(diagnostic: Any | None) -> dict[str, object]:
    evidence: list[str] = []
    reason_code = getattr(diagnostic, "reason_code", None)
    if isinstance(reason_code, str) and reason_code:
        evidence.append(reason_code)
    boundaries = getattr(getattr(diagnostic, "boundaries", None), "items", ())
    evidence.extend(
        str(item["boundary_kind"])
        for item in boundaries
        if isinstance(item, Mapping) and "boundary_kind" in item
    )
    canonical_evidence = tuple(sorted(set(evidence)))
    retained_evidence = canonical_evidence[:_MAX_STREAMABILITY_EVIDENCE]
    state = (
        "unavailable"
        if diagnostic is None
        else "truncated"
        if len(canonical_evidence) > len(retained_evidence)
        else "available"
    )
    return {
        "state": state,
        "total_count": None if state == "unavailable" else len(canonical_evidence),
        "items": list(retained_evidence),
    }


def _width_total(widths: tuple[ExecutionColumnWidths, ...], name: str) -> int | None:
    """Sum one width over every node, or ``None`` unless every node reported it."""
    values = [getattr(item, name) for item in widths]
    if not values or any(value is None for value in values):
        return None
    return sum(cast(list[int], values))


def _terminal_telemetry_attributes(
    payload: Mapping[str, object],
) -> dict[str, str | int | float | bool | None]:
    strategy = payload.get("execution_strategy")
    strategy_payload = strategy if isinstance(strategy, Mapping) else {}
    admission = payload.get("admission")
    admission_payload = admission if isinstance(admission, Mapping) else {}
    widths = payload.get("column_widths")
    widths_payload = widths if isinstance(widths, Mapping) else {}
    raw_attributes: dict[str, object] = {
        "profile": payload.get("profile"),
        "status": payload.get("status"),
        "total_elapsed_ms": payload.get("total_elapsed_ms"),
        "rss_start_bytes": payload.get("rss_start_bytes"),
        "rss_end_bytes": payload.get("rss_end_bytes"),
        "rss_delta_bytes": payload.get("rss_delta_bytes"),
        "rss_peak_bytes": payload.get("rss_peak_bytes"),
        "n_collects": payload.get("n_collects"),
        "n_checkpoints": payload.get("n_checkpoints"),
        "checkpoint_count": payload.get("checkpoint_count"),
        "chunk_count": payload.get("chunk_count"),
        "bytes_written": payload.get("bytes_written"),
        "estimated_bytes": payload.get("estimated_bytes"),
        "raw_estimated_bytes": payload.get("raw_estimated_bytes"),
        "observed_peak_rss_bytes": payload.get("observed_peak_rss_bytes"),
        "observed_peak_rss_growth_bytes": payload.get("observed_peak_rss_growth_bytes"),
        "estimate_calibration_factor_basis_points": payload.get(
            "estimate_calibration_factor_basis_points"
        ),
        "estimate_admission_basis": payload.get("estimate_admission_basis"),
        "cancellation_latency_ms": payload.get("cancellation_latency_ms"),
        "stage_count": payload.get("stage_count"),
        "stages_truncated": payload.get("stages_truncated"),
        "memory_pressure_event_count": payload.get("memory_pressure_event_count"),
        "memory_pressure_events_truncated": payload.get("memory_pressure_events_truncated"),
        "streamability": payload.get("streamability"),
        "strategy_status": strategy_payload.get("status"),
        "strategy": strategy_payload.get("strategy"),
        "boundedness": strategy_payload.get("boundedness"),
        "strategy_reason_code": strategy_payload.get("reason_code"),
        "admission_admitted": admission_payload.get("admitted"),
        "admission_budget_policy": admission_payload.get("budget_policy"),
        "admission_headroom_bytes": admission_payload.get("headroom_bytes"),
        "memory_limit_bytes": payload.get("memory_limit_bytes"),
        "rss_limit_bytes": payload.get("rss_limit_bytes"),
        "column_widths_state": widths_payload.get("state"),
        "requested_column_width_total": payload.get("requested_column_width_total"),
        "physically_scanned_column_width_total": payload.get(
            "physically_scanned_column_width_total"
        ),
        "cache_direct_fallbacks": payload.get("cache_direct_fallbacks"),
    }
    return _bounded_telemetry_attributes(raw_attributes)


def _round_ms(value: float) -> float:
    return round(value, 3)
