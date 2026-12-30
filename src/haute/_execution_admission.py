"""Profile-aware execution admission and budget construction."""

from __future__ import annotations

import os
import threading
import time
import weakref
from collections.abc import Callable, Collection
from dataclasses import dataclass
from itertools import count
from typing import NamedTuple

from haute import _host_memory
from haute._env import optional_int_env
from haute._execution_context import (
    ExecutionAdmission,
    ExecutionCancellationToken,
    ExecutionContext,
    ExecutionProfile,
    current_rss_bytes,
)
from haute._pipeline_settings import (
    PipelineSettings,
    project_pipeline_settings,
    project_preview_in_memory,
)

_MIB = 1024 * 1024
_GIB = 1024 * _MIB
_MEMORY_POLICY_ENV = "HAUTE_EXECUTION_MEMORY_POLICY"
_ADAPTIVE_MEMORY_POLICY_NAME = "local_adaptive"
_FIXED_MEMORY_POLICY_NAME = "fixed"
_STRICT_SERVER_MEMORY_POLICY_NAME = "strict_server"
_DEFAULT_OS_RESERVE_BYTES = 2 * _GIB

_DEFAULT_MEMORY_LIMIT_BYTES: dict[ExecutionProfile, int] = {
    ExecutionProfile.PREVIEW_EAGER: 4 * 1024 * _MIB,
    ExecutionProfile.LAZY_SINK: 4 * 1024 * _MIB,
    ExecutionProfile.TRAINING_PREP: 4 * 1024 * _MIB,
    ExecutionProfile.OPTIMISER_SETUP: 4 * 1024 * _MIB,
    ExecutionProfile.OPTIMISER_SOLVE: 4 * 1024 * _MIB,
    ExecutionProfile.EXPLORE_ANALYSIS: 4 * 1024 * _MIB,
    ExecutionProfile.DEPLOY_LIVE: 1024 * _MIB,
    ExecutionProfile.DEPLOY_BATCH: 4 * 1024 * _MIB,
    ExecutionProfile.NODE_SNAPSHOT: 4 * 1024 * _MIB,
}


@dataclass(frozen=True, slots=True)
class _AdaptiveMemoryPolicy:
    available_ram_basis_points: int
    floor_bytes: int
    ceiling_bytes: int | None = None


_ADAPTIVE_MEMORY_POLICY: dict[ExecutionProfile, _AdaptiveMemoryPolicy] = {
    # One budget for every preview: what a preview that captures a join needs,
    # so no preview is admitted with less (the pipeline settings can set it).
    ExecutionProfile.PREVIEW_EAGER: _AdaptiveMemoryPolicy(
        available_ram_basis_points=7_000,
        floor_bytes=4 * 1024 * _MIB,
    ),
    ExecutionProfile.LAZY_SINK: _AdaptiveMemoryPolicy(
        available_ram_basis_points=7_000,
        floor_bytes=4 * 1024 * _MIB,
    ),
    ExecutionProfile.TRAINING_PREP: _AdaptiveMemoryPolicy(
        available_ram_basis_points=7_500,
        floor_bytes=4 * 1024 * _MIB,
    ),
    ExecutionProfile.OPTIMISER_SETUP: _AdaptiveMemoryPolicy(
        available_ram_basis_points=7_500,
        floor_bytes=4 * 1024 * _MIB,
    ),
    # The optimiser's solver session runs under a native cap that kills only
    # itself, so it may take everything above the OS reserve (OPT-W01).
    ExecutionProfile.OPTIMISER_SOLVE: _AdaptiveMemoryPolicy(
        available_ram_basis_points=10_000,
        floor_bytes=4 * 1024 * _MIB,
    ),
    ExecutionProfile.EXPLORE_ANALYSIS: _AdaptiveMemoryPolicy(
        available_ram_basis_points=7_000,
        floor_bytes=4 * 1024 * _MIB,
    ),
    ExecutionProfile.DEPLOY_LIVE: _AdaptiveMemoryPolicy(
        available_ram_basis_points=2_500,
        floor_bytes=1024 * _MIB,
        ceiling_bytes=2 * 1024 * _MIB,
    ),
    ExecutionProfile.DEPLOY_BATCH: _AdaptiveMemoryPolicy(
        available_ram_basis_points=7_000,
        floor_bytes=4 * 1024 * _MIB,
    ),
    ExecutionProfile.NODE_SNAPSHOT: _AdaptiveMemoryPolicy(
        available_ram_basis_points=7_000,
        floor_bytes=4 * 1024 * _MIB,
    ),
}

_ADAPTIVE_LOCAL_PROFILES = frozenset(
    {
        ExecutionProfile.PREVIEW_EAGER,
        ExecutionProfile.LAZY_SINK,
        ExecutionProfile.TRAINING_PREP,
        ExecutionProfile.OPTIMISER_SETUP,
        ExecutionProfile.OPTIMISER_SOLVE,
        ExecutionProfile.EXPLORE_ANALYSIS,
        ExecutionProfile.DEPLOY_BATCH,
        ExecutionProfile.NODE_SNAPSHOT,
    }
)

# Previews are sized only by the pipeline settings; every other profile here.
_PROFILE_MEMORY_ENV: dict[ExecutionProfile, tuple[str, str]] = {
    ExecutionProfile.LAZY_SINK: (
        "HAUTE_SINK_MEMORY_LIMIT_BYTES",
        "HAUTE_SINK_MEMORY_LIMIT_MB",
    ),
    ExecutionProfile.TRAINING_PREP: (
        "HAUTE_TRAINING_MEMORY_LIMIT_BYTES",
        "HAUTE_TRAINING_MEMORY_LIMIT_MB",
    ),
    ExecutionProfile.OPTIMISER_SETUP: (
        "HAUTE_OPTIMISER_MEMORY_LIMIT_BYTES",
        "HAUTE_OPTIMISER_MEMORY_LIMIT_MB",
    ),
    ExecutionProfile.OPTIMISER_SOLVE: (
        "HAUTE_OPTIMISER_SOLVE_MEMORY_LIMIT_BYTES",
        "HAUTE_OPTIMISER_SOLVE_MEMORY_LIMIT_MB",
    ),
    ExecutionProfile.EXPLORE_ANALYSIS: (
        "HAUTE_EXPLORE_MEMORY_LIMIT_BYTES",
        "HAUTE_EXPLORE_MEMORY_LIMIT_MB",
    ),
    ExecutionProfile.DEPLOY_LIVE: (
        "HAUTE_DEPLOY_LIVE_MEMORY_LIMIT_BYTES",
        "HAUTE_DEPLOY_LIVE_MEMORY_LIMIT_MB",
    ),
    ExecutionProfile.DEPLOY_BATCH: (
        "HAUTE_DEPLOY_BATCH_MEMORY_LIMIT_BYTES",
        "HAUTE_DEPLOY_BATCH_MEMORY_LIMIT_MB",
    ),
    ExecutionProfile.NODE_SNAPSHOT: (
        "HAUTE_NODE_SNAPSHOT_MEMORY_LIMIT_BYTES",
        "HAUTE_NODE_SNAPSHOT_MEMORY_LIMIT_MB",
    ),
}

_GLOBAL_MEMORY_ENV = (
    "HAUTE_EXECUTION_MEMORY_LIMIT_BYTES",
    "HAUTE_EXECUTION_MEMORY_LIMIT_MB",
)

_PROFILE_PROCESS_RSS_ENV: dict[ExecutionProfile, tuple[str, str]] = {
    ExecutionProfile.PREVIEW_EAGER: (
        "HAUTE_PREVIEW_PROCESS_RSS_LIMIT_BYTES",
        "HAUTE_PREVIEW_PROCESS_RSS_LIMIT_MB",
    ),
    ExecutionProfile.LAZY_SINK: (
        "HAUTE_SINK_PROCESS_RSS_LIMIT_BYTES",
        "HAUTE_SINK_PROCESS_RSS_LIMIT_MB",
    ),
    ExecutionProfile.TRAINING_PREP: (
        "HAUTE_TRAINING_PROCESS_RSS_LIMIT_BYTES",
        "HAUTE_TRAINING_PROCESS_RSS_LIMIT_MB",
    ),
    ExecutionProfile.OPTIMISER_SETUP: (
        "HAUTE_OPTIMISER_PROCESS_RSS_LIMIT_BYTES",
        "HAUTE_OPTIMISER_PROCESS_RSS_LIMIT_MB",
    ),
    ExecutionProfile.OPTIMISER_SOLVE: (
        "HAUTE_OPTIMISER_SOLVE_PROCESS_RSS_LIMIT_BYTES",
        "HAUTE_OPTIMISER_SOLVE_PROCESS_RSS_LIMIT_MB",
    ),
    ExecutionProfile.EXPLORE_ANALYSIS: (
        "HAUTE_EXPLORE_PROCESS_RSS_LIMIT_BYTES",
        "HAUTE_EXPLORE_PROCESS_RSS_LIMIT_MB",
    ),
    ExecutionProfile.DEPLOY_LIVE: (
        "HAUTE_DEPLOY_LIVE_PROCESS_RSS_LIMIT_BYTES",
        "HAUTE_DEPLOY_LIVE_PROCESS_RSS_LIMIT_MB",
    ),
    ExecutionProfile.DEPLOY_BATCH: (
        "HAUTE_DEPLOY_BATCH_PROCESS_RSS_LIMIT_BYTES",
        "HAUTE_DEPLOY_BATCH_PROCESS_RSS_LIMIT_MB",
    ),
    ExecutionProfile.NODE_SNAPSHOT: (
        "HAUTE_NODE_SNAPSHOT_PROCESS_RSS_LIMIT_BYTES",
        "HAUTE_NODE_SNAPSHOT_PROCESS_RSS_LIMIT_MB",
    ),
}

_GLOBAL_PROCESS_RSS_ENV = (
    "HAUTE_EXECUTION_PROCESS_RSS_LIMIT_BYTES",
    "HAUTE_EXECUTION_PROCESS_RSS_LIMIT_MB",
)

_IN_FLIGHT_PROFILE_SET = frozenset(
    {
        ExecutionProfile.LAZY_SINK,
        ExecutionProfile.TRAINING_PREP,
        ExecutionProfile.OPTIMISER_SETUP,
        ExecutionProfile.OPTIMISER_SOLVE,
        ExecutionProfile.EXPLORE_ANALYSIS,
        ExecutionProfile.DEPLOY_BATCH,
        ExecutionProfile.NODE_SNAPSHOT,
    }
)
_IN_FLIGHT_LOCK = threading.RLock()
# Notified on every release so an admission can wait out short-lived holders.
_IN_FLIGHT_RELEASED = threading.Condition(_IN_FLIGHT_LOCK)
# A waiting admission re-checks cancellation at least this often.
_IN_FLIGHT_WAIT_SLICE_SECONDS = 0.25
# A refusal names at most this many distinct holders; the byte totals stay exact.
_MAX_REPORTED_IN_FLIGHT_OPERATIONS = 8
_IN_FLIGHT_COUNTER = count(1)


class _InFlightReservation(NamedTuple):
    """One in-flight reservation: profile, bytes, operation and the job it was admitted for."""

    profile: ExecutionProfile
    amount: int
    operation: str
    job_id: str | None

    @property
    def holder(self) -> str:
        """The ``"profile:operation"`` name refusals report and ``wait_out_holders`` match."""
        return f"{self.profile.value}:{self.operation}"


_IN_FLIGHT_RESERVATIONS: dict[int, _InFlightReservation] = {}


@dataclass(frozen=True, slots=True)
class WorkEstimate:
    """Bounded work's own peak estimate, admitted and reserved in place of a whole budget."""

    estimated_bytes: int
    subject: str
    """What the work is, for the refusal: "The optimiser choice query (TopK)"."""
    remedy: str
    """What the user can do when it does not fit."""

    def __post_init__(self) -> None:
        if (
            isinstance(self.estimated_bytes, bool)
            or not isinstance(self.estimated_bytes, int)
            or self.estimated_bytes <= 0
        ):
            raise ValueError("estimated_bytes must be a positive integer")


@dataclass(frozen=True, slots=True)
class ExecutionBudget:
    """Resolved per-profile execution budget."""

    memory_limit_bytes: int
    config_key: str
    process_rss_limit_bytes: int | None = None
    process_rss_limit_config_key: str | None = None
    budget_policy: str = "fixed_default"
    available_ram_bytes: int | None = None
    os_reserve_bytes: int | None = None


@dataclass(frozen=True, slots=True)
class IsolatedExecutionBudget:
    """Pickle-safe admitted budget used to construct a child-local context."""

    operation: str
    profile: ExecutionProfile
    memory_limit_bytes: int
    config_key: str
    budget_policy: str
    process_rss_limit_bytes: int | None = None
    available_ram_bytes: int | None = None
    os_reserve_bytes: int | None = None
    in_memory: bool = False

    def __post_init__(self) -> None:
        if (
            not isinstance(self.memory_limit_bytes, int)
            or isinstance(self.memory_limit_bytes, bool)
            or self.memory_limit_bytes <= 0
        ):
            raise ValueError("isolated memory_limit_bytes must be a positive integer")
        if self.process_rss_limit_bytes is not None and (
            not isinstance(self.process_rss_limit_bytes, int)
            or isinstance(self.process_rss_limit_bytes, bool)
            or self.process_rss_limit_bytes <= 0
        ):
            raise ValueError("isolated process_rss_limit_bytes must be positive or None")


def isolated_execution_budget(context: ExecutionContext) -> IsolatedExecutionBudget:
    """Extract plain immutable budget evidence from a parent-owned admission."""
    admission = context.admission
    if admission is None or not admission.admitted:
        raise ValueError("isolated execution requires an admitted parent context")
    effective_headroom = admission.headroom_bytes
    if (
        not isinstance(effective_headroom, int)
        or isinstance(effective_headroom, bool)
        or effective_headroom <= 0
    ):
        raise ValueError("isolated execution requires positive admitted memory headroom")
    return IsolatedExecutionBudget(
        operation=context.operation,
        profile=context.profile,
        memory_limit_bytes=effective_headroom,
        config_key=admission.config_key,
        budget_policy=admission.budget_policy,
        process_rss_limit_bytes=admission.process_rss_limit_bytes,
        available_ram_bytes=admission.available_ram_bytes,
        os_reserve_bytes=admission.os_reserve_bytes,
        in_memory=admission.in_memory,
    )


def create_isolated_execution_context(
    budget: IsolatedExecutionBudget,
) -> ExecutionContext:
    """Construct a worker-local limited context without double-reserving admission."""
    if not isinstance(budget, IsolatedExecutionBudget):
        raise TypeError("budget must be an IsolatedExecutionBudget")
    rss_at_start = current_rss_bytes()
    if rss_at_start is None:
        raise ExecutionAdmissionError(
            budget.operation,
            profile=budget.profile,
            memory_limit_bytes=budget.memory_limit_bytes,
            rss_at_admission_bytes=None,
            reason="memory_sampler_unavailable",
        )
    rss_limit_bytes = rss_at_start + budget.memory_limit_bytes
    if budget.process_rss_limit_bytes is not None:
        if rss_at_start >= budget.process_rss_limit_bytes:
            raise ExecutionAdmissionError(
                budget.operation,
                profile=budget.profile,
                memory_limit_bytes=budget.memory_limit_bytes,
                rss_at_admission_bytes=rss_at_start,
                process_rss_limit_bytes=budget.process_rss_limit_bytes,
                reason="process_rss_limit_exceeded",
            )
        rss_limit_bytes = min(rss_limit_bytes, budget.process_rss_limit_bytes)
    admission = ExecutionAdmission(
        operation=budget.operation,
        profile=budget.profile,
        memory_limit_bytes=budget.memory_limit_bytes,
        rss_at_admission_bytes=rss_at_start,
        rss_limit_bytes=rss_limit_bytes,
        process_rss_limit_bytes=budget.process_rss_limit_bytes,
        headroom_bytes=rss_limit_bytes - rss_at_start,
        config_key=budget.config_key,
        budget_policy=budget.budget_policy,
        available_ram_bytes=budget.available_ram_bytes,
        os_reserve_bytes=budget.os_reserve_bytes,
        in_memory=budget.in_memory,
    )
    return ExecutionContext(
        operation=budget.operation,
        profile=budget.profile,
        memory_limit_bytes=budget.memory_limit_bytes,
        memory_baseline_bytes=rss_at_start,
        rss_limit_bytes=rss_limit_bytes,
        admission=admission,
    )


@dataclass(frozen=True, slots=True)
class _ResolvedMemoryLimit:
    memory_limit_bytes: int
    config_key: str
    budget_policy: str
    available_ram_bytes: int | None = None
    os_reserve_bytes: int | None = None


class ExecutionAdmissionError(MemoryError):
    """Raised when a bounded execution is refused before it starts."""

    def __init__(
        self,
        operation: str,
        *,
        profile: ExecutionProfile,
        memory_limit_bytes: int,
        rss_at_admission_bytes: int | None,
        reason: str,
        rss_limit_bytes: int | None = None,
        process_rss_limit_bytes: int | None = None,
        in_flight_reserved_bytes: int | None = None,
        in_flight_limit_bytes: int | None = None,
        in_flight_operations: tuple[str, ...] = (),
        estimated_bytes: int | None = None,
        allowance_bytes: int | None = None,
    ) -> None:
        headroom_bytes = (
            None
            if rss_at_admission_bytes is None or process_rss_limit_bytes is None
            else process_rss_limit_bytes - rss_at_admission_bytes
        )
        detail = f"Execution {operation!r} was not admitted for profile {profile.value!r}: {reason}"
        super().__init__(detail)
        self.operation = operation
        self.profile = profile
        self.memory_limit_bytes = memory_limit_bytes
        self.rss_at_admission_bytes = rss_at_admission_bytes
        self.rss_limit_bytes = rss_limit_bytes
        self.process_rss_limit_bytes = process_rss_limit_bytes
        self.headroom_bytes = headroom_bytes
        self.in_flight_reserved_bytes = in_flight_reserved_bytes
        self.in_flight_limit_bytes = in_flight_limit_bytes
        # ``profile:operation`` labels of the reservations that were already
        # held, so a refusal names the work it lost to instead of "other work".
        self.in_flight_operations = tuple(in_flight_operations)
        # Set when the work's own estimate was refused: what it needed and what
        # was left, so the user message can name both.
        self.estimated_bytes = estimated_bytes
        self.allowance_bytes = allowance_bytes
        self.reason = reason

    def to_payload(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "error_code": "memory_limit",
            "operation": self.operation,
            "profile": self.profile.value,
            "memory_limit_bytes": self.memory_limit_bytes,
            "rss_at_admission_bytes": self.rss_at_admission_bytes,
            "rss_limit_bytes": self.rss_limit_bytes,
            "process_rss_limit_bytes": self.process_rss_limit_bytes,
            "headroom_bytes": self.headroom_bytes,
            "reason": self.reason,
        }
        if self.in_flight_reserved_bytes is not None:
            payload["in_flight_reserved_bytes"] = self.in_flight_reserved_bytes
        if self.in_flight_limit_bytes is not None:
            payload["in_flight_limit_bytes"] = self.in_flight_limit_bytes
        if self.in_flight_operations:
            payload["in_flight_operations"] = list(self.in_flight_operations)
        if self.estimated_bytes is not None:
            payload["estimated_bytes"] = self.estimated_bytes
        if self.allowance_bytes is not None:
            payload["allowance_bytes"] = self.allowance_bytes
        return payload


def execution_budget_for_profile(
    profile: ExecutionProfile,
    settings: PipelineSettings | None = None,
) -> ExecutionBudget:
    """Resolve the configured memory budget for *profile*.

    *settings* are the pipeline settings the caller already read; when omitted
    they are read for the current execution's project.
    """
    if settings is None:
        settings = project_pipeline_settings()
    memory_limit = _resolve_required_budget(profile, settings)
    process_rss_limit_bytes, process_rss_limit_config_key = _resolve_optional_rss_limit(profile)
    return ExecutionBudget(
        memory_limit_bytes=memory_limit.memory_limit_bytes,
        config_key=memory_limit.config_key,
        process_rss_limit_bytes=process_rss_limit_bytes,
        process_rss_limit_config_key=process_rss_limit_config_key,
        budget_policy=memory_limit.budget_policy,
        available_ram_bytes=memory_limit.available_ram_bytes,
        os_reserve_bytes=memory_limit.os_reserve_bytes,
    )


def _resolve_required_budget(
    profile: ExecutionProfile, settings: PipelineSettings
) -> _ResolvedMemoryLimit:
    if profile == ExecutionProfile.PREVIEW_EAGER:
        preview_bytes = settings.preview_memory_bytes
        if preview_bytes is not None:
            return _ResolvedMemoryLimit(
                memory_limit_bytes=preview_bytes,
                config_key="preview_memory_gb",
                budget_policy="pipeline_settings",
            )
    else:
        for key, multiplier in _memory_env_candidates(profile):
            value = optional_int_env(key)
            if value is None:
                continue
            return _ResolvedMemoryLimit(
                memory_limit_bytes=value * multiplier,
                config_key=key,
                budget_policy="explicit_env",
            )

    if _uses_fixed_default(profile):
        if profile not in _IN_FLIGHT_PROFILE_SET:
            return _fixed_default_memory_limit(profile)
        available = _host_memory.require_positive_available_ram(available_ram_bytes())
        return _fixed_default_memory_limit(
            profile, available=available, os_reserve=_os_reserve_bytes(available, settings)
        )

    limit, available, os_reserve_bytes = _adaptive_default_memory_limit_bytes(profile, settings)
    return _ResolvedMemoryLimit(
        memory_limit_bytes=limit,
        config_key=f"adaptive:{profile.value}",
        budget_policy="adaptive_local",
        available_ram_bytes=available,
        os_reserve_bytes=os_reserve_bytes,
    )


def _uses_fixed_default(profile: ExecutionProfile) -> bool:
    """Whether nothing adapts *profile*'s budget: a fixed policy, or a fixed-only profile."""
    return (
        _memory_policy_name() in {_FIXED_MEMORY_POLICY_NAME, _STRICT_SERVER_MEMORY_POLICY_NAME}
        or profile not in _ADAPTIVE_LOCAL_PROFILES
    )


def _fixed_default_memory_limit(
    profile: ExecutionProfile,
    *,
    available: int | None = None,
    os_reserve: int | None = None,
) -> _ResolvedMemoryLimit:
    """*profile*'s fixed default; given a memory sample, no more than it leaves usable.

    A heavy profile's budget is reserved whole against the usable memory, so a default
    larger than a small server's usable memory could never be admitted, with no other
    work running: given the sample, the default is clamped to it, as an adaptive budget
    is, and the sample is kept for the reservation to check against.
    """
    limit = _DEFAULT_MEMORY_LIMIT_BYTES[profile]
    if available is not None and os_reserve is not None:
        limit = min(limit, max(available - os_reserve, 1))
    return _ResolvedMemoryLimit(
        memory_limit_bytes=limit,
        config_key=f"default:{profile.value}",
        budget_policy="fixed_default",
        available_ram_bytes=available,
        os_reserve_bytes=os_reserve,
    )


def _memory_policy_name() -> str:
    raw = os.environ.get(_MEMORY_POLICY_ENV, _ADAPTIVE_MEMORY_POLICY_NAME)
    policy = raw.strip().lower()
    if policy not in {
        _ADAPTIVE_MEMORY_POLICY_NAME,
        _FIXED_MEMORY_POLICY_NAME,
        _STRICT_SERVER_MEMORY_POLICY_NAME,
    }:
        raise RuntimeError(
            f"{_MEMORY_POLICY_ENV} must be one of "
            f"{_ADAPTIVE_MEMORY_POLICY_NAME!r}, {_FIXED_MEMORY_POLICY_NAME!r}, "
            f"or {_STRICT_SERVER_MEMORY_POLICY_NAME!r}"
        )
    return policy


def available_ram_bytes() -> int | None:
    """Return available RAM through an admission-local patch point."""
    return _host_memory.available_ram_bytes()


def _adaptive_default_memory_limit_bytes(
    profile: ExecutionProfile, settings: PipelineSettings
) -> tuple[int, int, int]:
    available = _host_memory.require_positive_available_ram(available_ram_bytes())
    reserve = _os_reserve_bytes(available, settings)
    return _adaptive_limit(profile, available - reserve), available, reserve


def _adaptive_limit(profile: ExecutionProfile, usable: int) -> int:
    """The profile's share of *usable* memory, clamped to its floor, ceiling and *usable*."""
    usable = max(usable, 1)
    policy = _ADAPTIVE_MEMORY_POLICY[profile]
    limit = max(usable * policy.available_ram_basis_points // 10_000, policy.floor_bytes)
    if policy.ceiling_bytes is not None:
        limit = min(limit, policy.ceiling_bytes)
    return min(limit, usable)


def _os_reserve_bytes(available: int, settings: PipelineSettings) -> int:
    """The memory kept free for the system: the settings' figure exactly when set.

    Otherwise 2 GiB, or half of *available* when that is smaller.
    """
    kept_free = settings.kept_free_bytes
    if kept_free is not None:
        return kept_free
    return _automatic_os_reserve_bytes(available)


def _automatic_os_reserve_bytes(available: int) -> int:
    return min(_DEFAULT_OS_RESERVE_BYTES, max(available // 2, 1))


def automatic_preview_memory_and_kept_free_bytes(settings: PipelineSettings) -> tuple[int, int]:
    """The automatic preview budget and kept-free memory now, from one availability sample.

    The preview figure is the budget admission gives a preview the settings
    leave automatic, under the current memory policy and against the effective
    reserve (the settings' kept-free memory when it is set).
    """
    available = _host_memory.require_positive_available_ram(available_ram_bytes())
    if _uses_fixed_default(ExecutionProfile.PREVIEW_EAGER):
        preview_bytes = _DEFAULT_MEMORY_LIMIT_BYTES[ExecutionProfile.PREVIEW_EAGER]
    else:
        preview_bytes = _adaptive_limit(
            ExecutionProfile.PREVIEW_EAGER, available - _os_reserve_bytes(available, settings)
        )
    return preview_bytes, _automatic_os_reserve_bytes(available)


def _resolve_optional_rss_limit(profile: ExecutionProfile) -> tuple[int | None, str | None]:
    for key, multiplier in _process_rss_env_candidates(profile):
        value = optional_int_env(key)
        if value is None:
            continue
        return value * multiplier, key
    return None, None


def memory_limit_setting(profile: ExecutionProfile) -> str:
    """The setting that sizes *profile*'s memory budget: the variable in force, else the
    profile's own variable in MiB (a preview's, the pipeline settings' preview memory)."""
    if profile == ExecutionProfile.PREVIEW_EAGER:
        return "preview_memory_gb"
    for key, _multiplier in _memory_env_candidates(profile):
        if optional_int_env(key) is not None:
            return key
    return _PROFILE_MEMORY_ENV[profile][1]


def process_rss_limit_setting(profile: ExecutionProfile) -> str:
    """The setting that raises *profile*'s process memory cap: the one in force, else the
    profile's own variable in MiB."""
    _limit, key = _resolve_optional_rss_limit(profile)
    if key is not None:
        return key
    return _PROFILE_PROCESS_RSS_ENV.get(profile, _GLOBAL_PROCESS_RSS_ENV)[1]


def _keeps_frames_in_memory(
    profile: ExecutionProfile, settings: PipelineSettings, *, one_quote: bool
) -> bool:
    """Whether a run keeps in memory a frame it would otherwise stage.

    A request of one quote (*one_quote*, which its admission says, never its profile)
    always does. It is priced the same way wherever it is asked for: a deployed app's
    project is its release, which holds no settings file to ask, and an editor's sample
    is priced as that app will price it. The profile a quote
    runs under does not say it: the build's lookup check runs under ``DEPLOY_LIVE`` and
    reads a whole dataset. A preview does while the ``in_memory`` pipeline setting is
    on, as it is automatically in a workbench project (``project_preview_in_memory``),
    since another project's previews may read large data. Every other run (a run to an
    output, a batch, training, a snapshot build, a build's check) stages whatever the
    setting says.
    """
    if one_quote:
        return True
    return profile == ExecutionProfile.PREVIEW_EAGER and project_preview_in_memory(settings)


def create_admitted_execution_context(
    *,
    operation: str,
    profile: ExecutionProfile,
    job_id: str | None = None,
    cancellation_token: ExecutionCancellationToken | None = None,
    memory_sampler: Callable[[], int | None] | None = None,
    memory_pressure_callback: Callable[..., None] | None = None,
    wait_out_holders: Collection[str] = (),
    wait_seconds: float = 0.0,
    estimate: WorkEstimate | None = None,
    one_quote: bool = False,
) -> ExecutionContext:
    """Construct an ``ExecutionContext`` after a small memory admission check.

    ``one_quote`` says the work is a request of one quote, which keeps its frames in
    memory (:func:`_keeps_frames_in_memory`): a deploy request says it through
    ``admit_deploy_execution``, and the editor's pricing of a sample itself.

    The pipeline settings are read first, so an invalid settings file refuses
    the run before anything is sampled or reserved.

    ``estimate`` is the work's own peak estimate: admission refuses work whose
    estimate exceeds the profile's budget, naming the estimate and its remedy,
    and reserves the estimate rather than the whole budget in flight, so
    several small bounded operations can run side by side.

    ``wait_out_holders`` names in-flight holders (``"profile:operation"``) that
    are short-lived and not worth refusing for: while every holder blocking the
    reservation is one of them, admission waits up to ``wait_seconds`` for them
    to release. Any other holder refuses at once, as without a wait. Waiting and
    reserving are separate steps, so a waitable holder that takes the budget in
    between sends admission back to waiting until the same deadline.
    """
    settings = project_pipeline_settings()
    budget = execution_budget_for_profile(profile, settings)
    reservation_bytes = budget.memory_limit_bytes if estimate is None else estimate.estimated_bytes
    waitable = frozenset(wait_out_holders) if profile in _IN_FLIGHT_PROFILE_SET else frozenset()
    deadline = time.monotonic() + max(wait_seconds, 0.0)
    while True:
        if waitable:
            _wait_out_in_flight_holders(
                budget,
                reservation_bytes,
                waitable,
                deadline,
                settings=settings,
                cancellation_token=cancellation_token,
                operation=operation,
                job_id=job_id,
            )
        try:
            return _admit_once(
                operation=operation,
                profile=profile,
                budget=budget,
                settings=settings,
                estimate=estimate,
                reservation_bytes=reservation_bytes,
                job_id=job_id,
                cancellation_token=cancellation_token,
                memory_sampler=memory_sampler,
                memory_pressure_callback=memory_pressure_callback,
                one_quote=one_quote,
            )
        except ExecutionAdmissionError as exc:
            if (
                not waitable
                or exc.reason != "in_flight_memory_budget_exceeded"
                or time.monotonic() >= deadline
                or not _refusal_is_transient(budget, reservation_bytes, waitable, settings)
            ):
                raise


def _admit_once(
    *,
    operation: str,
    profile: ExecutionProfile,
    budget: ExecutionBudget,
    settings: PipelineSettings,
    estimate: WorkEstimate | None,
    reservation_bytes: int,
    job_id: str | None,
    cancellation_token: ExecutionCancellationToken | None,
    memory_sampler: Callable[[], int | None] | None,
    memory_pressure_callback: Callable[..., None] | None,
    one_quote: bool,
) -> ExecutionContext:
    """Sample RSS, reserve the in-flight budget, and build the context once."""
    sampler = current_rss_bytes if memory_sampler is None else memory_sampler
    rss_at_admission = sampler()
    if rss_at_admission is None:
        raise ExecutionAdmissionError(
            operation,
            profile=profile,
            memory_limit_bytes=budget.memory_limit_bytes,
            rss_at_admission_bytes=None,
            reason="memory_sampler_unavailable",
        )
    if (
        budget.process_rss_limit_bytes is not None
        and rss_at_admission >= budget.process_rss_limit_bytes
    ):
        raise ExecutionAdmissionError(
            operation,
            profile=profile,
            memory_limit_bytes=budget.memory_limit_bytes,
            rss_at_admission_bytes=rss_at_admission,
            process_rss_limit_bytes=budget.process_rss_limit_bytes,
            reason="process_rss_limit_exceeded",
        )

    rss_limit_bytes = rss_at_admission + budget.memory_limit_bytes
    if budget.process_rss_limit_bytes is not None:
        rss_limit_bytes = min(rss_limit_bytes, budget.process_rss_limit_bytes)
    allowance_bytes = rss_limit_bytes - rss_at_admission
    if estimate is not None and estimate.estimated_bytes > allowance_bytes:
        raise ExecutionAdmissionError(
            operation,
            profile=profile,
            memory_limit_bytes=budget.memory_limit_bytes,
            rss_at_admission_bytes=rss_at_admission,
            rss_limit_bytes=rss_limit_bytes,
            process_rss_limit_bytes=budget.process_rss_limit_bytes,
            estimated_bytes=estimate.estimated_bytes,
            allowance_bytes=allowance_bytes,
            reason=(
                f"{estimate.subject} needs an estimated {estimate.estimated_bytes} bytes; "
                f"the {profile.value} allowance is {allowance_bytes} bytes. {estimate.remedy}"
            ),
        )
    admission_release = _reserve_in_flight_budget(
        operation=operation,
        profile=profile,
        job_id=job_id,
        budget=budget,
        settings=settings,
        reservation_bytes=reservation_bytes,
        rss_at_admission_bytes=rss_at_admission,
    )
    try:
        admission = ExecutionAdmission(
            operation=operation,
            profile=profile,
            memory_limit_bytes=budget.memory_limit_bytes,
            rss_at_admission_bytes=rss_at_admission,
            rss_limit_bytes=rss_limit_bytes,
            process_rss_limit_bytes=budget.process_rss_limit_bytes,
            headroom_bytes=rss_limit_bytes - rss_at_admission,
            config_key=budget.config_key,
            budget_policy=budget.budget_policy,
            available_ram_bytes=budget.available_ram_bytes,
            os_reserve_bytes=budget.os_reserve_bytes,
            in_memory=_keeps_frames_in_memory(profile, settings, one_quote=one_quote),
        )
        context = ExecutionContext(
            operation=operation,
            profile=profile,
            job_id=job_id,
            cancellation_token=cancellation_token or ExecutionCancellationToken(),
            memory_limit_bytes=budget.memory_limit_bytes,
            memory_baseline_bytes=rss_at_admission,
            rss_limit_bytes=rss_limit_bytes,
            admission=admission,
            memory_sampler=sampler,
            memory_pressure_callback=memory_pressure_callback,
            admission_release=admission_release,
        )
        if admission_release is not None:
            weakref.finalize(context, admission_release)
    except BaseException:
        if admission_release is not None:
            admission_release()
        raise
    return context


def admit_growth_grant(
    *,
    operation: str,
    profile: ExecutionProfile,
    job_id: str | None = None,
    cancellation_token: ExecutionCancellationToken | None = None,
    memory_sampler: Callable[[], int | None] | None = None,
    wait_out_holders: Collection[str] = (),
    wait_seconds: float = 0.0,
) -> ExecutionContext:
    """Admit as much memory growth as the machine can give right now.

    For work that runs under a native cap sized from this grant (the
    optimiser's solver session, OPT-W01). The short-lived *wait_out_holders*
    are waited out first; only then is memory sampled, so the grant sees what
    they freed. The grant is the least of the profile's limit (recomputed from
    that sample), what other in-flight reservations leave of it, and any
    absolute process-RSS headroom. Competing work shrinks the grant instead of
    refusing it, and any positive grant is admitted: whether it suffices is for
    the capped execution to find out. Only a grant of nothing refuses, naming
    the term that bound it.
    """
    if profile not in _IN_FLIGHT_PROFILE_SET:
        raise ValueError(f"growth grants need an in-flight profile, not {profile.value!r}")
    waitable = frozenset(wait_out_holders)
    if waitable:
        _wait_for_holders_to_release(
            waitable,
            time.monotonic() + max(wait_seconds, 0.0),
            cancellation_token=cancellation_token,
            operation=operation,
            job_id=job_id,
        )
    sampler = current_rss_bytes if memory_sampler is None else memory_sampler
    rss_at_admission_sample = sampler()
    settings = project_pipeline_settings()
    with _IN_FLIGHT_LOCK:
        terms = _growth_grant_terms(profile, operation, rss_at_admission_sample, settings)
        if terms.grant <= 0:
            raise terms.refusal(operation)
        grant = terms.grant
        rss_at_admission = terms.rss_at_admission
        reservation_id = next(_IN_FLIGHT_COUNTER)
        _IN_FLIGHT_RESERVATIONS[reservation_id] = _InFlightReservation(
            profile, grant, operation, job_id
        )

    admission_release = _reservation_release(reservation_id)
    try:
        rss_limit_bytes = rss_at_admission + grant
        admission = ExecutionAdmission(
            operation=operation,
            profile=profile,
            memory_limit_bytes=grant,
            rss_at_admission_bytes=rss_at_admission,
            rss_limit_bytes=rss_limit_bytes,
            process_rss_limit_bytes=terms.process_rss_limit_bytes,
            headroom_bytes=grant,
            config_key=terms.limit.config_key,
            budget_policy=terms.limit.budget_policy,
            available_ram_bytes=terms.available,
            os_reserve_bytes=terms.os_reserve,
        )
        context = ExecutionContext(
            operation=operation,
            profile=profile,
            job_id=job_id,
            cancellation_token=cancellation_token or ExecutionCancellationToken(),
            memory_limit_bytes=grant,
            memory_baseline_bytes=rss_at_admission,
            rss_limit_bytes=rss_limit_bytes,
            admission=admission,
            memory_sampler=sampler,
            admission_release=admission_release,
        )
        weakref.finalize(context, admission_release)
    except BaseException:
        admission_release()
        raise
    return context


@dataclass(frozen=True, slots=True)
class _GrowthGrantTerms:
    """What one growth grant is the least of, from one memory sample."""

    profile: ExecutionProfile
    rss_at_admission: int
    available: int
    os_reserve: int
    usable: int
    limit: _ResolvedMemoryLimit
    process_rss_limit_bytes: int | None
    reserved: int
    holders: tuple[_InFlightReservation, ...]
    rss_room: int | None
    grant: int

    def refusal(self, operation: str) -> ExecutionAdmissionError:
        """The refusal of a grant of nothing, naming the term that bound it."""
        in_flight_room = self.usable - self.reserved
        if self.rss_room is not None and self.rss_room <= 0:
            reason = "process_rss_limit_exceeded"
        elif self.reserved > 0 and in_flight_room <= 0:
            reason = "in_flight_memory_budget_exceeded"
        else:
            reason = "no_memory_available"
        return ExecutionAdmissionError(
            operation,
            profile=self.profile,
            memory_limit_bytes=self.limit.memory_limit_bytes,
            rss_at_admission_bytes=self.rss_at_admission,
            reason=reason,
            process_rss_limit_bytes=self.process_rss_limit_bytes,
            in_flight_reserved_bytes=self.reserved,
            in_flight_limit_bytes=self.usable,
            in_flight_operations=tuple(sorted({held.holder for held in self.holders}))[
                :_MAX_REPORTED_IN_FLIGHT_OPERATIONS
            ],
        )


def _growth_grant_terms(
    profile: ExecutionProfile,
    operation: str,
    rss_at_admission: int | None,
    settings: PipelineSettings,
) -> _GrowthGrantTerms:
    """Resolve a growth grant's terms from one sample; the caller holds the in-flight lock.

    The grant is the least of the profile's limit (recomputed from a fresh
    availability sample), what other in-flight reservations leave of the
    usable memory, and any absolute process-RSS headroom. A grant of nothing
    or less is the caller's to refuse.
    """
    process_rss_limit_bytes, _process_rss_limit_key = _resolve_optional_rss_limit(profile)
    available = _host_memory.require_positive_available_ram(available_ram_bytes())
    os_reserve = _os_reserve_bytes(available, settings)
    usable = available - os_reserve
    limit = _profile_limit_from_sample(profile, available=available, usable=usable)
    if rss_at_admission is None:
        raise ExecutionAdmissionError(
            operation,
            profile=profile,
            memory_limit_bytes=limit.memory_limit_bytes,
            rss_at_admission_bytes=None,
            reason="memory_sampler_unavailable",
        )
    holders = tuple(_IN_FLIGHT_RESERVATIONS.values())
    reserved = sum(held.amount for held in holders)
    rss_room = (
        None if process_rss_limit_bytes is None else process_rss_limit_bytes - rss_at_admission
    )
    grant = min(limit.memory_limit_bytes, usable - reserved)
    if rss_room is not None:
        grant = min(grant, rss_room)
    return _GrowthGrantTerms(
        profile=profile,
        rss_at_admission=rss_at_admission,
        available=available,
        os_reserve=os_reserve,
        usable=usable,
        limit=limit,
        process_rss_limit_bytes=process_rss_limit_bytes,
        reserved=reserved,
        holders=holders,
        rss_room=rss_room,
        grant=grant,
    )


def preview_growth_grant_bytes(
    profile: ExecutionProfile,
    *,
    operation: str,
    memory_sampler: Callable[[], int | None] | None = None,
) -> int:
    """What :func:`admit_growth_grant` would grant *profile* now, reserving nothing.

    Zero when it would refuse. A forecast compares against this before the
    work is started (the optimiser's solve-memory forecast, OPT-W02).
    """
    if profile not in _IN_FLIGHT_PROFILE_SET:
        raise ValueError(f"growth grants need an in-flight profile, not {profile.value!r}")
    sampler = current_rss_bytes if memory_sampler is None else memory_sampler
    rss_at_admission = sampler()
    settings = project_pipeline_settings()
    with _IN_FLIGHT_LOCK:
        return max(0, _growth_grant_terms(profile, operation, rss_at_admission, settings).grant)


def _profile_limit_from_sample(
    profile: ExecutionProfile, *, available: int, usable: int
) -> _ResolvedMemoryLimit:
    """The profile's memory limit resolved against one fresh availability sample."""
    for key, multiplier in _memory_env_candidates(profile):
        value = optional_int_env(key)
        if value is not None:
            return _ResolvedMemoryLimit(
                memory_limit_bytes=value * multiplier,
                config_key=key,
                budget_policy="explicit_env",
            )
    if _uses_fixed_default(profile):
        if profile not in _IN_FLIGHT_PROFILE_SET:
            return _fixed_default_memory_limit(profile)
        return _fixed_default_memory_limit(
            profile, available=available, os_reserve=available - usable
        )
    return _ResolvedMemoryLimit(
        memory_limit_bytes=_adaptive_limit(profile, usable),
        config_key=f"adaptive:{profile.value}",
        budget_policy="adaptive_local",
        available_ram_bytes=available,
    )


def _wait_for_holders_to_release(
    waitable: frozenset[str],
    deadline: float,
    *,
    cancellation_token: ExecutionCancellationToken | None,
    operation: str,
    job_id: str | None,
) -> None:
    """Wait until none of the *waitable* holders has a reservation, or the deadline passes."""
    with _IN_FLIGHT_LOCK:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not any(
                held.holder in waitable for held in _IN_FLIGHT_RESERVATIONS.values()
            ):
                return
            _IN_FLIGHT_RELEASED.wait(min(remaining, _IN_FLIGHT_WAIT_SLICE_SECONDS))
            if cancellation_token is not None:
                cancellation_token.throw_if_cancelled(operation, job_id=job_id)


def _memory_env_candidates(profile: ExecutionProfile) -> tuple[tuple[str, int], ...]:
    profile_bytes, profile_mb = _PROFILE_MEMORY_ENV[profile]
    global_bytes, global_mb = _GLOBAL_MEMORY_ENV
    return (
        (profile_bytes, 1),
        (profile_mb, _MIB),
        (global_bytes, 1),
        (global_mb, _MIB),
    )


def _refusal_is_transient(
    budget: ExecutionBudget,
    reservation_bytes: int,
    waitable: frozenset[str],
    settings: PipelineSettings,
) -> bool:
    """Whether an in-flight refusal can clear by waiting.

    True while every current holder is *waitable*, including when they have all
    released since the refusal — unless the reservation could not fit even in an
    empty budget, which no amount of waiting fixes.
    """
    with _IN_FLIGHT_LOCK:
        holders = list(_IN_FLIGHT_RESERVATIONS.values())
    if not holders:
        return reservation_bytes <= _in_flight_limit_bytes(budget, settings)
    return all(held.holder in waitable for held in holders)


def _wait_out_in_flight_holders(
    budget: ExecutionBudget,
    reservation_bytes: int,
    waitable: frozenset[str],
    deadline: float,
    *,
    settings: PipelineSettings,
    cancellation_token: ExecutionCancellationToken | None,
    operation: str,
    job_id: str | None,
) -> None:
    """Wait while only *waitable* holders keep this reservation out of the budget.

    Returns once nothing holds the budget, the reservation would fit, a
    non-waitable holder blocks it, or the wait runs out; the reservation itself
    then admits or refuses as usual.
    """
    limit_bytes = _in_flight_limit_bytes(budget, settings)
    with _IN_FLIGHT_LOCK:
        while True:
            holders = list(_IN_FLIGHT_RESERVATIONS.values())
            reserved = sum(held.amount for held in holders)
            remaining = deadline - time.monotonic()
            if (
                not holders
                or reserved + reservation_bytes <= limit_bytes
                or remaining <= 0
                or any(held.holder not in waitable for held in holders)
            ):
                return
            _IN_FLIGHT_RELEASED.wait(min(remaining, _IN_FLIGHT_WAIT_SLICE_SECONDS))
            if cancellation_token is not None:
                cancellation_token.throw_if_cancelled(operation, job_id=job_id)


def _reserve_in_flight_budget(
    *,
    operation: str,
    profile: ExecutionProfile,
    job_id: str | None,
    budget: ExecutionBudget,
    settings: PipelineSettings,
    reservation_bytes: int,
    rss_at_admission_bytes: int | None,
) -> Callable[[], None] | None:
    """Reserve a share of process-wide in-flight memory for heavy work."""
    if profile not in _IN_FLIGHT_PROFILE_SET:
        return None
    limit_bytes = _in_flight_limit_bytes(budget, settings)
    with _IN_FLIGHT_LOCK:
        reserved = sum(held.amount for held in _IN_FLIGHT_RESERVATIONS.values())
        if reserved + reservation_bytes > limit_bytes:
            holders = tuple(sorted({held.holder for held in _IN_FLIGHT_RESERVATIONS.values()}))[
                :_MAX_REPORTED_IN_FLIGHT_OPERATIONS
            ]
            raise ExecutionAdmissionError(
                operation,
                profile=profile,
                memory_limit_bytes=budget.memory_limit_bytes,
                rss_at_admission_bytes=rss_at_admission_bytes,
                reason="in_flight_memory_budget_exceeded",
                process_rss_limit_bytes=budget.process_rss_limit_bytes,
                in_flight_reserved_bytes=reserved,
                in_flight_limit_bytes=limit_bytes,
                in_flight_operations=holders,
            )
        reservation_id = next(_IN_FLIGHT_COUNTER)
        _IN_FLIGHT_RESERVATIONS[reservation_id] = _InFlightReservation(
            profile, reservation_bytes, operation, job_id
        )
    return _reservation_release(reservation_id)


def _reservation_release(reservation_id: int) -> Callable[[], None]:
    """Remove one in-flight reservation exactly once and wake waiting admissions."""
    released = False
    release_lock = threading.RLock()

    def release() -> None:
        nonlocal released
        with release_lock:
            if released:
                return
            released = True
        with _IN_FLIGHT_LOCK:
            _IN_FLIGHT_RESERVATIONS.pop(reservation_id, None)
            _IN_FLIGHT_RELEASED.notify_all()

    return release


def _in_flight_limit_bytes(budget: ExecutionBudget, settings: PipelineSettings) -> int:
    available = budget.available_ram_bytes
    if available is None:
        available = available_ram_bytes()
    available = _host_memory.require_positive_available_ram(available)
    reserve = budget.os_reserve_bytes
    if reserve is None:
        reserve = _os_reserve_bytes(available, settings)
    return max(available - reserve, 1)


def _process_rss_env_candidates(profile: ExecutionProfile) -> tuple[tuple[str, int], ...]:
    profile_bytes, profile_mb = _PROFILE_PROCESS_RSS_ENV[profile]
    global_bytes, global_mb = _GLOBAL_PROCESS_RSS_ENV
    return (
        (profile_bytes, 1),
        (profile_mb, _MIB),
        (global_bytes, 1),
        (global_mb, _MIB),
    )
