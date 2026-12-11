"""Graph executor: run a pipeline graph JSON dynamically.

Takes a React Flow graph (nodes + edges) and executes it as a real
Polars pipeline, without needing a saved .py file.

Node functions produce LazyFrames.  Preview and trace use eager
single-pass execution with per-graph caching so repeated clicks
don't re-execute the pipeline.  Source nodes are capped at
row_limit rows.  Sink and CLI paths use lazy execution so Polars
can optimise the full plan end-to-end.
"""

from __future__ import annotations

import functools
import gc
import hashlib
import os
import stat as stat_module
import threading
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, ExitStack, nullcontext
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import polars as pl

import haute.execution as execution_facade
from haute._builders import _build_node_fn
from haute._cache import (
    GraphFingerprintMemo,
    preamble_execution_fingerprint,
    utility_generation,
)
from haute._data_points import DataPointResolver
from haute._env import int_env
from haute._execute_lazy import (
    _declared_api_input_frame_schema_items,
    lineage_preparation_order,
)
from haute._execution_admission import create_admitted_execution_context
from haute._execution_context import ExecutionContext, ExecutionProfile, naming_nodes_from
from haute._file_lock import FileLock, file_lock_for
from haute._graph_walker import CollectPolicy, walk_graph
from haute._input_preparation import preparation_base_dir, prepare_input_snapshots
from haute._input_providers import recording_schema_tiers
from haute._logging import get_logger
from haute._lru_cache import LRUCache
from haute._mlflow_model import model_resolution_scope
from haute._node_addresses import node_display_name
from haute._node_specs import REQUEST_INPUT_KINDS, node_spec, node_type_table
from haute._output_assembler import render_output_document
from haute._path_resolution import (
    RuntimePathOutsideProjectError,
    _normalise_path_text,
    reject_unportable_destination,
    reject_unportable_path_text,
)
from haute._pipeline_settings import project_pipeline_settings
from haute._project_context import current_project, graph_pipeline_dir, installed_project
from haute._project_imports import (
    bind_project_utility,
    evict_utility_modules,
    is_bound_utility_file,
    project_utility_bound,
    unbind_project_utility,
    utility_bound_to,
)
from haute._project_layout import LOCAL_OUTPUTS_FOLDER
from haute._registry import ensure_registry_ready
from haute._sandbox import (
    PREAMBLE_FILENAME,
    compile_project_code,
    is_contained,
    project_code_module,
    safe_globals,
    validate_user_code,
)
from haute._seed_plans import (
    ReadGeneration,
    SeedPlan,
    SeedPlanDecision,
    SeedPlanHandoff,
    SeedPlanRequest,
    open_seed_plan,
    preview_lineage_admitted,
    resolve_seed_plan,
)
from haute._source_cache import SourceCacheGenerationMissingError
from haute._submodel_instances import runtime_instance_id
from haute._temp_folder import haute_temp_root
from haute._temporal_text import exact_rows
from haute._types import GraphNode, NodeData, SubmodelEndpoint
from haute._validation_error import HauteValidationError
from haute.errors import (
    BatchSourceAmbiguousError,
    ExecutionError,
    HauteError,
    PreambleError,
    mark_failing_node,
)
from haute.graph_utils import (
    NodeType,
    PipelineGraph,
    _prune_live_switch_edges,
    ancestors,
)
from haute.schemas import (
    ColumnInfo,
    ExecutionMetricsPayload,
    NodeResult,
    PortPreview,
    SchemaWarning,
    WriteOutputResponse,
)

logger = get_logger(component="executor")

# Validate the registry at executor-import time so every production code
# path that executes a graph — preview, trace, deploy scoring, training,
# the optimiser — trips the missing-builder check, not just the codegen
# path.  ``ensure_registry_ready`` is idempotent: subsequent calls from
# ``haute.codegen`` hit the ``sys.modules`` cache and the validator
# short-circuits on an already-populated registry.
ensure_registry_ready()

# ── Default constants ─────────────────────────────────────────────
_MAX_PREVIEW_ROWS = 10_000  # safety cap for execute_graph JSON payload


PREVIEW_CACHE_MAX_BYTES = int_env(
    "HAUTE_PREVIEW_CACHE_MAX_BYTES",
    64 * 1024 * 1024,
)
"""Maximum retained bytes for materialized preview DataFrames."""
PREVIEW_MAX_CELLS = int_env("HAUTE_PREVIEW_MAX_CELLS", 50_000)
"""Maximum cells converted to JSON rows for a single node preview."""
PREVIEW_INITIAL_COLUMN_LIMIT = int_env(
    "HAUTE_PREVIEW_INITIAL_COLUMN_LIMIT",
    200,
)
"""Maximum first-click preview columns when the frontend has no cached schema."""

# Lock to prevent concurrent module eviction + re-import in _compile_preamble.
# Without this, two threads (e.g. preview + estimate) can race: one evicts
# "utility" from sys.modules while the other is mid-import, causing a KeyError
# inside importlib._bootstrap._load_unlocked.
_preamble_lock = threading.Lock()

# ``sys.modules`` and the ``utility`` finder's binding are process-global.  A
# compile holds ``_preamble_lock`` for the full bind/eviction/import/exec window,
# so no other compile rebinds the finder or evicts ``utility`` while a preamble is
# paused between them.
#
# Hot cache hits must NOT pass through this lock (pinned by
# ``test_hot_cache_hit_does_not_wait_for_import_lock``): a slow preamble exec
# holding the lock for seconds must not stall unrelated hot-path scoring.
# At the same time, cache population must be single-flight (pinned by
# ``test_concurrent_compiles_do_not_double_evaluate``): ``functools.lru_cache``
# is thread-safe at the lookup level but does NOT serialise the wrapped
# function — two threads that both miss would each exec the preamble and each
# return their own distinct namespace dict (CPython returns the caller's own
# result rather than re-reading the cache).  Both invariants are delivered by
# storing per-key ``_PreambleCell`` slots in the ``lru_cache`` and computing
# the namespace into the cell under ``_preamble_lock`` with a double-check —
# see ``_compile_preamble``.


class PreviewProjectionError(HauteValidationError):
    """Requested preview columns cannot be projected from the target DataFrame."""


class DataOutputDestinationExistsError(FileExistsError):
    """A Data Output destination exists and replacement was not authorised."""

    def __init__(self, display_path: str):
        self.display_path = display_path
        super().__init__(f"Output destination already exists: {display_path}")


class DataOutputPublicationError(RuntimeError):
    """A create-only Data Output publication could not be completed safely."""

    def __init__(self, display_path: str):
        self.display_path = display_path
        super().__init__(
            "Could not publish output without replacing an existing destination: "
            f"{display_path}. Choose a destination on a filesystem that supports "
            "atomic create-only publication."
        )


class DataOutputDurabilityError(RuntimeError):
    """A Data Output was published, but its directory durability could not be confirmed."""

    def __init__(self, display_path: str):
        self.display_path = display_path
        super().__init__(
            f"Output was published to {display_path}, but storage durability could "
            "not be confirmed. Verify the file before retrying."
        )


@dataclass(frozen=True, slots=True)
class PreparedDataOutput:
    """Pickle-safe file-stage manifest or completed transactional result."""

    response: WriteOutputResponse
    project_root: str
    display_path: str
    final_path: str | None  # pragma: no mutate
    staging_path: str | None  # pragma: no mutate
    overwrite: bool
    size_bytes: int | None = None  # pragma: no mutate
    sha256: str | None = None  # pragma: no mutate
    transactional: bool = False


def validate_prepared_data_output_identity(
    prepared: PreparedDataOutput,
    *,  # pragma: no mutate
    project_root: str | Path,  # pragma: no mutate
    display_path: str,
    final_path: str | Path | None,  # pragma: no mutate
    staging_path: str | Path | None,  # pragma: no mutate
    overwrite: bool,
    transactional: bool,
) -> None:
    """Require a worker manifest to match the parent's selected destination.

    This deliberately compares the serialized path fields before constructing
    ``Path`` instances from worker-controlled values. The parent has already
    canonicalised its own paths; a differing child manifest is invalid rather
    than an alternative destination to validate or clean up.
    """
    if not isinstance(prepared, PreparedDataOutput):
        raise TypeError("prepared must be a PreparedDataOutput")

    expected_root = str(Path(project_root).resolve())
    expected_final = None if final_path is None else str(Path(final_path).resolve())
    expected_staging = None if staging_path is None else str(Path(staging_path).resolve())
    expected_fields = (
        ("project_root", expected_root),
        ("display_path", display_path),
        ("final_path", expected_final),
        ("staging_path", expected_staging),
    )
    for field, expected in expected_fields:
        actual = getattr(prepared, field)
        if expected is None:
            if actual is not None:
                raise ValueError(f"prepared output {field} does not match the parent request")
        elif not isinstance(actual, str) or actual != expected:
            raise ValueError(f"prepared output {field} does not match the parent request")

    for field, expected_flag in (("overwrite", overwrite), ("transactional", transactional)):
        actual = getattr(prepared, field)
        if type(actual) is not bool or actual is not expected_flag:
            raise ValueError(f"prepared output {field} does not match the parent request")


_IS_WINDOWS = os.name == "nt"
_WINDOWS_OUTPUT_SYNC_RETRY_DELAYS = (0.05, 0.1, 0.2, 0.4, 0.8)


def _exec_preamble_namespace(preamble: str) -> dict[str, Any]:
    ns = safe_globals(pl=pl)
    base_keys = set(ns.keys())
    try:
        with project_code_module(ns):
            # Single dict = shared globals.
            exec(compile_project_code(preamble, filename=PREAMBLE_FILENAME), ns)
    except Exception as exc:
        # Report the innermost line of the project's own code: a utility module's,
        # else the preamble's. A library frame is neither, wherever it lives.
        import traceback as _tb
        from pathlib import Path as _Path

        source_line: int | None = None  # pragma: no mutate
        source_file: str | None = None  # pragma: no mutate

        # SyntaxError carries .filename and .lineno directly
        if isinstance(exc, SyntaxError) and exc.filename:
            source_file = exc.filename
            source_line = exc.lineno

        if source_file is None and exc.__traceback__:
            for frame in reversed(_tb.extract_tb(exc.__traceback__)):
                if frame.filename == PREAMBLE_FILENAME:
                    source_file = frame.filename
                    source_line = frame.lineno
                    break
                if is_bound_utility_file(frame.filename):
                    source_line = frame.lineno
                    source_file = frame.filename
                    break

        msg = f"Import/preamble error: {exc}"
        if source_file and source_file != PREAMBLE_FILENAME:
            try:
                rel: str | Path = _Path(source_file).relative_to(current_project().root)
            except ValueError:
                rel = source_file
            msg = f"Error in {rel} line {source_line}: {exc}"
        elif source_line:
            msg = f"Preamble line {source_line}: {exc}"

        raise PreambleError(msg, source_line=source_line) from exc

    return {k: v for k, v in ns.items() if k not in base_keys}


# Cache compiled preamble results by (content, pipeline_dir, execution
# fingerprint) so unchanged preambles (common during training / optimiser
# runs where the preamble doesn't change between invocations) skip the
# expensive module eviction + re-import cycle.  ``functools.lru_cache`` is
# C-implemented, gives O(1) eviction, and ships with ``cache_info()``
# diagnostics for free.


class _PreambleCell:
    """Single-flight slot for one preamble cache key.

    The ``lru_cache`` stores one cell per key (so eviction, ``cache_info``
    and ``cache_clear`` bookkeeping stay stdlib); the compiled namespace is
    computed INTO the cell under ``_preamble_lock`` with a double-check, so
    all concurrent first-callers of a key observe the same dict.  ``ns`` is
    ``None`` until the first successful compile; a failed compile leaves it
    ``None`` so the next call retries (matching lru_cache's
    exceptions-are-not-cached semantics, at the cost of the failed key
    occupying a cache slot until evicted).
    """

    __slots__ = ("ns",)

    def __init__(self) -> None:
        self.ns: dict[str, Any] | None = None  # pragma: no mutate


# Guards cell creation only — held for a cache lookup / tiny allocation,
# never during validation or exec, so hot hits can't stall behind a slow
# compile.  Needed because lru_cache does not serialise the wrapped factory:
# without it, two threads missing the same key could each mint their own
# cell and the single-flight guarantee would be lost one level up.
_preamble_cells_guard = threading.Lock()


@functools.lru_cache(maxsize=128)
def _compile_preamble_cached(
    preamble: str,
    project_root: str,
    pipeline_dir_str: str | None,  # pragma: no mutate
    _execution_fingerprint: str,
) -> _PreambleCell:
    """Cache-facing worker — returns the per-key single-flight cell.

    Keyed on ``(preamble, project_root, pipeline_dir_str, _execution_fingerprint)``
    so different pipelines sharing an identical preamble text but different
    utility contents still get distinct cache slots when callers request
    dependency refresh.

    ``pipeline_dir_str`` is a normalised ``str`` (or ``None``) rather than a
    ``Path`` so that ``lru_cache``'s hash lookup produces the same key for
    ``Path("/x")`` and ``"/x"`` — normalisation happens at the public
    entry point.

    Callers must hold ``_preamble_cells_guard`` (see ``_compile_preamble``).
    """
    return _PreambleCell()


#: The ``utility`` generation (:func:`haute._cache.utility_generation`) whose modules
#: ``sys.modules`` may hold: the one the last compile or cache hit loaded, or put the
#: modules aside for. Read and written under ``_preamble_lock``.
_loaded_utility_generation: str | None = None


def _align_loaded_utility(
    pipeline_dir_str: str | None,  # pragma: no mutate
    project_root: str,
    generation: str,
) -> None:
    """Bind the finder to this project and, when the binding or the ``utility`` generation
    changed, put aside every loaded ``utility`` module. Caller holds ``_preamble_lock``.

    Whatever imports ``utility`` (the preamble, a node's code, a helper while Polars
    collects), it then loads the files of *generation*: a cached namespace taken at one
    generation never runs beside modules loaded at another, as after an edit undone
    (A, then B, then A again). The next import loads the source again, which the
    finder's loader always compiles, so no bytecode from before a change can stand in.
    Modules are put aside only when the generation moves, never for a preamble edit alone.
    """
    global _loaded_utility_generation
    rebound = bind_project_utility(pipeline_dir_str, project_root=project_root)
    if rebound or _loaded_utility_generation != generation:
        evict_utility_modules()
        _loaded_utility_generation = generation


def _forget_loaded_utility() -> None:
    """For a pipeline with no ``utility`` (or no project): unbind the finder and put aside
    every loaded ``utility`` module, so neither a removed package nor another pipeline's
    folder runs under an identity that signs no ``utility``; the next import fails as it
    would in a fresh process."""
    global _loaded_utility_generation
    if _loaded_utility_generation is None and not project_utility_bound():
        return
    with _preamble_lock:
        unbind_project_utility()
        evict_utility_modules()
        _loaded_utility_generation = None


def _compile_preamble_into_cell(
    preamble: str,
    project_root: str,
    pipeline_dir_str: str | None,  # pragma: no mutate
    generation: str,
) -> dict[str, Any]:
    """Compile preamble bytes into a namespace. Caller holds ``_preamble_lock``.

    The lock covers the entire bind/eviction/import/exec window. Even preambles
    without literal import statements execute with the ordinary ``__import__``
    and can consult process-global import state.
    """
    if preamble.strip():
        validate_user_code(preamble)
    _align_loaded_utility(pipeline_dir_str, project_root, generation)
    return _exec_preamble_namespace(preamble) if preamble.strip() else {}


def _compile_preamble(
    preamble: str,
    *,  # pragma: no mutate
    pipeline_dir: str | Path | None = None,  # pragma: no mutate
    memo: GraphFingerprintMemo | None = None,  # pragma: no mutate
    execution_fingerprint: str | None = None,  # pragma: no mutate
) -> dict[str, Any]:
    """Compile user-defined preamble code into a namespace dict.

    The preamble (helper functions, constants, lambdas) is defined at the
    top of a pipeline file between imports and the first
    ``@pipeline.<type>`` decorator.  This compiles it once and returns a
    dict of bindings that can be injected into ``_exec_user_code`` via
    ``extra_ns``.

    Uses a single dict for globals/locals so preamble functions can call
    each other (they share the same ``__globals__``).

    When *execution_fingerprint* is ``None`` (default), dependency fingerprints are
    recomputed before lookup so edits to utility modules in the GUI are
    picked up without clearing unrelated cached preambles. Unchanged
    preamble/utility inputs reuse the cached namespace. An operation that runs
    many chunks resolves the fingerprint once at admission and passes it to every
    call so chunks share one namespace without re-hashing; the next operation
    resolves a fresh fingerprint; there is no process-lifetime marker.

    Caching diagnostics are exposed directly on this function via
    ``_compile_preamble.cache_info()`` and ``_compile_preamble.cache_clear()``
    — delegating to the underlying ``functools.lru_cache`` wrapper.

    Raises ``PreambleError`` with a human-readable message and optional
    source line number when the preamble fails to execute (e.g. a utility
    module has a NameError).
    """
    preamble = preamble or ""
    # Normalise pipeline_dir to a string at the boundary so lru_cache's
    # argument-hashing treats ``Path("/x")`` and ``"/x"`` identically.
    pipeline_dir_str: str | None = None  # pragma: no mutate
    if pipeline_dir is not None:
        pipeline_dir_str = str(Path(pipeline_dir).resolve())

    if execution_fingerprint is None:
        execution_fingerprint = preamble_execution_fingerprint(
            preamble,
            pipeline_dir=pipeline_dir_str,
            memo=memo,
        )
    # No preamble and no ``utility`` (or no project to bind one from): no project code,
    # so nothing to bind or compile.
    if execution_fingerprint is None or (not preamble.strip() and installed_project() is None):
        if preamble.strip():
            raise RuntimeError("non-empty preamble did not produce an execution fingerprint")
        _forget_loaded_utility()
        return {}

    # ``utility`` is found beside the pipeline file (e.g. inside a ``rating/``
    # subfolder), then in the project root (``haute._project_imports``); both
    # are part of the cache key, as two projects can share a preamble's text.
    project_root = str(current_project().root)
    generation = utility_generation(execution_fingerprint)

    # Cell lookup under its own tiny guard (never held during exec), so a
    # hot hit returns without touching ``_preamble_lock`` — a slow compile
    # in another thread cannot stall it.
    with _preamble_cells_guard:
        cell = _compile_preamble_cached(
            preamble,
            project_root,
            pipeline_dir_str,
            execution_fingerprint,
        )
    ns = cell.ns
    if ns is not None:
        # A cached namespace's deferred ``utility`` imports run when the frame is
        # collected, so they must find this project's package, at the generation the
        # namespace was taken at, even when another compile bound the finder or loaded
        # another generation since. A process serves one project at a time.
        if _loaded_utility_generation != generation or not utility_bound_to(
            pipeline_dir_str, project_root=project_root
        ):
            with _preamble_lock:
                _align_loaded_utility(pipeline_dir_str, project_root, generation)
        return ns

    # Single-flight population: first caller compiles under ``_preamble_lock``
    # (which also serialises the process-global finder binding and sys.modules
    # eviction); concurrent first-callers block, re-check, and return the
    # SAME dict the winner stored — never a second exec producing a
    # semantically-equal-but-distinct namespace.
    with _preamble_lock:
        if cell.ns is None:
            cell.ns = _compile_preamble_into_cell(
                preamble, project_root, pipeline_dir_str, generation
            )
        return cell.ns


# Expose the cache diagnostics (``cache_info``, ``cache_clear``) directly on
# the public wrapper so callers and tests can inspect the cache without
# having to know about the internal ``_compile_preamble_cached`` symbol.
# Using ``cast`` keeps mypy happy about attaching non-standard attributes
# to a plain function.
_compile_preamble.cache_info = _compile_preamble_cached.cache_info  # type: ignore[attr-defined]
_compile_preamble.cache_clear = _compile_preamble_cached.cache_clear  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# Preview cache — same principle as the trace cache in trace.py.
# The pipeline doesn't change between node clicks — only the target node
# changes.  Cache the materialized DataFrames so clicking different nodes
# is instant instead of re-executing model scoring on 678K rows each time.
# ---------------------------------------------------------------------------


def _estimate_preview_cache_entry_bytes(entry: dict[str, Any]) -> int:
    """Estimate retained bytes for a preview cache entry.

    Preview entries intentionally cache materialized Polars DataFrames.
    Polars exposes a deterministic retained-size estimate for those
    frames, and unexpected payload shapes fail loudly so accounting
    regressions cannot hide behind a default weight.

    Multi-frame emit (MULTI_FRAME_PLAN commit 4): an apiInput source can
    return ``dict[port_name, DataFrame]`` rather than a single DataFrame.
    The dict's values are accounted individually so the whole bundle's
    retained size lands in the cache budget.
    """
    outputs = entry.get("eager_outputs", {})
    if not isinstance(outputs, dict):
        raise TypeError("preview cache entry eager_outputs must be a dict")

    def _size_of_frame(value: Any, node_id: str) -> int:
        if not isinstance(value, pl.DataFrame):
            raise TypeError(
                "preview cache size accounting expected Polars DataFrame "
                f"for node {node_id!r}, got {type(value).__name__}"
            )
        from haute._frame_bytes import frame_bytes

        return frame_bytes(value)

    total = 0
    for node_id, value in outputs.items():
        if isinstance(value, dict):
            for port_label, port_frame in value.items():
                total += _size_of_frame(port_frame, f"{node_id}.{port_label}")
        else:
            total += _size_of_frame(value, node_id)
    return total


def _preview_row_limit_for_width(max_preview_rows: int, column_count: int) -> int:
    """Return the row limit that keeps preview JSON conversion bounded."""
    if max_preview_rows < 0:
        raise ValueError(f"max_preview_rows must be >= 0, got {max_preview_rows}")
    if column_count < 0:
        raise ValueError(f"column_count must be >= 0, got {column_count}")
    if PREVIEW_MAX_CELLS < 1:
        raise RuntimeError(f"PREVIEW_MAX_CELLS must be >= 1, got {PREVIEW_MAX_CELLS}")
    if column_count == 0:
        return max_preview_rows
    return min(max_preview_rows, PREVIEW_MAX_CELLS // column_count)


def _frame_preview(
    node_data: NodeData,
    df: pl.DataFrame,
    requested_preview_columns: list[str] | None,
    max_preview_rows: int,
) -> tuple[list[dict[str, Any]], list[str], int | None]:
    """A frame's preview rows, the columns they hold and the row limit they were cut to:
    the requested columns, else the node's, as many rows as the width allows, an OUTPUT
    node's as the response document it assembles."""
    preview_columns = _preview_projection_columns(
        df, _normalise_requested_preview_columns(node_data, df, requested_preview_columns)
    )
    preview_row_limit = _preview_row_limit_for_width(max_preview_rows, len(preview_columns))
    preview_frame = df.select(preview_columns).head(preview_row_limit)
    render = _PREVIEW_ROWS[node_data.nodeType]
    return render(preview_frame), preview_columns, preview_row_limit


def _frame_rows(frame: pl.DataFrame) -> list[dict[str, Any]]:
    """A frame's preview rows, each datetime, time and duration value its exact text, so a
    value below a microsecond shows all nine digits and a trace finds its row by it."""
    return exact_rows(frame)


#: How each node type's preview frame becomes its preview rows. The OUTPUT node
#: carries the assembled response document (struct columns, ragged → null-filled),
#: rendered as the pruned JSON so the canvas preview shows the real shape; every
#: other type's rows are its frame's.
_PREVIEW_ROWS: Mapping[NodeType, Callable[[pl.DataFrame], list[dict[str, Any]]]] = node_type_table(
    "preview rows",
    {
        NodeType.API_INPUT: _frame_rows,
        NodeType.WORKBENCH_INPUT: _frame_rows,
        NodeType.WORKBENCH_OUTPUT: _frame_rows,
        NodeType.DATA_INPUT: _frame_rows,
        NodeType.DATA_OUTPUT: _frame_rows,
        NodeType.POLARS: _frame_rows,
        NodeType.EDGE_JOIN: _frame_rows,
        NodeType.MODEL_SCORE: _frame_rows,
        NodeType.BANDING: _frame_rows,
        NodeType.RATING_STEP: _frame_rows,
        NodeType.OUTPUT: render_output_document,
        NodeType.EXPLORE: _frame_rows,
        NodeType.EXTERNAL_FILE: _frame_rows,
        NodeType.LIVE_SWITCH: _frame_rows,
        NodeType.MODELLING: _frame_rows,
        NodeType.OPTIMISER: _frame_rows,
        NodeType.SCENARIO_EXPANDER: _frame_rows,
        NodeType.OPTIMISER_APPLY: _frame_rows,
        NodeType.CONSTANT: _frame_rows,
        NodeType.SUBMODEL: _frame_rows,
        NodeType.SUBMODEL_PORT: _frame_rows,
    },
)


def _preview_projection_columns(
    df: pl.DataFrame,
    requested_preview_columns: list[str] | None,  # pragma: no mutate
) -> list[str]:
    if requested_preview_columns is None:
        return list(df.columns)
    if not requested_preview_columns:
        raise PreviewProjectionError("requested_preview_columns must contain at least one column")

    projected: list[str] = []
    seen: set[str] = set()
    for column in requested_preview_columns:
        if not column:
            raise PreviewProjectionError("requested_preview_columns cannot contain empty names")
        if column in seen:
            continue
        seen.add(column)
        projected.append(column)

    missing = [column for column in projected if column not in df.columns]
    if missing:
        raise PreviewProjectionError(
            "Requested preview column(s) not found on target: " + ", ".join(missing)
        )
    return projected


_OPTIMISER_APPLY_DEFAULT_VALUE_COLUMNS = frozenset({"optimal_scenario_value", "optimised_factor"})

#: Whether a preview request may name a node type's value column by its default name
#: when its config renames it (an Optimiser Apply's ``optimised_value_column``).
_ALIASES_PREVIEW_VALUE_COLUMN: Mapping[NodeType, bool] = node_type_table(
    "preview value-column aliases",
    {
        NodeType.API_INPUT: False,
        NodeType.WORKBENCH_INPUT: False,
        NodeType.WORKBENCH_OUTPUT: False,
        NodeType.DATA_INPUT: False,
        NodeType.DATA_OUTPUT: False,
        NodeType.POLARS: False,
        NodeType.EDGE_JOIN: False,
        NodeType.MODEL_SCORE: False,
        NodeType.BANDING: False,
        NodeType.RATING_STEP: False,
        NodeType.OUTPUT: False,
        NodeType.EXPLORE: False,
        NodeType.EXTERNAL_FILE: False,
        NodeType.LIVE_SWITCH: False,
        NodeType.MODELLING: False,
        NodeType.OPTIMISER: False,
        NodeType.SCENARIO_EXPANDER: False,
        NodeType.OPTIMISER_APPLY: True,
        NodeType.CONSTANT: False,
        NodeType.SUBMODEL: False,
        NodeType.SUBMODEL_PORT: False,
    },
)


def _normalise_requested_preview_columns(
    node_data: NodeData,
    df: pl.DataFrame,
    requested_preview_columns: list[str] | None,  # pragma: no mutate
) -> list[str] | None:  # pragma: no mutate
    if requested_preview_columns is None:
        return None
    if not _ALIASES_PREVIEW_VALUE_COLUMN[node_data.nodeType]:
        return requested_preview_columns

    configured_column = node_data.config.get("optimised_value_column", "")
    if (
        not configured_column
        or configured_column in _OPTIMISER_APPLY_DEFAULT_VALUE_COLUMNS
        or configured_column not in df.columns
    ):
        return requested_preview_columns

    return [
        configured_column
        if column in _OPTIMISER_APPLY_DEFAULT_VALUE_COLUMNS and column not in df.columns
        else column
        for column in requested_preview_columns
    ]


def _normalise_requested_preview_columns_for_execution(
    node_data: NodeData,
    requested_preview_columns: list[str] | None,  # pragma: no mutate
) -> list[str] | None:  # pragma: no mutate
    """Normalise request aliases before eager projection has a DataFrame.

    ``_normalise_requested_preview_columns`` can inspect the collected
    target frame.  The eager executor needs an earlier, schema-only seed, so
    it applies only config-derived aliases whose target names are explicit.
    """
    if requested_preview_columns is None:
        return None
    if not _ALIASES_PREVIEW_VALUE_COLUMN[node_data.nodeType]:
        return requested_preview_columns

    configured_column = node_data.config.get("optimised_value_column", "")
    if not configured_column or configured_column in _OPTIMISER_APPLY_DEFAULT_VALUE_COLUMNS:
        return requested_preview_columns

    columns: list[str] = []
    seen: set[str] = set()
    for column in requested_preview_columns:
        candidates = (
            (column, configured_column)
            if column in _OPTIMISER_APPLY_DEFAULT_VALUE_COLUMNS
            else (column,)
        )
        for candidate in candidates:
            if candidate in seen:
                continue
            seen.add(candidate)
            columns.append(candidate)
    return columns


def _preview_required_columns_by_node(
    graph: PipelineGraph,
    target_node_id: str | None,  # pragma: no mutate
    requested_preview_columns: list[str] | None,  # pragma: no mutate
) -> dict[str, list[str]] | None:  # pragma: no mutate
    """Return eager projection seeds for a target preview-column request."""
    if target_node_id is None or requested_preview_columns is None:
        return None
    if not requested_preview_columns:
        raise PreviewProjectionError("requested_preview_columns must contain at least one column")
    if any(not isinstance(column, str) or not column for column in requested_preview_columns):
        raise PreviewProjectionError("requested_preview_columns cannot contain empty names")

    node = graph.node_map.get(target_node_id)
    if node is None:
        return None

    columns = _normalise_requested_preview_columns_for_execution(
        node.data,
        requested_preview_columns,
    )
    if not columns:
        return None
    return {target_node_id: columns}


def _cache_has_required_materialization(
    *,  # pragma: no mutate
    graph: PipelineGraph,
    target_node_id: str | None,  # pragma: no mutate
    requested_preview_columns: list[str] | None,  # pragma: no mutate
    required_materialized_nodes: set[str],
    materialize_column_limits_by_node: dict[str, int] | None,  # pragma: no mutate
    cached_outputs: dict[str, pl.DataFrame | dict[str, pl.DataFrame]],  # pragma: no mutate
    cached_output_columns: dict[str, list[tuple[str, str]]],
) -> bool:
    node_map = graph.node_map
    column_limits = materialize_column_limits_by_node or {}
    for node_id in required_materialized_nodes:
        df = cached_outputs.get(node_id)
        if df is None:
            return False
        if isinstance(df, dict):
            # A multi-frame producer is cached as ``dict[label, DataFrame]`` —
            # every frame is fully materialised, with no flat column projection
            # to validate (the per-frame ``columns`` is empty and the requested
            # frame is selected at serialisation time). Its presence alone
            # satisfies the materialisation requirement; the column-subset
            # check below assumes a single DataFrame and would raise on a dict.
            continue
        full_columns = [name for name, _dtype in cached_output_columns.get(node_id, [])]

        if requested_preview_columns is not None and node_id == target_node_id:
            node = node_map.get(node_id)
            if node is None:
                return False
            try:
                required_columns = _preview_projection_columns(
                    df,
                    _normalise_requested_preview_columns(
                        node.data,
                        df,
                        requested_preview_columns,
                    ),
                )
            except PreviewProjectionError:
                return False
        elif node_id in column_limits and full_columns:
            required_columns = full_columns[: column_limits[node_id]]
        else:
            required_columns = full_columns or list(df.columns)

        if not set(required_columns) <= set(df.columns):
            return False
    return True


_preview_cache: LRUCache[str, dict[str, Any]] = LRUCache(
    max_size=8,
    max_bytes=PREVIEW_CACHE_MAX_BYTES,
    size_of=_estimate_preview_cache_entry_bytes,
)


def _extract_column_refs(
    config: dict[str, Any],
) -> set[str]:
    """Extract column names referenced in a node's config.

    Only includes columns that are READ from upstream (not created/output columns).
    Returns an empty set for configs with no column references.
    """
    refs: set[str] = set()

    for col in config.get("selected_columns", []) or []:
        if isinstance(col, str) and col:
            refs.add(col)

    # target, weight, offset: str — on modelling nodes
    for key in ("target", "weight", "offset"):
        val = config.get(key, "")
        if isinstance(val, str) and val:
            refs.add(val)

    # feature_columns: list[str] — on modelling nodes
    for col in config.get("feature_columns", []) or []:
        if isinstance(col, str) and col:
            refs.add(col)

    # banding: factors is a list of dicts, each with a 'column' key
    for factor in config.get("factors", []) or []:
        col = factor.get("column", "") if isinstance(factor, dict) else ""
        if isinstance(col, str) and col:
            refs.add(col)

    # rating steps: tables is a list of dicts, each with a 'factors' key (list of str)
    for table in config.get("tables", []) or []:
        if not isinstance(table, dict):
            continue
        for col in table.get("factors", []) or []:
            if isinstance(col, str) and col:
                refs.add(col)

    # Exclude the output column: it is created, not read
    refs.discard(config.get("output_column", ""))

    return refs


def _result_order_for_target(
    graph: PipelineGraph,
    order: list[str],
    target_node_id: str | None,  # pragma: no mutate
    source: str,
) -> list[str]:
    """Return node IDs whose result payloads are relevant to this request."""
    if target_node_id is None:
        return order
    if target_node_id not in graph.node_map:
        return []

    edges = _prune_live_switch_edges(
        graph.edges,
        graph.node_map,
        source,
        submodels=graph.submodels,
    )
    needed = ancestors(target_node_id, edges, set(graph.node_map))
    return [nid for nid in order if nid in needed]


def _seeded_fingerprint(decision: SeedPlanDecision | None) -> str | None:  # pragma: no mutate
    """The seed generations a preview reads, for its cache key; ``None`` if it seeds none.

    A preview that seeds nothing computes the same data as one without a
    plan, so both are keyed alike.
    """
    if decision is None or not decision.seeds:
        return None
    return decision.fingerprint


def _preview_entry_is_current(
    entry: Mapping[str, Any],
    plan: SeedPlan,
    graph: PipelineGraph,
    *,
    source: str,
) -> bool:
    """Whether every generation a cached preview lists is still the one its point reads.

    Each is leased for the rest of this request, so a hit never hands the
    trace a generation that is gone. A retired or missing generation, one
    that is no longer its identity's latest, or an identity the graph no
    longer produces at that point is a miss. Corruption and every other
    storage failure propagate as the store's error, as a direct read would.
    """
    generations: tuple[ReadGeneration, ...] = tuple(entry.get("seed_plan", ()))
    if not generations:
        return True
    resolver = DataPointResolver(graph, source=source, store=plan.store)
    for generation in generations:
        signature = resolver.node_output_signature(generation.node_id)
        slot = resolver.node_output_slot(generation.node_id)
        if slot.identity(signature).digest != generation.identity.digest:
            return False
        try:
            plan.hold_generation(generation.identity, generation.generation_id)
        except SourceCacheGenerationMissingError:
            return False
        latest = plan.store.latest_generation(generation.identity)
        if latest is None or latest.generation_id != generation.generation_id:
            return False
    return True


def _submodel_schema_warnings(
    graph: PipelineGraph,
    result_order: Sequence[str],
    output_columns: dict[str, list[tuple[str, str]]],
    frame_columns: dict[tuple[str, str], list[tuple[str, str]]],
    errors: dict[str, str],
    *,
    source: str,
    execution_context: ExecutionContext | None = None,
) -> dict[str, list[SchemaWarning]]:
    """Compare shared public inputs, resolving unvisited lineages without rows."""
    if not graph._submodel_shared_bindings:
        return {}
    columns = dict(output_columns)
    frames = dict(frame_columns)
    failures = dict(errors)
    resolved = set(columns) | set(failures)
    schema_errors = (ValueError, OSError, pl.exceptions.PolarsError, HauteError)
    preamble_ns: dict[str, Any] | None = None
    preamble_error: Exception | None = None

    def column_names(endpoint: SubmodelEndpoint) -> set[str]:
        nonlocal preamble_ns, preamble_error
        node_id, handle = endpoint.node_id, endpoint.handle_id
        node = graph.node_map[node_id]
        if node_id not in resolved:
            if preamble_error is not None:
                raise preamble_error
            if preamble_ns is None:
                try:
                    preamble_ns = _compile_preamble(
                        graph.preamble or "", pipeline_dir=graph_pipeline_dir(graph)
                    )
                except schema_errors as exc:
                    # Each affected input reports the same failed compilation.
                    preamble_error = exc
                    raise
            with recording_schema_tiers():
                walked = walk_graph(
                    graph,
                    _build_node_fn,
                    policy=CollectPolicy.display(collect=(), record_failures=True),
                    target_node_id=node_id,
                    preamble_ns=preamble_ns,
                    source=source,
                    schema_only=True,
                    execution_context=execution_context,
                )
            # Keep the original walk's schemas authoritative, including empty schemas.
            for nid, schema in walked.output_columns.items():
                columns.setdefault(nid, schema)
            for key, schema in walked.frame_columns.items():
                frames.setdefault(key, schema)
            failures.update(walked.errors)
            resolved.update(walked.run_order)
        if str(node.data.nodeType) in REQUEST_INPUT_KINDS:
            declared = _declared_api_input_frame_schema_items(node)
            if handle is None or handle not in declared:
                raise ValueError(
                    f"Input source {node_display_name(graph, node_id)!r} has no frame "
                    f"{handle!r}; select a declared frame."
                )
            if node_id in columns:
                return {name for name, _ in declared[handle]}
        elif handle is not None and (node_id, handle) in frames:
            return {name for name, _ in frames[node_id, handle]}
        elif not any(nid == node_id for nid, _ in frames) and node_id in columns:
            return {name for name, _ in columns[node_id]}
        detail = failures.get(node_id)
        if detail is None:
            detail = f"No schema for frame {handle!r}; check the source's output binding."
        raise ValueError(
            f"Cannot resolve schema of {node_display_name(graph, node_id)!r}: {detail}"
        )

    warnings: dict[str, list[SchemaWarning]] = {}
    reached = {runtime_instance_id(node_id) for node_id in result_order}
    for instance_id, shared in graph._submodel_shared_bindings.items():
        if instance_id not in reached:
            continue
        warnings[instance_id] = []
        for name, binding in shared.items():
            try:
                missing = column_names(binding.owner) - column_names(binding.instance)
            except schema_errors as exc:
                warnings[instance_id].append(
                    SchemaWarning(input=name, status="unavailable", detail=str(exc))
                )
            else:
                warnings[instance_id].extend(
                    SchemaWarning(input=name, column=column, status="missing")
                    for column in sorted(missing)
                )
    return warnings


@model_resolution_scope()
def execute_graph(
    graph: PipelineGraph,
    target_node_id: str | None = None,  # pragma: no mutate
    row_limit: int | None = None,  # pragma: no mutate
    max_preview_rows: int = _MAX_PREVIEW_ROWS,
    source: str = "live",
    enforce_contracts: bool = True,  # pragma: no mutate
    *,  # pragma: no mutate
    target_preview_only: bool = False,
    requested_preview_columns: list[str] | None = None,  # pragma: no mutate
    include_schema_metadata: bool = False,
    port_label: str | None = None,  # pragma: no mutate
    port_labels: Sequence[str] | None = None,
    execution_context: ExecutionContext | None = None,  # pragma: no mutate
    shared_snapshots: bool = False,
    staging_token: str | None = None,  # pragma: no mutate
    diagnose: bool = True,
) -> dict[str, NodeResult]:
    """Execute a graph and return per-node results.

    Uses eager single-pass execution with a bounded multi-entry lineage cache
    so switching between recently previewed nodes avoids redundant execution.

    Args:
        graph: React Flow graph with "nodes" and "edges".
        target_node_id: If set, only execute nodes up to (and including) this node.
        row_limit: If set, each collected node returns at most that many rows of
                   its own output (SQL ``LIMIT`` semantics); sources are never
                   capped, and Polars pushes the limit upstream only where the
                   result is unchanged.
        max_preview_rows: Max rows to include in the JSON preview payload.
        enforce_contracts: If ``True`` (the default), every node's column
            contract is asserted at the input and output boundaries, so
            contract violations surface as ``ContractMismatchError``.
            Pass ``False`` to run without the check — the benchmark
            uses this to measure overhead; production callers should
            leave it at the default.
        target_preview_only: If ``True`` and ``target_node_id`` is set,
            build JSON preview rows only for the requested target and omit
            downstream result payloads from broader cache hits. The GUI
            preview route uses this to avoid serialising unused cached
            DataFrames when switching from a downstream result panel back
            to an upstream table.
        include_schema_metadata: If ``True`` with ``target_preview_only``,
            include schema/status/timing metadata for relevant non-materialised
            ancestors while still building preview rows only for the target.
        port_label: For a multi-frame target (an apiInput emitting 2+ frames,
            stored as ``dict[label, DataFrame]`` in ``eager_outputs``), the
            frame whose rows/columns the flat ``columns`` / ``preview`` should
            reflect. Single-frame targets ignore it. Threaded into the preview
            cache key so each frame is a distinct cache entry.
        port_labels: Several frames of a multi-frame target, each previewed
            from the one run into the target's ``port_previews``, as
            ``port_label`` previews one; a label the target does not emit
            fails the target. Not in the cache key: every frame is computed
            and kept whichever are previewed.
        shared_snapshots: When set (the preview route) and caching is on in
            the project's pipeline settings, a target whose lineage
            ``preview_lineage_admitted`` accepts runs under a seed plan: it
            seeds from shared snapshots, captures its joins and
            materialisations into them, and records the generations its rows
            were computed from on the execution context
            (``preview_seed_plan``). Any other target runs as without it.
        staging_token: The token a plan stages its captures under, so a
            supervising process can discard what a killed worker left.
        diagnose: Re-plan a target-only preview's execution-strategy diagnostic
            from the frames it built (the default). ``False``, for a caller that
            reads no metrics (the preview route's ``canvas_details=False``), keeps
            the plan made before the run, still checking its boundaries were
            reached; its cache entry is marked undiagnosed, and a request that
            diagnoses runs again rather than take it.

    Returns:
        Dict mapping node_id → {
            "status": "ok" | "error",
            "row_count": int,
            "columns": [...],
            "preview": [...],
            "error": str | None,
        }
    """
    if not graph.nodes:
        return {}
    if execution_context is None:
        admitted_context = create_admitted_execution_context(
            operation="execute_graph",
            profile=ExecutionProfile.PREVIEW_EAGER,
        )
        try:
            return execute_graph(
                graph,
                target_node_id=target_node_id,
                row_limit=row_limit,
                max_preview_rows=max_preview_rows,
                source=source,
                enforce_contracts=enforce_contracts,
                target_preview_only=target_preview_only,
                requested_preview_columns=requested_preview_columns,
                include_schema_metadata=include_schema_metadata,
                port_label=port_label,
                port_labels=port_labels,
                execution_context=admitted_context,
                shared_snapshots=shared_snapshots,
                staging_token=staging_token,
                diagnose=diagnose,
            )
        finally:
            admitted_context.release_admission(preserve_primary_error=True)

    core = functools.partial(
        _execute_graph_core,
        graph,
        target_node_id,
        row_limit,
        max_preview_rows,
        source,
        enforce_contracts,
        target_preview_only=target_preview_only,
        requested_preview_columns=requested_preview_columns,
        include_schema_metadata=include_schema_metadata,
        port_label=port_label,
        port_labels=None if port_labels is None else tuple(port_labels),
        execution_context=execution_context,
        diagnose=diagnose,
    )
    execution_context.record_preview_seed_plan(())
    if not shared_snapshots or target_node_id is None or not graph.source_file:
        return core(snapshot_plan=None, seed_plan_request=None)
    # With caching off in the project's pipeline settings a preview neither
    # reads nor writes node-output snapshots: it runs without a plan.
    if not project_pipeline_settings().caching_enabled or not preview_lineage_admitted(
        graph, target_node_id, source=source
    ):
        return core(snapshot_plan=None, seed_plan_request=None)
    request = SeedPlanRequest(
        graph=graph,
        target_node_id=target_node_id,
        source=source,
        profile=ExecutionProfile.PREVIEW_EAGER,
        required_columns_by_node=_preview_required_columns_by_node(
            graph,
            target_node_id,
            requested_preview_columns,
        )
        or None,
        # The requested columns only say which to show first; one the
        # node no longer produces (a deselected column) is dropped, as
        # without a plan.
        best_effort_demand=True,
    )
    plan = open_seed_plan(
        request,
        execution_context=execution_context,
        staging_token=staging_token,
    )
    with plan:
        return core(snapshot_plan=plan, seed_plan_request=request)


def _execute_graph_core(
    graph: PipelineGraph,
    target_node_id: str | None,  # pragma: no mutate
    row_limit: int | None,  # pragma: no mutate
    max_preview_rows: int,
    source: str,
    enforce_contracts: bool,
    *,
    target_preview_only: bool,
    requested_preview_columns: list[str] | None,  # pragma: no mutate
    include_schema_metadata: bool,
    port_label: str | None,  # pragma: no mutate
    port_labels: tuple[str, ...] | None,
    execution_context: ExecutionContext,
    snapshot_plan: SeedPlan | None,  # pragma: no mutate
    seed_plan_request: SeedPlanRequest | None,  # pragma: no mutate
    diagnose: bool = True,
) -> dict[str, NodeResult]:
    """One preview execution, under its leased seed plan when it has one."""
    # The metrics address the nodes they name from the graph executed, also when a cached
    # answer is served without walking it, or the run fails before the walk.
    execution_context.provenance.record_node_addresses(graph)
    # Include enforce_contracts in the cache key so a toggle flips
    # between distinct cache slots instead of serving a stale entry
    # computed under a different enforcement mode.  Without this, the
    # contract-overhead benchmark measures cache-hit-vs-cache-hit.
    fingerprint_memo = GraphFingerprintMemo()
    preview_required_columns = _preview_required_columns_by_node(
        graph,
        target_node_id,
        requested_preview_columns,
    )

    def _plan_current_request() -> None:
        # Under a plan only what it builds is admitted and estimated, and the
        # estimates read its seeds' generations instead of their computation.
        scope: dict[str, Any] = (
            {
                "materialising_node_ids": snapshot_plan.decision.executed_node_ids,
                "estimation_graph": snapshot_plan.estimation_graph(graph),
            }
            if snapshot_plan is not None
            else {}
        )
        execution_facade.plan_execution_strategy(
            execution_facade.ProjectionRequest(
                graph=graph,
                target_node_id=target_node_id,
                profile=execution_context.profile,
                required_columns_by_node=preview_required_columns or None,
                source=source,
            ),
            execution_context=execution_context,
            **scope,
        )

    def _current_execution_strategy() -> execution_facade.ExecutionStrategyResult:
        strategy = execution_context.projection_plan
        if not isinstance(strategy, execution_facade.ExecutionStrategyResult):
            raise RuntimeError("preview execution completed without an execution strategy")
        return strategy

    preview_materialize_node_ids: frozenset[str] | None = (  # pragma: no mutate
        frozenset({target_node_id}) if target_preview_only and target_node_id is not None else None
    )
    preview_initial_column_limit = (
        PREVIEW_INITIAL_COLUMN_LIMIT
        if target_preview_only and target_node_id is not None and requested_preview_columns is None
        else None
    )
    preview_materialize_column_limits: dict[str, int] | None = (  # pragma: no mutate
        {target_node_id: preview_initial_column_limit}
        if target_node_id is not None and preview_initial_column_limit is not None
        else None
    )
    # Preparation runs before the runtime identity is computed, so a refreshed
    # generation's pointer is the one this preview entry is keyed by. A seed
    # plan was opened after preparing exactly the inputs its execution reads.
    if snapshot_plan is None:
        prepare_input_snapshots(
            lineage_preparation_order(graph, target_node_id, source),
            graph.node_map,
            profile=execution_context.profile,
            execution_context=execution_context,
            base_dir=preparation_base_dir(graph),
            schema_only=False,
        )
    # Read once: this key, and the key a capturing preview stores under after
    # it ran, describe the inputs as they were here, never a later read.
    runtime_identity = execution_facade.lineage_runtime_input_identity(
        graph,
        target_node_id=target_node_id,
        source=source,
        memo=fingerprint_memo,
    )

    def _cache_key(seeds: SeedPlanDecision | None) -> str:  # pragma: no mutate
        return execution_facade.preview_lineage_cache_key(
            graph,
            target_node_id=target_node_id,
            source=source,
            requested_columns=requested_preview_columns,
            initial_column_limit=preview_initial_column_limit,
            row_limit=row_limit,
            port_label=port_label,
            enforce_contracts=enforce_contracts,
            materialisation_scope="target_only" if target_preview_only else "full",
            memo=fingerprint_memo,
            runtime_input_identity=runtime_identity,
            seed_plan_fingerprint=_seeded_fingerprint(seeds),
        )

    fp = _cache_key(snapshot_plan.decision if snapshot_plan is not None else None)
    # Runtime inputs and source-selected lineage are fingerprinted inside
    # the shared factory, so unrelated graph state cannot invalidate this entry.
    errors: dict[str, str] = {}
    error_lines: dict[str, int] = {}
    avail_cols: dict[str, list[tuple[str, str]]] = {}
    output_cols: dict[str, list[tuple[str, str]]] = {}
    # Per-(node_id, port_label) name+dtype schema for multi-frame emitters,
    # carried so a non-materialised multi-frame ancestor exposes per-frame
    # columns without being collected. Survives a cache hit via the
    # ``frame_columns`` cache slot below.
    frame_cols: dict[tuple[str, str], list[tuple[str, str]]] = {}
    pinned_key: str | None = None
    read_generations: tuple[ReadGeneration, ...] = ()
    # A plan with captures computes data a pre-execution key never described:
    # it is stored only under the key its post-capture plan gives (below).
    captures_planned = snapshot_plan is not None and bool(snapshot_plan.decision.captures)

    def _post_capture_key() -> str | None:  # pragma: no mutate
        """The key a new request would now compute, if this execution's data answers it."""
        assert snapshot_plan is not None and seed_plan_request is not None
        now = execution_facade.lineage_runtime_input_identity(
            graph,
            target_node_id=target_node_id,
            source=source,
            memo=GraphFingerprintMemo(),
        )
        if now.digest != runtime_identity.digest:
            return None
        decision = resolve_seed_plan(seed_plan_request, store=snapshot_plan.store)
        read = {
            (generation.identity.digest, generation.generation_id)
            for generation in read_generations
        }
        if any(
            (seed.identity.digest, seed.generation_id) not in read
            for seed in decision.seeds.values()
        ):
            return None
        return _cache_key(decision)

    def _store_entry(entry: dict[str, Any]) -> None:
        nonlocal pinned_key
        entry["seed_plan"] = read_generations
        key = _post_capture_key() if captures_planned else fp
        if key is None:
            logger.info(
                "preview_cache_store_skipped",
                fingerprint=fp[:8],
                reason="post_capture_plan_not_read",
            )
            return
        # Pin the entry through result serialisation so it cannot be evicted
        # while the caller is still building the response. Full preview
        # entries may later be reused by trace; target-only entries
        # intentionally retain only the selected node.
        if _preview_cache.put(key, entry):
            _preview_cache.pin(key)
            pinned_key = key
        else:
            logger.info(
                "preview_cache_store_skipped",
                fingerprint=key[:8],
                reason="entry_exceeds_cache_budget",
            )

    def _execute(stage: str) -> tuple[Any, ...]:
        # Planning runs before the stage: what it raises names nodes from the graph.
        with naming_nodes_from(graph):
            _plan_current_request()
        with execution_context.stage(stage):
            return _eager_execute(
                graph,
                target_node_id,
                row_limit,
                source=source,
                enforce_contracts=enforce_contracts,
                fingerprint_memo=fingerprint_memo,
                required_columns_by_node=preview_required_columns,
                materialize_node_ids=preview_materialize_node_ids,
                materialize_column_limits_by_node=preview_materialize_column_limits,
                execution_context=execution_context,
                snapshot_plan=snapshot_plan,
                diagnose=diagnose,
            )

    # A hit serves the cached entry; anything else (a miss, or an entry that lacks a
    # node or column this request needs) executes the request and replaces it.
    with execution_context.stage("preview_cache_lookup"):
        cached = _preview_cache.get(fp)
        if (
            cached is not None
            and snapshot_plan is not None
            and not _preview_entry_is_current(cached, snapshot_plan, graph, source=source)
        ):
            # A generation the entry was computed from is gone or replaced.
            _preview_cache.evict_where(lambda key: key == fp)
            cached = None
    cache_satisfies_request = False
    if cached is not None:
        prev_outputs = cached["eager_outputs"]
        cached_order = cached["order"]
        required_materialized_nodes = (
            set(cached_order)
            if preview_materialize_node_ids is None
            else set(preview_materialize_node_ids)
        )
        cache_satisfies_request = (
            # An entry a run without diagnosis stored serves only another such run.
            (cached.get("diagnosed", True) or not diagnose)
            and (target_node_id is None or target_node_id in prev_outputs)
            and required_materialized_nodes <= set(prev_outputs)
            and _cache_has_required_materialization(
                graph=graph,
                target_node_id=target_node_id,
                requested_preview_columns=requested_preview_columns,
                required_materialized_nodes=required_materialized_nodes,
                materialize_column_limits_by_node=preview_materialize_column_limits,
                cached_outputs=prev_outputs,
                cached_output_columns=cached["output_columns"],
            )
        )
    if cached is not None and cache_satisfies_request:
        # Full cache hit — all required nodes already materialised
        with execution_context.stage("preview_cache_hit"):
            cached_strategy = cached.get("execution_strategy")
            if not isinstance(cached_strategy, execution_facade.ExecutionStrategyResult):
                raise RuntimeError("preview cache entry is missing its execution strategy")
            execution_context.projection_plan = cached_strategy
            logger.debug(
                "preview_cache_hit",
                fingerprint=fp[:8],
                target=target_node_id,
                cached_nodes=len(prev_outputs),
            )
            eager_outputs = prev_outputs
            order = cached_order
            errors = cached["errors"]
            timings = cached["timings"]
            memory_bytes = cached["memory_bytes"]
            error_lines = cached["error_lines"]
            avail_cols = cached["available_columns"]
            output_cols = cached["output_columns"]
            frame_cols = cached["frame_columns"]
            node_notes = cached["notes"]
            read_generations = tuple(
                replace(generation, kind="seeded") for generation in cached.get("seed_plan", ())
            )
    else:
        logger.debug(
            "preview_cache_miss",
            fingerprint=fp[:8],
            target=target_node_id,
            prev_fingerprint=(_preview_cache.most_recent_key or "")[:8],
            partial=cached is not None,
        )
        (
            raw_outputs,
            order,
            errors,
            timings,
            memory_bytes,
            error_lines,
            avail_cols,
            output_cols,
            frame_cols,
        ) = _execute("preview_cache_miss")
        eager_outputs = {k: v for k, v in raw_outputs.items() if v is not None}
        if snapshot_plan is not None:
            read_generations = snapshot_plan.read_generations(order)
        node_notes = execution_context.provenance.full_term_notes()
        _store_entry(
            {
                "eager_outputs": eager_outputs,
                "errors": errors,
                "order": order,
                "timings": timings,
                "memory_bytes": memory_bytes,
                "error_lines": error_lines,
                "available_columns": avail_cols,
                "output_columns": output_cols,
                "frame_columns": frame_cols,
                "notes": node_notes,
                "execution_strategy": _current_execution_strategy(),
                "diagnosed": diagnose,
            }
        )
    execution_context.record_preview_seed_plan(read_generations)

    try:
        node_map = graph.node_map
        if target_preview_only and not include_schema_metadata:
            result_order = (
                [target_node_id]
                if target_node_id is not None and target_node_id in node_map
                else []
            )
        elif target_preview_only:
            result_order = _result_order_for_target(graph, order, target_node_id, source)
        else:
            result_order = order
        preview_node_ids = (
            {target_node_id}
            if target_preview_only and target_node_id is not None
            else set(result_order)
        )

        def _column_infos_for_node(
            node_id: str,
            df: pl.DataFrame | None,  # pragma: no mutate
        ) -> tuple[list[ColumnInfo], list[ColumnInfo]]:
            # A bundle of frames records no flat schema of its own: one of its frames,
            # previewed, is read from the frame.
            full_output = output_cols.get(node_id)
            if full_output:
                columns = [ColumnInfo(name=n, dtype=d) for n, d in full_output]
            elif df is not None:
                columns = [ColumnInfo(name=c, dtype=str(df[c].dtype)) for c in df.columns]
            else:
                columns = []

            # available_columns = full column set before selected_columns filtering
            avail = avail_cols.get(node_id)
            available = [ColumnInfo(name=n, dtype=d) for n, d in avail] if avail else columns
            return columns, available

        def _node_schema_warnings(
            node_id: str,
            available: list[ColumnInfo],
        ) -> list[SchemaWarning]:
            node_data = node_map[node_id].data
            # Bundle 2 executor guard — pass node_type so the
            # selected_columns scoop is skipped for apiInput nodes
            # (v2 has no spec for it; per-column `selected` bool in
            # tables[].columns[] is the v2-native surface).
            config_refs = _extract_column_refs(node_data.config)
            node_warnings: list[SchemaWarning] = []
            if config_refs and available:
                available_names = {c.name for c in available}
                stale = config_refs - available_names
                if stale:
                    node_warnings.extend(
                        SchemaWarning(column=c, status="stale") for c in sorted(stale)
                    )
            return node_warnings

        results: dict[str, NodeResult] = {
            instance_id: NodeResult(status="ok", schema_warnings=warnings)
            for instance_id, warnings in _submodel_schema_warnings(
                graph,
                result_order,
                output_cols,
                frame_cols,
                errors,
                source=source,
                execution_context=execution_context,
            ).items()
        }
        for nid in result_order:
            if nid in errors:
                results[nid] = NodeResult(
                    status="error",
                    error=errors[nid],
                    error_line=error_lines.get(nid),
                    timing_ms=timings.get(nid, 0),
                    memory_bytes=memory_bytes.get(nid, 0),
                )
                continue
            df = eager_outputs.get(nid)
            # Per-frame column schema for multi-frame producers, keyed by
            # the emit-table label (the ``sourceHandle`` / port a downstream
            # edge binds to). Read from the executor's name+dtype schema
            # lookup (``frame_cols``), which is populated for BOTH a
            # materialised target (from its collected frames) AND a lazy
            # ancestor (from ``collect_schema()``, no collect) — so the
            # OUTPUT editor sees every incoming frame's columns without the
            # ancestor being materialised. Single-frame nodes leave this
            # empty; ``columns`` already carries their full schema.
            frame_columns: dict[str, list[ColumnInfo]] = {
                port_label: [ColumnInfo(name=n, dtype=d) for n, d in schema]
                for (fc_nid, port_label), schema in frame_cols.items()
                if fc_nid == nid
            }
            is_frame_bundle = isinstance(df, dict)
            is_multi_frame_output = is_frame_bundle and len(df) > 1
            # Each frame asked for, previewed from this run's bundle as a preview of it
            # alone would be.
            port_previews: dict[str, PortPreview] = {}
            bundle = df if is_frame_bundle else {}
            asked = [
                *(port_labels or ()),
                *((port_label,) if is_multi_frame_output and port_label is not None else ()),
            ]
            unknown = next((label for label in asked if label not in bundle), None)
            if nid == target_node_id and unknown is not None:
                tables = ", ".join(repr(label) for label in bundle) or "none"
                results[nid] = NodeResult(
                    status="error",
                    error=(
                        f"{node_display_name(graph, nid)} has no table '{unknown}' to "
                        "preview; "
                        f"its tables are {tables}."
                    ),
                    timing_ms=timings.get(nid, 0),
                    memory_bytes=memory_bytes.get(nid, 0),
                )
                continue
            if nid == target_node_id and port_labels is not None:
                for label in port_labels:
                    frame = bundle[label]
                    frame_preview, _, frame_row_limit = _frame_preview(
                        node_map[nid].data, frame, requested_preview_columns, max_preview_rows
                    )
                    port_previews[label] = PortPreview(
                        row_count=len(frame),
                        columns=_column_infos_for_node(nid, frame)[0],
                        preview=frame_preview,
                        preview_truncated=frame_row_limit is not None
                        and len(frame) > len(frame_preview),
                    )
            if is_frame_bundle:
                if len(df) == 1:
                    # A singleton bundle has exactly one canonical flat frame.
                    # Preserve the ordinary preview for both the source target
                    # and an already-materialised source ancestor.
                    df = next(iter(df.values()))
                # Only a labelled target frame has a flat preview when there
                # are multiple frames. Ancestor schemas remain available
                # through frame_columns without choosing a representative.
                elif is_multi_frame_output and nid == target_node_id and port_label is not None:
                    df = df[port_label]
                else:
                    df = None
            columns, avail_col_infos = _column_infos_for_node(nid, df)
            node_warnings = _node_schema_warnings(nid, avail_col_infos)
            if df is None:
                # A non-materialised ancestor (single-frame or multi-frame)
                # is absent from eager_outputs by design. Report its schema
                # as ``ok``: single-frame ancestors carry it in ``columns``,
                # multi-frame ancestors in ``frame_columns`` (with an empty
                # flat ``columns``, mirroring the materialised multi-frame
                # target). Either one being present means we have real schema
                # to surface, not a genuine failure.
                if (columns or frame_columns) and (
                    nid not in preview_node_ids or is_multi_frame_output
                ):
                    results[nid] = NodeResult(
                        status="ok",
                        column_count=len(columns),
                        columns=columns,
                        available_columns=avail_col_infos,
                        frame_columns=frame_columns,
                        port_previews=port_previews,
                        timing_ms=timings.get(nid, 0),
                        memory_bytes=memory_bytes.get(nid, 0),
                        schema_warnings=node_warnings,
                    )
                    continue
                results[nid] = NodeResult(
                    status="error",
                    error="No output",
                    timing_ms=timings.get(nid, 0),
                    memory_bytes=memory_bytes.get(nid, 0),
                )
                continue
            node_data = node_map[nid].data

            if nid in preview_node_ids:
                preview, preview_columns, preview_row_limit = _frame_preview(
                    node_data,
                    df,
                    requested_preview_columns if nid == target_node_id else None,
                    max_preview_rows,
                )
            else:
                preview_columns = []
                preview_row_limit = None
                preview = []

            results[nid] = NodeResult(
                status="ok",
                row_count=len(df),
                column_count=len(columns),
                columns=columns,
                available_columns=avail_col_infos,
                frame_columns=frame_columns,
                preview=preview,
                preview_columns=preview_columns,
                preview_row_count=len(preview),
                preview_row_limit=preview_row_limit,
                preview_truncated=preview_row_limit is not None and len(df) > len(preview),
                port_previews=port_previews,
                timing_ms=timings.get(nid, 0),
                memory_bytes=memory_bytes.get(nid, 0),
                schema_warnings=node_warnings,
                notes=node_notes.get(nid, []),
            )
    finally:
        # Release the pin even when result serialisation/projection fails.
        # The entry remains in the LRU cache but is no longer exempt from
        # eviction, preventing exception paths from leaking pinned frames.
        if pinned_key is not None:
            _preview_cache.unpin(pinned_key)

    error_count = sum(1 for nid in result_order if results[nid].status == "error")
    logger.info(
        "graph_executed",
        node_count=len(result_order),
        error_count=error_count,
        target=target_node_id,
    )
    return results


def _eager_execute(
    graph: PipelineGraph,
    target_node_id: str | None,  # pragma: no mutate
    row_limit: int | None,  # pragma: no mutate
    source: str = "live",
    enforce_contracts: bool = True,
    fingerprint_memo: GraphFingerprintMemo | None = None,  # pragma: no mutate
    required_columns_by_node: dict[str, list[str]] | None = None,  # pragma: no mutate
    materialize_node_ids: set[str] | frozenset[str] | None = None,  # pragma: no mutate
    materialize_column_limits_by_node: dict[str, int] | None = None,  # pragma: no mutate
    execution_context: ExecutionContext | None = None,  # pragma: no mutate
    snapshot_plan: SeedPlan | None = None,  # pragma: no mutate
    diagnose: bool = True,
) -> tuple[
    # Mirrors WalkResult.collected — may carry per-frame dict for multi-frame
    # apiInput sources.
    dict[str, pl.DataFrame | dict[str, pl.DataFrame] | None],  # pragma: no mutate
    list[str],
    dict[str, str],
    dict[str, float],
    dict[str, int],
    dict[str, int],
    dict[str, list[tuple[str, str]]],
    dict[str, list[tuple[str, str]]],
    dict[tuple[str, str], list[tuple[str, str]]],
]:
    """Execute the graph eagerly in topo order.

    Returns (outputs, order, errors, timings, memory_bytes, error_lines,
    available_columns, output_columns, frame_columns) where errors maps
    node_id → message for nodes that
    failed, timings maps node_id → execution milliseconds, memory_bytes maps
    node_id → output DataFrame size in bytes, error_lines maps
    node_id → 1-based line number in user code for the error, and
    available_columns maps node_id → list of (name, dtype) pairs before
    any selected_columns filtering. output_columns maps node_id → the full
    post-selected/post-renamed schema before any preview execution projection.
    frame_columns maps (node_id, port_label) → list of (name, dtype) pairs
    for multi-frame emitters, populated whether or not the producer was
    materialised (a lazy ancestor's schema comes from ``collect_schema()``).
    """
    build_node_fn: Callable[..., tuple[str, Callable[..., Any], bool]] = _build_node_fn
    refused: set[str] = set()
    try:
        preamble_ns = _compile_preamble(
            graph.preamble or "",
            pipeline_dir=graph_pipeline_dir(graph),
            memo=fingerprint_memo,
        )
    except PreambleError as exc:
        active_profile = (
            execution_context.profile
            if execution_context is not None
            else ExecutionProfile.PREVIEW_EAGER
        )
        if active_profile != ExecutionProfile.PREVIEW_EAGER:
            raise
        # A preview still shows the nodes that run no code (sources, model
        # scoring, Source Switches); every node that runs code fails with the
        # preamble's error instead of running without its bindings.
        logger.warning("preamble_failed", error=str(exc))
        preamble_ns = {}
        build_node_fn = _refusing_code_without_preamble(exc, refused)

    result = walk_graph(
        graph,
        build_node_fn,
        policy=CollectPolicy.display(
            collect=materialize_node_ids,
            row_limit=row_limit,
            column_limits_by_node=materialize_column_limits_by_node,
            record_failures=True,
            diagnose=diagnose,
        ),
        target_node_id=target_node_id,
        preamble_ns=preamble_ns or None,
        source=source,
        enforce_contracts=enforce_contracts,
        required_columns_by_node=required_columns_by_node,
        execution_context=execution_context,
        snapshot_plan=snapshot_plan,
    )
    for nid in refused:
        # The preamble's line is not a line of the node's code.
        result.error_lines.pop(nid, None)
    return (
        result.collected,
        result.run_order,
        result.errors,
        result.timings,
        result.memory_bytes,
        result.error_lines,
        result.available_columns,
        result.output_columns,
        result.frame_columns,
    )


def _refusing_code_without_preamble(
    failure: PreambleError, refused: set[str]
) -> Callable[..., tuple[str, Callable[..., Any], bool]]:
    """A node builder for a preview whose preamble failed.

    A node that runs code (a Polars node, or any node with code of its own)
    could read a preamble binding, so it fails with the preamble's error
    instead of running without them; its id goes into *refused*. Every other
    node builds as usual.
    """

    def build(node: GraphNode, **kwargs: Any) -> tuple[str, Callable[..., Any], bool]:
        name, fn, is_source = _build_node_fn(node, **kwargs)
        runs_code = node_spec(node.data.nodeType).code == "transform"
        if not runs_code and not str(node.data.config.get("code") or ""):
            return name, fn, is_source
        refused.add(node.id)

        def refuse(*_frames: Any, **_kwargs: Any) -> Any:
            raise ExecutionError(str(failure))

        return name, refuse, is_source

    return build


def batch_source(graph: PipelineGraph, source: str) -> str:
    """The source a batch run routes on: a Data Output write and the optimiser.

    Neither runs on ``live`` (model scoring takes the disk-batched path), so
    they take the request's *source* when it is not ``live``. Under ``live``
    they take the one non-live source the graph's Source Switches map, or
    ``"batch"`` when they map none; with several there is no such source, and
    the run is refused naming them (``BatchSourceAmbiguousError``).
    """
    if source != "live":
        return source
    mapped = {
        mapped_source
        for node in graph.nodes
        if node_spec(node.data.nodeType).scenario_router
        for mapped_source in (node.data.config.get("input_scenario_map") or {}).values()
        if mapped_source != "live"
    }
    if len(mapped) > 1:
        raise BatchSourceAmbiguousError(sources=sorted(mapped))
    return next(iter(mapped), "batch")


def _contain_output_path(
    graph: PipelineGraph,
    resolved_path: str,
    *,  # pragma: no mutate
    project_root: str | Path,  # pragma: no mutate
) -> Path:
    """Containment + pipeline-dir anchoring for an already-normalised output path."""
    root = Path(project_root).resolve()
    raw = Path(_normalise_path_text(resolved_path))
    if raw.is_absolute():
        out = raw.resolve()
    else:
        base = root
        if graph.source_file:
            source = Path(_normalise_path_text(graph.source_file))
            if not source.is_absolute():
                source = root / source
            base = source.resolve().parent
        out = (base / raw).resolve()
    if not is_contained(root, out):
        raise RuntimePathOutsideProjectError(
            f"Sink path {resolved_path!r} resolves outside the project root"
        )
    return out


def _validate_output_publish_paths(
    final_path: Path,
    staging_path: Path,
    *,  # pragma: no mutate
    project_root: str | Path,  # pragma: no mutate
) -> None:
    """Validate both sides of an atomic output publish against the project root.

    This check is intentionally called immediately before the writer and again
    immediately before ``Path.replace``. Resolving both paths each time catches
    a parent-directory symlink swap between initial request validation and
    publication.
    """
    root = Path(project_root).resolve()
    final = Path(final_path)
    staging = Path(staging_path)
    if staging.parent != final.parent:
        raise ValueError("Data output staging path must be a sibling of the final target")
    if staging.suffix != final.suffix:
        raise ValueError("Data output staging path must preserve the final target extension")

    resolved_final = final.resolve()
    resolved_staging = staging.resolve()
    if not is_contained(root, resolved_final) or not is_contained(root, resolved_staging):
        raise ValueError("Data output path resolves outside the project root")


def new_data_output_staging_path(final_path: str | Path) -> Path:  # pragma: no mutate
    """Mint one parent-owned sibling path while preserving the writer suffix."""
    final = Path(final_path)
    return final.with_name(f".{final.stem}.haute-stage-{uuid.uuid4().hex}{final.suffix}")


def data_output_destination_lock(final_path: str | Path) -> FileLock:
    """The lock every Write to the file *final_path* holds from staging its copy to
    publishing it, across processes: a second server or a run writing the same file waits.

    Holding it, a Write knows that no other Write of the destination is live, so every
    staged copy beside the file is one a Write that died left. Kept outside the project, as
    the project mutation lock is, so no output folder holds lock files.
    """
    key = hashlib.sha256(os.path.normcase(os.path.abspath(final_path)).encode()).hexdigest()
    return file_lock_for(haute_temp_root() / "output-locks" / f"{key}.lock")


def data_output_file_destination(
    graph: PipelineGraph, output_node_id: str, project_root: str | Path | None = None
) -> Path | None:
    """The file a Data Output writes, or ``None`` for a table it writes in a database."""
    from haute._polars_io_registry import data_output_group

    config = _data_output_config(graph, output_node_id)
    if data_output_group(config) != "file":
        return None
    root = current_project().root if project_root is None else Path(project_root).resolve()
    out, _path = resolve_data_output_path(graph, config, project_root=root)
    return out


def remove_leftover_data_output_staging(
    final_path: str | Path, *, own_staging: str | Path | None = None
) -> None:
    """Remove the staged copies of *final_path* that earlier Writes left behind.

    A Write cut short when its process died, as it published its file, leaves its staged
    copy (:func:`new_data_output_staging_path`) beside the destination, where nothing else
    would remove it. Run before a Write stages its own copy, holding the destination's lock
    (:func:`data_output_destination_lock`), so every staged copy there but the Write's own
    (*own_staging*, a name it has chosen already) is a dead Write's.
    """
    final = Path(final_path)
    own = None if own_staging is None else os.path.normcase(os.path.abspath(own_staging))
    if not data_output_destination_lock(final).owned_by_current_thread():
        raise RuntimeError(
            "A Data Output's staged copies are removed only under its destination's lock."
        )
    prefix = f".{final.stem}.haute-stage-"
    try:
        names = [entry for entry in final.parent.iterdir() if entry.name.startswith(prefix)]
    except FileNotFoundError:
        return
    for candidate in names:
        if os.path.normcase(os.path.abspath(candidate)) == own:
            continue
        try:
            _validate_output_staging_identity(final, candidate)
            if stat_module.S_ISREG(candidate.lstat().st_mode):
                candidate.unlink()
        except ValueError:
            continue
        except FileNotFoundError:
            continue
        except OSError as exc:
            logger.warning("data_output_staging_not_removed", file=candidate.name, error=str(exc))


def _validate_output_staging_identity(final_path: Path, staging_path: Path) -> None:
    expected_prefix = f".{final_path.stem}.haute-stage-"
    name_without_suffix = (
        staging_path.name[: -len(final_path.suffix)] if final_path.suffix else staging_path.name
    )
    token = name_without_suffix.removeprefix(expected_prefix)
    if (
        not name_without_suffix.startswith(expected_prefix)
        or len(token) != 32
        or any(character not in "0123456789abcdef" for character in token)
    ):
        raise ValueError("Data output staging path is not an exact private generation")


def _output_artifact_signature(path: Path) -> tuple[int, str]:
    initial = path.stat()
    digest = hashlib.sha256()
    with path.open("rb") as artifact:
        for chunk in iter(lambda: artifact.read(1 << 20), b""):
            digest.update(chunk)
    final = path.stat()
    if (initial.st_dev, initial.st_ino, initial.st_size, initial.st_mtime_ns) != (
        final.st_dev,
        final.st_ino,
        final.st_size,
        final.st_mtime_ns,
    ):
        raise OSError(f"Data output staging artifact changed while it was signed: {path}")
    return int(final.st_size), digest.hexdigest()


def _validate_plain_output_artifact(path: Path) -> None:
    observed = path.lstat()
    if (
        not stat_module.S_ISREG(observed.st_mode)
        or stat_module.S_ISLNK(observed.st_mode)
        or bool(getattr(observed, "st_file_attributes", 0) & 0x400)
    ):
        raise RuntimeError("Data output staging artifact is not a plain regular file")
    if observed.st_nlink != 1:
        raise RuntimeError("Data output staging artifact must not be hard-linked")


def _cleanup_output_staging_path(
    staging_path: Path,
    *,  # pragma: no mutate
    project_root: str | Path,  # pragma: no mutate
) -> None:
    """Remove a failed staging artefact without following a swapped path outside the project."""
    root = Path(project_root).resolve()
    if not is_contained(root, staging_path.resolve()):
        logger.warning("data_output_stage_cleanup_blocked", path=str(staging_path))
        return
    try:
        staging_path.unlink(missing_ok=True)
    except OSError as exc:
        logger.warning(
            "data_output_stage_cleanup_failed",
            path=str(staging_path),
            error=repr(exc),
        )


def _sync_output_artifact(path: Path) -> None:
    """Flush a completed staged output artifact before it is published."""
    # Windows requires a write-capable descriptor for ``os.fsync``; POSIX
    # permits a read-only descriptor for an already-closed writer artifact.
    mode = "rb+" if _IS_WINDOWS else "rb"

    def sync_once() -> None:
        with path.open(mode) as artifact:
            os.fsync(artifact.fileno())

    if not _IS_WINDOWS:
        sync_once()
        return

    for delay in (*_WINDOWS_OUTPUT_SYNC_RETRY_DELAYS, None):
        try:
            sync_once()
            return
        except PermissionError:
            if delay is None:
                raise
            time.sleep(delay)


def _sync_output_directory(path: Path) -> None:
    """Flush a published output directory where directory fsync is supported."""
    if _IS_WINDOWS:
        return
    flags = os.O_RDONLY
    if hasattr(os, "O_DIRECTORY"):
        flags |= os.O_DIRECTORY
    descriptor = os.open(path, flags)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _publish_output_create_only(
    staging_path: Path,
    final_path: Path,
    display_path: str,
    *,  # pragma: no mutate
    project_root: str | Path,  # pragma: no mutate
) -> None:
    """Publish a staged artifact without replacing an existing destination."""
    try:
        if _IS_WINDOWS:
            # Windows ``rename`` is create-only, unlike POSIX ``rename``.
            os.rename(staging_path, final_path)
        else:
            os.link(staging_path, final_path)
    except FileExistsError as exc:
        raise DataOutputDestinationExistsError(display_path) from exc
    except OSError as exc:
        raise DataOutputPublicationError(display_path) from exc

    if not _IS_WINDOWS:
        # The final path is already a complete published hard link. Failure to
        # remove its staging sibling is cleanup residue, not a failed write.
        _cleanup_output_staging_path(staging_path, project_root=project_root)


def _output_row_count_scan_kwargs(
    config: Mapping[str, Any],
    scanner_name: str,
) -> dict[str, Any]:
    """Translate writer arguments that affect exact artifact row parsing."""
    if scanner_name != "scan_csv":
        return {}
    raw_arguments = config.get("arguments")
    arguments = raw_arguments if isinstance(raw_arguments, Mapping) else {}
    kwargs: dict[str, Any] = {"raise_if_empty": False}
    for shared_name in ("decimal_comma", "quote_char", "separator"):
        if shared_name in arguments:
            kwargs[shared_name] = arguments[shared_name]
    if "include_header" in arguments:
        kwargs["has_header"] = arguments["include_header"]
    if "line_terminator" in arguments:
        line_terminator = arguments["line_terminator"]
        # ``scan_csv.eol_char`` is one byte; the writer's common two-byte
        # CRLF spelling is parsed on its final newline byte so each row is
        # counted once (passing CRLF directly counts both bytes separately).
        kwargs["eol_char"] = "\n" if line_terminator == "\r\n" else line_terminator
    return kwargs


def resolve_data_output_path(
    graph: PipelineGraph,
    config: Mapping[str, Any],
    *,  # pragma: no mutate
    project_root: str | Path | None = None,  # pragma: no mutate
) -> tuple[Path | None, str]:  # pragma: no mutate
    """Resolve a dataOutput node's write target.

    Returns ``(filesystem_path, display_path)``; the filesystem path is
    ``None`` for database targets (which have no local file). Bare filenames
    land under ``files/outputs/``. File and lakehouse outputs are project-root-relative.
    The default extension comes from the format registry; explicit extensions are preserved.
    """
    from haute._polars_io_registry import format_for_config, format_group, is_databricks_output

    if is_databricks_output(config):
        return None, str(config.get("table", ""))
    root = current_project().root if project_root is None else Path(project_root).resolve()
    fmt_entry = format_for_config(config)
    if fmt_entry.source_kind == "database":
        raw_uri = config.get("uri")
        if isinstance(raw_uri, str) and raw_uri:
            from haute._database_io import validate_sqlite_project_path

            validate_sqlite_project_path(
                raw_uri,
                base_dir=graph_pipeline_dir(graph) or root,
                project_root=root,
            )
        return None, str(config.get("table", ""))
    path = data_output_written_path(config)
    # The setting as written: joined to the root, a drive-letter path would land in a
    # folder named ``C:``, and ``C:priced.csv`` loses its drive once put in ``files/outputs/``.
    reject_unportable_path_text(config["path"], project_root=root)
    if format_group(fmt_entry) != "file":
        # A lakehouse table's folder, from the project root as a file is: left to the
        # pipeline's folder it was written beside the pipeline's versioned files while the
        # panel named the project's ``files/outputs/``.
        return (
            _contain_output_path(graph, str(root / _normalise_path_text(path)), project_root=root),
            path,
        )
    # A name Windows cannot hold is refused by name before anything is written, and before
    # the path is resolved: the file is staged under a longer hidden sibling name first.
    contained = reject_unportable_destination(
        path,
        lambda: _contain_output_path(
            graph, str(root / _normalise_path_text(path)), project_root=root
        ),
        project_root=root,
        staged_as=lambda target: [new_data_output_staging_path(target)],
    )
    return contained, path


def data_output_written_path(config: Mapping[str, Any]) -> str:
    """A Data Output's ``path`` as its writer reads it, from the project root: a bare file
    name goes in ``files/outputs/``, and the format's extension is added when it names none."""
    from haute._polars_io_registry import default_output_extension, format_for_config

    raw = config.get("path", "")
    if not isinstance(raw, str) or not raw:
        raise ValueError("Data output node has no output path configured")
    path = raw
    if "/" not in path and "\\" not in path:
        path = f"{LOCAL_OUTPUTS_FOLDER}/{path}"
    ext = default_output_extension(format_for_config(config))
    if ext is not None and not Path(path).suffix:
        path = f"{path}{ext}"
    return path


def _data_output_config(graph: PipelineGraph, output_node_id: str) -> dict[str, Any]:
    output_node = graph.node_map.get(output_node_id)
    if output_node is None:
        raise ValueError(f"Data Output node '{output_node_id}' not found")
    if output_node.data.nodeType != NodeType.DATA_OUTPUT:
        raise ValueError(f"'{node_display_name(graph, output_node_id)}' is not a Data Output")

    from haute._config_validation import validate_node_config

    return validate_node_config(
        NodeType.DATA_OUTPUT,
        output_node.data.config,
        require_complete=True,
        persisted=False,
        node_label=node_display_name(graph, output_node_id),
    )


def _data_output_required_columns(
    config: Mapping[str, Any], output_node_id: str
) -> dict[str, frozenset[str]] | None:  # pragma: no mutate
    selected_columns = config.get("selected_columns")
    if not selected_columns:
        return None
    if isinstance(selected_columns, str | bytes):
        raise ValueError("Data Output selected_columns must be a list of column names")
    selected_seed: set[str] = set()
    for column in selected_columns:
        if not isinstance(column, str) or not column:
            raise ValueError("Data Output selected_columns must contain non-empty string names")
        selected_seed.add(column)
    return {output_node_id: frozenset(selected_seed)}


def data_output_seed_plan_request(
    graph: PipelineGraph,
    output_node_id: str,
    source: str = "live",
    *,
    profile: ExecutionProfile = ExecutionProfile.LAZY_SINK,
) -> SeedPlanRequest:
    """The seed plan a Data Output run executes under.

    The Data Output node is a pass-through, so the plan seeds or captures its
    selected producer with the node's selected columns. A parent supervising a
    Data Output worker opens it and hands it over; an in-process write opens
    its own.
    """
    config = _data_output_config(graph, output_node_id)
    return SeedPlanRequest(
        graph=graph,
        target_node_id=output_node_id,
        source=batch_source(graph, source),
        profile=profile,
        consumed_node_ids=(output_node_id,),
        required_columns_by_node=_data_output_required_columns(config, output_node_id),
    )


def prepare_data_output(
    graph: PipelineGraph,
    output_node_id: str,
    source: str = "live",
    *,  # pragma: no mutate
    execution_context: ExecutionContext | None = None,  # pragma: no mutate
    project_root: str | Path | None = None,  # pragma: no mutate
    overwrite: bool = False,  # pragma: no mutate
    staging_path: str | Path | None = None,  # pragma: no mutate
    seed_plan: SeedPlanHandoff | None = None,  # pragma: no mutate
) -> PreparedDataOutput:
    """Execute a Data Output, leaving file publication to the parent caller.

    Output writes are batch-only — they always run with a non-``"live"`` source
    so that model scoring uses the disk-batched path, keeping memory bounded.
    The *source* parameter is still accepted (and passed through for
    source-switch routing) but is coerced away from ``"live"`` for scoring.

    Uses Polars streaming sinks (``sink_parquet`` / ``sink_csv``) so the
    full dataset is never materialised in memory at once. If Polars cannot
    sink the plan in streaming mode, the sink fails loudly instead of
    broadening to an eager collect.

    File outputs are fully written, synced, and signed at an exact sibling
    staging path but remain invisible. Database/lakehouse writers retain their
    native transactional commit and return a transactional manifest.

    The run executes under a seed plan: the worker path adopts the one its
    supervising parent opened (*seed_plan*), and an in-process write prepares
    inputs and opens its own. The plan is held until the output is written.
    """
    if execution_context is None:
        admitted_context = create_admitted_execution_context(
            operation="pipeline_write_output",
            profile=ExecutionProfile.LAZY_SINK,
        )
        try:
            return prepare_data_output(
                graph,
                output_node_id,
                source,
                execution_context=admitted_context,
                project_root=project_root,
                overwrite=overwrite,
                staging_path=staging_path,
                seed_plan=seed_plan,
            )
        finally:
            admitted_context.release_admission(preserve_primary_error=True)

    config = _data_output_config(graph, output_node_id)
    from haute._polars_io_registry import data_output_group

    root = current_project().root if project_root is None else Path(project_root).resolve()
    out, path = resolve_data_output_path(graph, config, project_root=root)
    is_file_target = data_output_group(config) == "file"
    if is_file_target and out is not None and out.exists() and not overwrite:
        raise DataOutputDestinationExistsError(path)

    required_columns_by_node = _data_output_required_columns(config, output_node_id)

    staging_out: Path | None = None  # pragma: no mutate
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        if is_file_target:
            if staging_path is None:
                # This process stages and publishes the file itself: it clears what an
                # earlier Write left first. A parent that hands its worker the staging
                # path clears them before it does.
                remove_leftover_data_output_staging(out)
                staging_out = new_data_output_staging_path(out)
            else:
                staging_out = Path(staging_path).resolve()
            _validate_output_publish_paths(out, staging_out, project_root=root)
            _validate_output_staging_identity(out, staging_out)
            if staging_out.exists() or staging_out.is_symlink():
                raise FileExistsError(f"Data output staging path already exists: {staging_out}")
    if staging_path is not None and staging_out is None:
        raise ValueError("Only atomic file outputs accept a staging path")

    output_scenario = batch_source(graph, source)

    from haute._polars_utils import _malloc_trim, streaming_collect

    # Joins and fan-outs are captured into shared snapshots under the seed
    # plan: a branch reads its parent's snapshot instead of carrying its plan,
    # and a chain of joins runs as separate stages, since Polars' streaming
    # engine accumulates memory across joins run as one query
    # (pola-rs/polars#24206). The next run starts there, and the plan is held
    # until the output is written.
    plans = ExitStack()
    retain_staging = False

    try:
        # Pin a preamble fingerprint snapshot at admission so chunk execution
        # shares one namespace without re-hashing.
        pinned = preamble_execution_fingerprint(
            graph.preamble or "",
            pipeline_dir=graph_pipeline_dir(graph),
        )
        preamble_ns = _compile_preamble(
            graph.preamble or "",
            pipeline_dir=graph_pipeline_dir(graph),
            execution_fingerprint=pinned,
        )

        def _run_lazy() -> tuple[pl.LazyFrame, Any]:
            plan = plans.enter_context(
                SeedPlan.adopt(seed_plan)
                if seed_plan is not None
                else open_seed_plan(
                    data_output_seed_plan_request(
                        graph,
                        output_node_id,
                        source,
                        profile=execution_context.profile,
                    ),
                    execution_context=execution_context,
                )
            )
            walked = walk_graph(
                graph,
                _build_node_fn,
                policy=CollectPolicy.sink(),
                target_node_id=output_node_id,
                preamble_ns=preamble_ns or None,
                source=output_scenario,
                enforce_contracts=True,
                required_columns_by_node=required_columns_by_node,
                execution_context=execution_context,
                prepare_inputs=False,
                snapshot_plan=plan,
            )
            lf = walked.frames.get(output_node_id)
            if lf is None:
                raise RuntimeError("Failed to compute Data Output input")
            # The Data Output's own write slices the frame by this recipe
            # rather than sink the whole of it.
            return lf, walked.write_recipes.get(output_node_id)

        lf, output_write_recipe = _run_lazy()

        # Log the lazy plan so we can diagnose streaming failures.
        try:
            plan = lf.explain()
            logger.info("sink_plan", path=path, plan=plan)
        except Exception:
            logger.debug("explain_failed", path=path)

        data_output_rows: int | None = None  # pragma: no mutate

        def _write(frame: pl.LazyFrame) -> None:
            nonlocal data_output_rows
            from haute._polars_io_registry import write_polars_output

            if staging_out is not None and out is not None:
                _validate_output_publish_paths(
                    out,
                    staging_out,
                    project_root=root,
                )
            data_output_rows = write_polars_output(
                frame,
                config,
                resolved_path=staging_out or out,
                recipe=output_write_recipe,
                execution_context=execution_context,
                node_id=output_node_id,
                # The folder its destination was checked against (resolve_data_output_path).
                base_dir=graph_pipeline_dir(graph) or root,
            )

        execution_context.checkpoint(label="before_output_write", node_id=output_node_id)
        with execution_context.stage("output_write", node_id=output_node_id):
            try:
                _write(lf)
            except pl.exceptions.PolarsError as exc:
                # A data-dependent failure (a cast, say) surfaces only when the
                # write collects the plan, after every node has been built, so
                # no node was running: the write names the node it was writing.
                from haute._execute_lazy import node_failure_message
                from haute.errors import DataOutputRowsError

                label = node_display_name(graph, output_node_id)
                failure = DataOutputRowsError(
                    f"Writing Data Output {label!r} failed while computing its rows: "
                    f"{node_failure_message(exc)}",
                    node_id=output_node_id,
                )
                mark_failing_node(failure, output_node_id)
                raise failure from exc
        del lf
        gc.collect()
        _malloc_trim()

        execution_context.checkpoint(label="before_output_row_count", node_id=output_node_id)
        with execution_context.stage("output_row_count", node_id=output_node_id):
            if data_output_rows is not None:
                # Eager writes and database writes report their own count.
                row_count = data_output_rows
            else:
                # Streaming sink: re-scan the written artefact through the
                # format's own scanner (every sinker-bearing format has one).
                from haute._polars_io_registry import format_for_config

                scanner_name = format_for_config(config).scanner
                # Registry invariants: sink implies scanner; only database
                # targets have no filesystem path, and they report their own
                # row count above.
                count_path = staging_out or out
                if scanner_name is None or count_path is None:  # pragma: no mutate
                    raise RuntimeError(
                        f"Format {config.get('format')!r} wrote via a streaming sink but "
                        "cannot be re-scanned to count rows"
                    )
                count_lf = getattr(pl, scanner_name)(
                    count_path,
                    **_output_row_count_scan_kwargs(config, scanner_name),
                ).select(pl.len())
                row_count = streaming_collect(
                    count_lf,
                    execution_context=execution_context,
                ).item()
        execution_context.checkpoint(label="after_output_row_count", node_id=output_node_id)
        execution_context.checkpoint(label="before_output_manifest", node_id=output_node_id)
        size_bytes: int | None = None  # pragma: no mutate
        sha256: str | None = None  # pragma: no mutate
        if staging_out is not None:
            if out is None:  # pragma: no mutate - staging implies a file target
                raise RuntimeError("Data output staging resolved no final target")
            _validate_output_publish_paths(
                out,
                staging_out,
                project_root=root,
            )
            _sync_output_artifact(staging_out)
            _validate_plain_output_artifact(staging_out)
            size_bytes, sha256 = _output_artifact_signature(staging_out)

        response = WriteOutputResponse(
            status="ok",
            message=f"Wrote {row_count:,} rows to {path}",
            row_count=row_count,
            path=path,
            format=str(config.get("format") or config["output_type"]),
            execution_metrics=ExecutionMetricsPayload.model_validate(
                execution_context.metrics_payload(status="completed")
            ),
        )
        prepared = PreparedDataOutput(
            response=response,
            project_root=str(root),
            display_path=path,
            final_path=None if out is None else str(out),
            staging_path=None if staging_out is None else str(staging_out),
            overwrite=overwrite,
            size_bytes=size_bytes,
            sha256=sha256,
            transactional=staging_out is None,
        )
        retain_staging = staging_out is not None
        return prepared
    finally:
        try:
            plans.close()
        finally:
            if staging_out is not None and not retain_staging:
                _cleanup_output_staging_path(
                    staging_out,
                    project_root=root,
                )


def _prepared_output_paths(prepared: PreparedDataOutput) -> tuple[Path, Path, Path]:
    if not isinstance(prepared, PreparedDataOutput):
        raise TypeError("prepared must be a PreparedDataOutput")
    if prepared.transactional:
        raise ValueError("transactional output does not have a staged file")
    if prepared.final_path is None or prepared.staging_path is None:
        raise ValueError("prepared file output omitted its final or staging path")
    root = Path(prepared.project_root).resolve()
    final = Path(prepared.final_path)
    staging = Path(prepared.staging_path)
    _validate_output_publish_paths(final, staging, project_root=root)
    _validate_output_staging_identity(final, staging)
    return root, final, staging


def commit_prepared_data_output(
    prepared: PreparedDataOutput,
    *,  # pragma: no mutate
    publication_guard: AbstractContextManager[None] | None = None,  # pragma: no mutate
) -> WriteOutputResponse:
    """Validate a worker manifest and publish its staged file atomically."""
    if not isinstance(prepared, PreparedDataOutput):
        raise TypeError("prepared must be a PreparedDataOutput")
    response = WriteOutputResponse.model_validate(prepared.response.model_dump(mode="python"))
    if response.path != prepared.display_path:
        raise ValueError("prepared output response does not match its destination")
    if prepared.transactional:
        if (
            prepared.staging_path is not None
            or prepared.size_bytes is not None
            or prepared.sha256 is not None
        ):
            raise ValueError("transactional output carried an unexpected file manifest")
        with publication_guard or nullcontext():
            logger.info("data_output_written", path=prepared.display_path, format=response.format)
            return response

    root, final, staging = _prepared_output_paths(prepared)
    if (
        isinstance(prepared.size_bytes, bool)
        or not isinstance(prepared.size_bytes, int)
        or prepared.size_bytes < 0
        or not isinstance(prepared.sha256, str)
        or len(prepared.sha256) != 64
        or any(character not in "0123456789abcdef" for character in prepared.sha256)
    ):
        raise ValueError("prepared output contains an invalid content signature")
    _validate_plain_output_artifact(staging)
    observed_size, observed_sha256 = _output_artifact_signature(staging)
    if (observed_size, observed_sha256) != (prepared.size_bytes, prepared.sha256):
        raise RuntimeError("prepared output content signature does not match its staging artifact")
    _validate_output_publish_paths(final, staging, project_root=root)
    _sync_output_artifact(staging)
    with publication_guard or nullcontext():
        if final.exists() and not prepared.overwrite:
            raise DataOutputDestinationExistsError(prepared.display_path)
        if prepared.overwrite:
            os.replace(staging, final)
        else:
            _publish_output_create_only(
                staging,
                final,
                prepared.display_path,
                project_root=root,
            )
        try:
            _sync_output_directory(final.parent)
        except OSError as exc:
            raise DataOutputDurabilityError(prepared.display_path) from exc
    logger.info("data_output_written", path=prepared.display_path, format=response.format)
    return response


def discard_prepared_data_output(prepared: PreparedDataOutput) -> None:
    """Remove only the exact unpublished plain staging file in *prepared*."""
    if prepared.transactional or prepared.staging_path is None:
        return
    _root, _final, staging = _prepared_output_paths(prepared)
    try:
        _validate_plain_output_artifact(staging)
    except FileNotFoundError:
        return
    staging.unlink()


def discard_data_output_staging_path(
    final_path: str | Path,  # pragma: no mutate
    staging_path: str | Path,  # pragma: no mutate
    *,  # pragma: no mutate
    project_root: str | Path,  # pragma: no mutate
) -> None:
    """Clean the exact parent-selected file stage after a worker dies."""
    root = Path(project_root).resolve()
    final = Path(final_path)
    staging = Path(staging_path)
    _validate_output_publish_paths(final, staging, project_root=root)
    _validate_output_staging_identity(final, staging)
    try:
        _validate_plain_output_artifact(staging)
    except FileNotFoundError:
        return
    staging.unlink()


def write_data_output(
    graph: PipelineGraph,
    output_node_id: str,
    source: str = "live",
    *,  # pragma: no mutate
    execution_context: ExecutionContext | None = None,  # pragma: no mutate
    project_root: str | Path | None = None,  # pragma: no mutate
    overwrite: bool = False,
) -> WriteOutputResponse:
    """Compatibility entry point using the same prepare/parent-commit contract."""
    if execution_context is None:
        admitted_context = create_admitted_execution_context(
            operation="pipeline_write_output",
            profile=ExecutionProfile.LAZY_SINK,
        )
        try:
            return write_data_output(
                graph,
                output_node_id,
                source,
                execution_context=admitted_context,
                project_root=project_root,
                overwrite=overwrite,
            )
        finally:
            admitted_context.release_admission(preserve_primary_error=True)

    destination = data_output_file_destination(graph, output_node_id, project_root)
    with nullcontext() if destination is None else data_output_destination_lock(destination):
        return _write_prepared_data_output(
            graph,
            output_node_id,
            source,
            execution_context=execution_context,
            project_root=project_root,
            overwrite=overwrite,
        )


def _write_prepared_data_output(
    graph: PipelineGraph,
    output_node_id: str,
    source: str,
    *,
    execution_context: ExecutionContext,
    project_root: str | Path | None,
    overwrite: bool,
) -> WriteOutputResponse:
    """Prepare and publish one Data Output in this process, under its destination's lock."""
    prepared: PreparedDataOutput | None = None  # pragma: no mutate
    primary_error: BaseException | None = None  # pragma: no mutate
    try:
        prepared = prepare_data_output(
            graph,
            output_node_id,
            source,
            execution_context=execution_context,
            project_root=project_root,
            overwrite=overwrite,
        )
        return commit_prepared_data_output(prepared)
    except BaseException as exc:
        primary_error = exc
        raise
    finally:
        if prepared is not None:
            try:
                discard_prepared_data_output(prepared)
            except BaseException as cleanup_exc:
                if primary_error is None:
                    raise
                primary_error.add_note(f"Data output staging cleanup failed: {cleanup_exc}")
