"""Execution trace: single-row instrumented pipeline execution.

Runs a pipeline graph on a single row and captures per-node snapshots
(input schema, output schema, row values, schema diffs).  This is the
foundation for the data-lineage / explainability feature specified in
specs/tracing/high-level.md.

Current surface:
  • execute_trace()  - run graph, collect 1-row snapshots at every node
  • SchemaDiff       - classify columns as added/removed/modified/passed
  • TraceStep / TraceResult dataclasses

The trace is a pure observation layer — it never modifies the execution
pipeline.  It runs the same eager path the preview uses and correlates rows
between parent and child nodes post-hoc using column value matching.  This
guarantees that the trace always shows exactly the data the user sees in the
preview table.

Module layout — this file is the public facade and execute-trace
orchestrator.  Heavy lifting lives in sibling modules:

  * ``_trace_correlation``  — post-hoc row-value correlation, schema
    diff, JSON-safe row coercion.
  * ``_trace_enrichment``   — per-step enrichment dispatch
    (``enrich_steps``) plus node-type enrichers (rating step, banding,
    model score, scenario expansion, live switch, row lineage).
  * ``_trace_waterfall``    — sequential multiplicative / additive
    waterfall assembly.

This module re-exports selected parser and enrichment helpers as part of
the trace facade; the enrichment implementation imports its dependencies
directly and does not depend on this facade being imported first.
"""

from __future__ import annotations

import functools
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, cast

import polars as pl

import haute.execution as execution_facade
from haute._cache import GraphFingerprintMemo
from haute._env import int_env
from haute._execute_lazy import lineage_preparation_order
from haute._execution_admission import create_admitted_execution_context
from haute._execution_context import (
    ExecutionCancelledError,
    ExecutionContext,
    ExecutionProfile,
    naming_nodes_from,
    reading_for,
)
from haute._expression_parser import (
    assigns_column,
    evaluate_expression,
    parse_expression,
    parse_expression_chain,
    wrap_node_code,
)
from haute._global_constants import node_code_globals
from haute._graph_utils import edge_input_name, upstream_node_ids
from haute._graph_walker import CollectPolicy, walk_graph
from haute._input_preparation import preparation_base_dir, prepare_input_snapshots
from haute._json_safe import to_json_safe
from haute._logging import get_logger
from haute._lru_cache import LRUCache
from haute._memory_errors import memory_error_in
from haute._mlflow_model import model_resolution_scope
from haute._node_addresses import node_display_name
from haute._node_specs import REQUEST_INPUT_NODE_TYPES, node_type_table
from haute._polars_selectors import preamble_selector_aliases
from haute._polars_steps import stepped_surface_allows_input_references
from haute._project_context import graph_pipeline_dir
from haute._seed_plans import (
    ListedSeed,
    SeedPlan,
    SeedPlanRequest,
    node_output_identity,
    open_listed_seed_plan,
)
from haute._trace_correlation import (
    CorrelationWork,
    RowScopeResolver,
    SchemaDiff,
    TraceEdgeAlignment,
    TraceEdgeKey,
    _compute_schema_diff,
    _correlate_rows_posthoc,
    _json_row,
    _match_rows_vectorized,
    _RowMatchStatus,
    edge_join_role_edges,
    joins_by_role,
    trace_edge_alignment,
    trace_head_prefixes,
)
from haute._trace_enrichment import (
    _effective_node_code,
    detect_row_lineage_type,
    enrich_banding,
    enrich_live_switch,
    enrich_model_score,
    enrich_optimiser_apply,
    enrich_rating_step,
    enrich_scenario_expansion,
)
from haute._trace_enrichment import column_derivation as _column_derivation
from haute._trace_enrichment import enrich_steps as _enrich_steps
from haute._trace_enrichment import input_source_entry as _input_source_entry
from haute._trace_lineage import ColumnRead, JoinInputs, ValueLineage, trace_value_lineage
from haute._trace_waterfall import build_waterfall_from_steps
from haute._workbench_output import column_fits, frame_columns, workbench_output_tables
from haute.errors import (
    BoundedMemoryUnsupportedError,
    TraceCorrelationUnsupportedError,
    TraceRowAmbiguousError,
    TraceRowMismatchError,
    TraceTargetNotFoundError,
    TraceTargetUnsupportedError,
)
from haute.executor import (
    PREVIEW_CACHE_MAX_BYTES,
    _build_node_fn,
    _compile_preamble,
    _estimate_preview_cache_entry_bytes,
    _seeded_fingerprint,
)
from haute.graph_utils import (
    GraphEdge,
    GraphNode,
    NodeType,
    PipelineGraph,
    topo_sort_ids,
)

logger = get_logger(component="trace")

__all__ = [
    "SchemaDiff",
    "TraceOmission",
    "TraceResult",
    "TraceStep",
    "detect_row_lineage_type",
    "enrich_banding",
    "enrich_live_switch",
    "enrich_model_score",
    "enrich_optimiser_apply",
    "enrich_rating_step",
    "enrich_scenario_expansion",
    "evaluate_expression",
    "execute_trace",
    "parse_expression",
    "parse_expression_chain",
    "trace_result_to_dict",
]


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class TraceStep:
    """One node's contribution to the trace."""

    node_id: str
    node_name: str
    node_type: str

    # Schema changes
    schema_diff: SchemaDiff

    # Single-row snapshots (column → value)
    input_values: dict[str, Any]
    output_values: dict[str, Any]

    # Stable position in the target ancestor graph's topological order.
    topological_rank: int = 0

    # In a column trace, whether this node is on the traced value's lineage:
    # it computes or carries a column the value depends on.
    column_relevant: bool = True
    # In a column trace, the columns this node computes that the value depends on.
    contributed_columns: list[str] = field(default_factory=list)
    # For each contributed column: its formula evaluated on this row, and the
    # columns it read with the nodes that computed them.
    derivations: list[dict[str, Any]] = field(default_factory=list)

    # Expression parsing and enrichment, populated by _enrich_steps.
    expression: dict[str, Any] | None = None
    calculation: dict[str, Any] | None = None
    node_detail: dict[str, Any] | None = None
    row_lineage_type: str | None = None

    # The shared-snapshot generation this step's row was read from, when the
    # trace was seeded there instead of computing the node.
    snapshot_generation_id: str | None = None
    # A seeded step whose snapshot row a recompute reproduced exactly, so the
    # rows above it are traced and it is explained from its input row. Not
    # serialised.
    snapshot_reproduced: bool = False

    # How many candidate rows, identical in every column, this step's row is
    # one of; ``None`` when correlation identified the row itself.
    identical_row_count: int | None = None

    # The same rows as one-row frames in the dtypes the pipeline gave them, for
    # evaluating the step's formulas; ``None`` when the trace could not recover
    # them. Not part of the serialised trace.
    input_row: pl.DataFrame | None = field(default=None, repr=False, compare=False)
    output_row: pl.DataFrame | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class TraceOmission:
    """A relevant node whose row could not be correlated truthfully."""

    node_id: str
    node_name: str
    node_type: str
    topological_rank: int
    reason: str
    diagnostic_index: int


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


@dataclass
class TraceResult:
    """Full trace for one row through the pipeline."""

    target_node_id: str
    row_index: int
    column: str | None
    output_value: Any

    steps: list[TraceStep]
    omissions: list[TraceOmission] = field(default_factory=list)

    # Row identity (from apiInput node's row_id_column config)
    row_id_column: str | None = None
    row_id_value: Any = None

    # Summary counts
    total_nodes_in_pipeline: int = 0
    nodes_in_trace: int = 0
    execution_ms: float = 0.0

    # Waterfall summary for sequential multiplicative/additive rating chains.
    # On the happy path this is a list of entry dicts.  If waterfall
    # construction fails, the field carries a structured
    # ``{"error": "..."}`` payload instead — never a silent ``None``.
    waterfall: list[dict[str, Any]] | dict[str, Any] | None = None

    # Non-fatal row-correlation diagnostics. These explain why an upstream
    # row was left unresolved instead of selecting an ambiguous candidate.
    correlation_diagnostics: list[dict[str, Any]] = field(default_factory=list)

    # Assembly provenance. This describes how the trace was built; it is not
    # a claim that cached source data is current.
    generated_at: str = field(default_factory=_utc_now_iso)
    pipeline_source: str | None = None
    execution_origin: str = "fresh_execution"


# ---------------------------------------------------------------------------
# Execution cache — avoids re-running the full pipeline on every trace click.
# The graph structure (node IDs, types, code, paths, edges) is hashed into a
# fingerprint.  When only row_index or column changes, the cached per-node
# DataFrames are reused and we just extract a different row — sub-millisecond.
#
# Bounding: entries hold materialized per-node DataFrames whose sizes vary
# wildly, so the cache is bounded by retained bytes as well as entry count,
# reusing the preview cache's frame-size estimator.  Eviction is LRU —
# oldest entry first — and the just-stored trace is always most-recently-
# used, so the click-different-cells flow keeps its instant cache hit.  A
# single entry larger than the whole budget is deterministically rejected
# at store time with a loud log (the same admit-or-reject-at-store policy
# the dataframe-execution cache applies to oversized artifacts); the trace
# itself still succeeds — only the re-click loses its cache hit.
# ---------------------------------------------------------------------------


TRACE_CACHE_MAX_BYTES = int_env(
    "HAUTE_TRACE_CACHE_MAX_BYTES",
    PREVIEW_CACHE_MAX_BYTES,
)
"""Maximum retained bytes for materialized trace DataFrames.

Defaults to the preview cache budget: both caches retain the same class
of payload (materialized per-node frames), so one knob bounds both
unless ``HAUTE_TRACE_CACHE_MAX_BYTES`` overrides the trace side
explicitly.
"""


_cache: LRUCache[str, dict[str, Any]] = LRUCache(
    max_size=8,
    max_bytes=TRACE_CACHE_MAX_BYTES,
    size_of=_estimate_preview_cache_entry_bytes,
)


# ---------------------------------------------------------------------------
# Main trace executor
# ---------------------------------------------------------------------------


def _find_target_row_index(
    df: pl.DataFrame,
    row_values: dict[str, Any],
    *,
    node_id: str = "target",
) -> int | None:
    """Find the target row that exactly matches the GUI's clicked row values."""
    shared = [col for col in row_values if col in df.columns]
    if not shared:
        return None

    match = _match_rows_vectorized(df, row_values, shared)
    if match.status is _RowMatchStatus.UNSUPPORTED_DTYPE:
        raise TraceCorrelationUnsupportedError(
            "Trace row correlation cannot compare the selected key dtype.",
            node_id=node_id,
            key_columns=match.strict_key_columns,
            dtypes=match.dtypes,
            reason_code="unsupported_dtype",
        )
    if match.status is _RowMatchStatus.AMBIGUOUS:
        raise TraceRowAmbiguousError(
            "Trace row match is ambiguous: "
            f"{match.candidate_count} rows match the clicked values on "
            f"columns {shared}. The preview data may have changed. "
            "Please click the node to refresh, then retry."
        )
    if match.status is _RowMatchStatus.UNIQUE_STRICT:
        return match.candidate_indices[0]
    return None


def _requested_preview_columns_from_row(
    row_values: dict[str, Any] | None,
    column: str | None,
) -> list[str] | None:
    if not row_values:
        return None
    columns = [str(name) for name in row_values]
    if column and column not in columns:
        columns.append(column)
    return columns


def _is_integer_output_column(
    eager_outputs: dict[str, pl.DataFrame],
    node_id: str,
    column: str,
) -> bool:
    df = eager_outputs.get(node_id)
    if not isinstance(df, pl.DataFrame) or column not in df.schema:
        return False
    is_integer = getattr(df.schema[column], "is_integer", None)
    return bool(is_integer()) if callable(is_integer) else False


def _integer_output_node_ids(
    eager_outputs: dict[str, pl.DataFrame],
    steps: list[TraceStep],
    column: str,
) -> set[str]:
    return {
        step.node_id
        for step in steps
        if _is_integer_output_column(eager_outputs, step.node_id, column)
    }


def request_row_identity(
    nodes: Iterable[GraphNode], target_row: Mapping[str, Any]
) -> tuple[str | None, Any]:
    """The traced row's identity: a request table's ``row_id_column`` and its value.

    The first request input table, in graph order, whose row id column the traced row
    carries; ``(None, None)`` when none does.
    """
    for node in nodes:
        if node.data.nodeType not in REQUEST_INPUT_NODE_TYPES:
            continue
        for table in node.data.config.get("tables") or ():
            column = table.get("row_id_column")
            if column and column in target_row:
                return column, target_row[column]
    return None, None


@model_resolution_scope()
def execute_trace(
    graph: PipelineGraph,
    row_index: int = 0,
    target_node_id: str | None = None,
    column: str | None = None,
    row_limit: int = 1000,
    source: str = "live",
    row_values: dict[str, Any] | None = None,
    preamble_ns: dict[str, Any] | None = None,
    fingerprint_memo: GraphFingerprintMemo | None = None,
    execution_context: ExecutionContext | None = None,
    seed_plan: Sequence[ListedSeed] | None = None,
    port_label: str | None = None,
) -> TraceResult:
    """Execute a pipeline graph and return a single-row trace.

    The trace is a pure observation layer — it runs the same eager path the
    preview uses and correlates rows between parent and child nodes post-hoc.
    The execution pipeline is never modified.

    Args:
        graph: React Flow graph with "nodes" and "edges".
        row_index: Which row in the target node's output to trace (0-indexed).
        target_node_id: Node to trace from. Defaults to the last node in topo order.
        column: Optional column name - if set, only include nodes that touch it.
        row_limit: Max rows to process per source node (matches the preview limit
                   so the trace operates on the same data the user sees).
        source: Active execution source (``"live"`` = API path).
        row_values: Optional dict of the clicked row's values from the frontend.
                    Used to verify the trace is operating on the same data the
                    user sees.  If the values don't match, a ValueError is raised.
        fingerprint_memo: Optional request-scoped
                 :class:`~haute._cache.GraphFingerprintMemo` shared with the
                 caller (the trace route reuses the memo from its
                 supersession-key computation) so preamble utility files are
                 hashed at most once per request.  ``None`` creates a fresh
                 memo scoped to this call.
        seed_plan: The generations the preview this trace explains was
                 computed from (its response's ``seed_plan``). The trace reads
                 exactly those that cover what it reads, leased for the whole
                 trace, and captures nothing; a retired generation, or one the
                 graph no longer produces at its point, raises
                 :class:`~haute.errors.SeedPlanExpiredError`. Empty or ``None``
                 seeds nothing, even if snapshots now exist.
        port_label: The table of a Workbench Output target the row is from (the
                 only table when ``None``): the cell is traced from the node
                 connected to that table. Ignored for any other target.

    Returns:
        TraceResult with per-node steps showing how the row was produced.
    """
    t_start = time.perf_counter()

    nodes = graph.nodes
    edges = graph.edges

    if not nodes:
        raise ValueError("Empty graph - nothing to trace")

    # Resolve target before graph preparation filters to ancestors.
    # Pass the node list in its declared order (not a set) so the topo
    # sort's insertion-order tie-break is deterministic — the previous
    # set-derived list made the chosen sink depend on CPython hash
    # randomisation across process invocations.
    if target_node_id is None:
        target_node_id = topo_sort_ids([n.id for n in nodes], edges)[-1]
    if not any(n.id == target_node_id for n in nodes):
        raise TraceTargetNotFoundError(f"Target node '{target_node_id}' not found in graph")
    if execution_context is None:
        admitted_context = create_admitted_execution_context(
            operation="execute_trace",
            profile=ExecutionProfile.PREVIEW_EAGER,
        )
        try:
            return execute_trace(
                graph,
                row_index=row_index,
                target_node_id=target_node_id,
                column=column,
                row_limit=row_limit,
                source=source,
                row_values=row_values,
                preamble_ns=preamble_ns,
                fingerprint_memo=fingerprint_memo,
                execution_context=admitted_context,
                seed_plan=seed_plan,
                port_label=port_label,
            )
        finally:
            admitted_context.release_admission(preserve_primary_error=True)

    table_fill = None
    target_port = None
    table_target = _TABLE_TRACE_TARGETS[graph.node_map[target_node_id].data.nodeType]
    if table_target is not None:
        (target_node_id, target_port, column, row_values, seed_plan, table_fill) = table_target(
            graph,
            target_node_id,
            port_label=port_label,
            column=column,
            row_values=row_values,
            seed_plan=seed_plan,
        )

    run_core = functools.partial(
        _execute_trace_core,
        graph,
        row_index=row_index,
        target_node_id=target_node_id,
        target_port=target_port,
        column=column,
        row_limit=row_limit,
        source=source,
        row_values=row_values,
        preamble_ns=preamble_ns,
        fingerprint_memo=fingerprint_memo,
        execution_context=execution_context,
        t_start=t_start,
        table_fill=table_fill,
    )

    def core(*, snapshot_plan: SeedPlan | None) -> TraceResult:
        # A trace's walk is no stage of its execution: what it raises, and what its
        # planning raises, names nodes from the graph it traces, and the inputs it reads
        # are the execution's, released as it ends whether the trace answered or raised.
        with naming_nodes_from(graph), reading_for(execution_context):
            return run_core(snapshot_plan=snapshot_plan)

    if not seed_plan:
        return core(snapshot_plan=None)
    snapshot_plan = _open_trace_seed_plan(
        graph,
        target_node_id,
        source=source,
        seed_plan=seed_plan,
        execution_context=execution_context,
    )
    with snapshot_plan:
        if not snapshot_plan.decision.seeds:
            # Nothing listed covers what the trace reads: it runs as one
            # without a plan, computing every ancestor itself.
            return core(snapshot_plan=None)
        return core(snapshot_plan=snapshot_plan)


def _open_trace_seed_plan(
    graph: PipelineGraph,
    target_node_id: str,
    *,
    source: str,
    seed_plan: Sequence[ListedSeed],
    execution_context: ExecutionContext,
) -> SeedPlan:
    """Lease the listed generations, then prepare only the inputs the trace computes.

    Preparation can move an input's pointer and with it the signatures the
    listed generations were checked against, so a plan whose preparation did
    anything is opened, and checked, again.
    """
    request = SeedPlanRequest(
        graph=graph,
        target_node_id=target_node_id,
        source=source,
        profile=ExecutionProfile.PREVIEW_EAGER,
    )
    plan = open_listed_seed_plan(request, seed_plan)
    if execution_context.admission is None:
        return plan
    executed = [node.id for node in graph.nodes if node.id in plan.decision.executed_node_ids]
    try:
        records = prepare_input_snapshots(
            executed,
            graph.node_map,
            profile=execution_context.profile,
            execution_context=execution_context,
            base_dir=preparation_base_dir(graph),
            schema_only=False,
        )
    except BaseException:
        plan.close()
        raise
    if all(record.action == "reused" for record in records):
        return plan
    plan.close()
    return open_listed_seed_plan(request, seed_plan)


def _workbench_output_trace_target(
    graph: PipelineGraph,
    target_node_id: str,
    *,
    port_label: str | None,
    column: str | None,
    row_values: dict[str, Any] | None,
    seed_plan: Sequence[ListedSeed] | None,
) -> tuple[str, str | None, str | None, dict[str, Any] | None, list[ListedSeed] | None, _TableFill]:
    """A Workbench Output's cell, traced from the node connected to its table, and the
    port of that node it is connected from, which names the frame of a node that emits
    several (a Workbench Input, one per table).

    The table holds that node's rows, so the row is the same one, and its columns are the
    frame's columns of the same names. The preview listed the seeds of every table, so only
    those in the node's lineage are kept. The last item tells the columns the frame fills,
    which only the traced frame can.
    """
    config = graph.node_map[target_node_id].data.config
    tables = workbench_output_tables(config)
    names = ", ".join(repr(table.port) for table in tables)
    name = node_display_name(graph, target_node_id)
    if port_label is None:
        if len(tables) > 1:
            raise TraceTargetUnsupportedError(
                f"Target node {name!r} is a Workbench Output: name the table the "
                f"row is from, one of {names}."
            )
        port_label = tables[0].port
    table = next((table for table in tables if table.port == port_label), None)
    if table is None:
        raise TraceTargetUnsupportedError(
            f"Target node {name!r} is a Workbench Output with no {port_label!r} "
            f"table; its tables are {names}."
        )
    edge = next(
        (e for e in graph.edges if e.target == target_node_id and e.targetHandle == port_label),
        None,
    )
    if edge is None:
        raise TraceTargetUnsupportedError(
            f"Target node {name!r} is a Workbench Output with nothing connected to "
            f"its {port_label!r} table: connect a frame to it."
        )
    if column is not None and column not in {c.name for c in table.columns}:
        raise TraceTargetUnsupportedError(
            f"Target node {name!r} is a Workbench Output whose {port_label!r} "
            f"table has no {column!r} column."
        )
    declared = {c.name: c.type for c in frame_columns(table)}
    if column is None or column in declared:
        why = (
            f"fills {column!r} with nulls, as the frame connected to it lacks the column or "
            "holds it with a type that does not fit"
        )
    else:
        why = (
            f"holds the quote's {column!r} blank, as the response gives it from the quote's "
            "quote_details"
        )
    fill = _TableFill(
        declared=declared,
        refusal=(
            f"Target node {name!r} is a Workbench Output whose {port_label!r} "
            f"table {why}, so it has no value to trace."
        ),
    )
    lineage = {edge.source, *upstream_node_ids(edge.source, graph.parents_of)}
    listed = None if seed_plan is None else [s for s in seed_plan if s.node_id in lineage]
    return edge.source, edge.sourceHandle, column, row_values, listed, fill


@dataclass(frozen=True)
class _TableFill:
    """The columns a Workbench Output's table takes from its frame: each by its name, of a
    type that fits the one it declares, so a column the frame lacks or holds with a type
    that does not fit is nulls, told once the frame is built, as is the quote's identity,
    which *declared* leaves out. *refusal* is the traced column's refusal when it is one of
    those."""

    declared: Mapping[str, str]
    refusal: str

    def fills(self, frame: pl.DataFrame, name: str) -> bool:
        return (
            name in self.declared
            and name in frame.schema
            and column_fits(self.declared[name], frame.schema[name])
        )


#: How a target of each node type is traced through one of its tables: its cell
#: is traced from the node connected to that table. ``None`` for a node type
#: whose own row is traced.
_TABLE_TRACE_TARGETS = node_type_table(
    "trace table target",
    {
        NodeType.API_INPUT: None,
        NodeType.WORKBENCH_INPUT: None,
        NodeType.WORKBENCH_OUTPUT: _workbench_output_trace_target,
        NodeType.DATA_INPUT: None,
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


#: Why the ancestors of a seed are not traced, completing "Not traced above the
#: snapshot of <seed>: ...".
_SEED_REASON_MESSAGES = {
    "seed_inputs_changed": "its inputs changed since the preview read it",
    "seed_recompute_refused": "recomputing it was not admitted",
    "seed_recompute_failed": "recomputing it failed",
    "seed_row_not_reproduced": "a recompute holds no row equal to the snapshot's",
    "seed_row_ambiguous": "a recompute holds several rows equal to the snapshot's",
}
# A recompute that errored is a gap; every other reason is a fact about the data.
_SEED_GAP_REASONS = frozenset({"seed_recompute_failed"})


@dataclass
class _SeedContinuation:
    """The trace above one seed, once a recompute reproduced the seed's snapshot row.

    ``reason`` is ``None`` for a proven seed and names why its ancestors are
    not traced otherwise. Rows, positions, frames and diagnostics cover the
    seed's ancestors as correlation read them from the recompute's plans.
    """

    seed_id: str
    ancestors: tuple[str, ...]
    parents_of: dict[str, list[str]]
    reason: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)
    rows: dict[str, dict[str, Any] | None] = field(default_factory=dict)
    positions: dict[str, int] = field(default_factory=dict)
    frames: dict[str, Any] = field(default_factory=dict)
    row_frames: dict[str, str] = field(default_factory=dict)
    diagnostics: list[dict[str, Any]] = field(default_factory=list)
    unresolved: dict[str, tuple[str, int]] = field(default_factory=dict)
    plans: dict[str, Any] = field(default_factory=dict)


def _above_seed_inputs_moved(
    graph: PipelineGraph,
    seed_id: str,
    *,
    source: str,
    execution_context: ExecutionContext,
    leased_identity_digest: str,
) -> bool:
    """Prepare the snapshot-backed inputs above a seed; say whether its identity moved.

    Only an admitted context prepares inputs, as a cold trace does. Preparation
    that reused every input cannot move the identity the seed was leased under.
    """
    if execution_context.admission is None:
        return False
    records = prepare_input_snapshots(
        [
            node_id
            for node_id in lineage_preparation_order(graph, seed_id, source)
            if node_id != seed_id
        ],
        graph.node_map,
        profile=execution_context.profile,
        execution_context=execution_context,
        base_dir=preparation_base_dir(graph),
        schema_only=False,
    )
    if all(record.action == "reused" for record in records):
        return False
    return node_output_identity(graph, seed_id, source=source).digest != leased_identity_digest


def _continue_above_seed(
    seed_id: str,
    *,
    seed_row: Mapping[str, Any],
    leased_identity_digest: str,
    graph: PipelineGraph,
    source: str,
    row_limit: int,
    preamble_ns: dict[str, Any] | None,
    execution_context: ExecutionContext,
    node_map: dict[str, Any],
    edge_metadata: Mapping[tuple[str, str], Sequence[tuple[str | None, str | None]]],
    alignments: Mapping[TraceEdgeKey, TraceEdgeAlignment],
    input_names: Mapping[TraceEdgeKey, str],
    child_input_names: Mapping[str, tuple[str, ...]],
    child_input_aliases: Mapping[str, Mapping[str, str]],
    selector_aliases: frozenset[str],
    column: str | None,
    work: CorrelationWork,
) -> _SeedContinuation:
    """Prove a recompute reproduces a seed's snapshot row, then trace its ancestors.

    The recompute runs on the real graph in the trace's own execution context:
    its inputs are prepared and its identity checked, it is admitted like any
    execution, and its plans are built only for the seed's lineage. The seed is
    proven when exactly one recomputed row equals every value of the snapshot
    row; only then are its ancestors correlated. Every other outcome is a
    reason on the continuation. Cancellation and the memory limit propagate.
    """
    lineage = execution_facade.prepare_graph(graph, seed_id, source=source)
    ancestors = tuple(node_id for node_id in lineage.order if node_id != seed_id)
    continuation = _SeedContinuation(
        seed_id=seed_id,
        ancestors=ancestors,
        parents_of={node_id: list(parents) for node_id, parents in lineage.parents_of.items()},
    )
    if not ancestors:
        return continuation
    # Planning replaces the context's projection plan with the seed lineage's;
    # the rest of the trace reads the trace's own.
    trace_plan = execution_context.projection_plan
    try:
        if _above_seed_inputs_moved(
            graph,
            seed_id,
            source=source,
            execution_context=execution_context,
            leased_identity_digest=leased_identity_digest,
        ):
            continuation.reason = "seed_inputs_changed"
            return continuation
        execution_facade.plan_execution_strategy(
            execution_facade.ProjectionRequest(
                graph=graph,
                target_node_id=seed_id,
                profile=execution_context.profile,
                source=source,
            ),
            execution_context=execution_context,
            materialising_node_ids=(*ancestors, seed_id),
        )
        plans = _build_trace_plans(
            graph=graph,
            target_node_id=seed_id,
            row_limit=row_limit,
            source=source,
            preamble_ns=preamble_ns,
            execution_context=execution_context,
        )
        resolver = RowScopeResolver(
            node_map=node_map,
            prefixes={},
            alignments=alignments,
            edge_metadata=edge_metadata,
            input_names=input_names,
            child_input_names=child_input_names,
            plans=lambda: plans,
            frames={},
            head_resolved=set(),
            execution_context=execution_context,
            selector_aliases=selector_aliases,
            child_input_aliases=child_input_aliases,
            node_name=functools.partial(node_display_name, graph),
        )
        proof = _lookup_clicked_row(resolver, seed_id, seed_row)
        if proof is None:
            raise ValueError(
                f"the snapshot row of {node_display_name(graph, seed_id)!r} cannot be compared "
                "with its recompute"
            )
        if proof.height != 1:
            continuation.reason = (
                "seed_row_not_reproduced" if proof.height == 0 else "seed_row_ambiguous"
            )
            return continuation
        resolver.frames[seed_id] = proof
        resolver.record_unique_row(seed_id, proof)
        rows = _correlate_rows_posthoc(
            resolver.frames,
            list(lineage.order),
            continuation.parents_of,
            seed_id,
            0,
            node_map=node_map,
            row_scope=resolver,
            diagnostics=continuation.diagnostics,
            unresolved=continuation.unresolved,
            traced_column=column,
            work=work,
            row_positions=continuation.positions,
        )
    except ExecutionCancelledError:
        raise
    except BoundedMemoryUnsupportedError as exc:
        continuation.reason = "seed_recompute_refused"
        continuation.detail = {
            "reason_code": getattr(exc, "reason_code", None) or exc.error_code,
            "error": str(exc),
        }
        return continuation
    except Exception as exc:  # the ancestors become a visible, logged gap
        if memory_error_in(exc) is not None:
            raise
        logger.warning(
            "trace_seed_recompute_failed",
            seed=seed_id,
            error_type=type(exc).__name__,
            error=str(exc),
            exc_info=True,
        )
        continuation.reason = "seed_recompute_failed"
        continuation.detail = {"error_type": type(exc).__name__, "error": str(exc)}
        return continuation
    finally:
        execution_context.projection_plan = trace_plan
    continuation.rows = {node_id: rows.get(node_id) for node_id in ancestors}
    continuation.frames = {
        node_id: resolver.frames[node_id] for node_id in ancestors if node_id in resolver.frames
    }
    continuation.row_frames = {
        node_id: handle for node_id, handle in resolver.row_frames.items() if node_id in ancestors
    }
    continuation.plans = {node_id: plans[node_id] for node_id in ancestors if node_id in plans}
    return continuation


def _merge_seed_continuations(
    continuations: Sequence[_SeedContinuation],
    *,
    node_name: Callable[[str], str],
    cached_rows: dict[str, dict[str, Any] | None],
    row_positions: dict[str, int],
    frames: dict[str, Any],
    row_frames: dict[str, str],
    diagnostics: list[dict[str, Any]],
    unresolved: dict[str, tuple[str, int]],
) -> tuple[frozenset[str], frozenset[str]]:
    """Fold each seed's continuation into the trace, in place.

    Proven continuations go first, so an ancestor one of them traced is never
    reported for another seed's failure. An ancestor another path already
    resolved must hold the same row, else neither is shown. The evidence of a
    failed attempt a continuation superseded is dropped with it. Returns the
    proven seeds and the ancestors reported for an unproven seed, which have no
    schema to judge column relevance by. *node_name* names a node in a diagnostic's
    message.
    """
    proven: set[str] = set()
    reported: set[str] = set()
    # Each node a continuation resolved after an earlier path failed on it, with
    # the diagnostics count then: the evidence before it is superseded.
    superseded: dict[str, int] = {}
    # A node two paths gave different rows stays unshown for the whole trace.
    conflicted: set[str] = set()
    for continuation in sorted(continuations, key=lambda item: item.reason is not None):
        seed_id = continuation.seed_id
        if continuation.reason is None:
            proven.add(seed_id)
            taken: set[str] = set()
            for node_id in continuation.ancestors:
                row = continuation.rows.get(node_id)
                existing = cached_rows.get(node_id)
                if node_id in conflicted:
                    continue
                if row is None:
                    if (
                        existing is None
                        and node_id not in unresolved
                        and node_id in continuation.unresolved
                    ):
                        taken.add(node_id)
                    continue
                if existing is not None:
                    if existing != row:
                        conflicted.add(node_id)
                        cached_rows[node_id] = None
                        row_positions.pop(node_id, None)
                        diagnostics.append(
                            _ancestor_conflict_diagnostic(node_name, node_id, seed_id)
                        )
                        unresolved[node_id] = ("ancestor_row_conflict", len(diagnostics) - 1)
                    continue
                if node_id in unresolved:
                    superseded[node_id] = len(diagnostics)
                    del unresolved[node_id]
                cached_rows[node_id] = row
                if node_id in continuation.positions:
                    row_positions[node_id] = continuation.positions[node_id]
                if node_id in continuation.row_frames:
                    row_frames[node_id] = continuation.row_frames[node_id]
                taken.add(node_id)
            index_of: dict[int, int] = {}
            for index, diagnostic in enumerate(continuation.diagnostics):
                if diagnostic.get("node_id") in taken:
                    index_of[index] = len(diagnostics)
                    diagnostics.append(diagnostic)
            for node_id in taken:
                if node_id in continuation.frames:
                    frames[node_id] = continuation.frames[node_id]
                if cached_rows.get(node_id) is None:
                    reason, index = continuation.unresolved[node_id]
                    unresolved[node_id] = (reason, index_of[index])
            continue
        reason = continuation.reason
        label = node_name(seed_id)
        for node_id in continuation.ancestors:
            if cached_rows.get(node_id) is not None or node_id in unresolved:
                continue
            diagnostics.append(
                {
                    "code": reason,
                    "severity": "warning" if reason in _SEED_GAP_REASONS else "info",
                    "reason": reason,
                    "message": (
                        f"Not traced above the snapshot of {label}: "
                        f"{_SEED_REASON_MESSAGES[reason]}."
                    ),
                    "node_id": node_id,
                    "seed_node_ids": [seed_id],
                    **continuation.detail,
                }
            )
            unresolved[node_id] = (reason, len(diagnostics) - 1)
            reported.add(node_id)
    if superseded:
        _drop_superseded_diagnostics(diagnostics, unresolved, superseded)
    return frozenset(proven), frozenset(reported)


def _ancestor_conflict_diagnostic(
    node_name: Callable[[str], str], node_id: str, seed_id: str
) -> dict[str, Any]:
    label = node_name(seed_id)
    return {
        "code": "ancestor_row_conflict",
        "severity": "warning",
        "reason": "ancestor_row_conflict",
        "message": (
            f"Tracing above the snapshot of {label} reached another row of node "
            f"{node_name(node_id)!r} than the trace did through its other children; "
            "neither is shown."
        ),
        "node_id": node_id,
        "seed_node_ids": [seed_id],
    }


def _drop_superseded_diagnostics(
    diagnostics: list[dict[str, Any]],
    unresolved: dict[str, tuple[str, int]],
    superseded: Mapping[str, int],
) -> None:
    """Remove failed-attempt evidence for nodes a continuation later resolved.

    *superseded* maps each such node to the diagnostics count when it was
    resolved; its entries before that point are dropped, and every omission's
    link is kept valid.
    """
    kept: list[dict[str, Any]] = []
    index_of: dict[int, int] = {}
    for index, diagnostic in enumerate(diagnostics):
        node_id = diagnostic.get("node_id")
        if isinstance(node_id, str) and index < superseded.get(node_id, -1):
            continue
        index_of[index] = len(kept)
        kept.append(diagnostic)
    diagnostics[:] = kept
    for node_id, (reason, index) in list(unresolved.items()):
        unresolved[node_id] = (reason, index_of[index])


def _execute_trace_core(
    graph: PipelineGraph,
    *,
    row_index: int,
    target_node_id: str,
    column: str | None,
    row_limit: int,
    source: str,
    row_values: dict[str, Any] | None,
    preamble_ns: dict[str, Any] | None,
    fingerprint_memo: GraphFingerprintMemo | None,
    execution_context: ExecutionContext,
    snapshot_plan: SeedPlan | None,
    t_start: float,
    table_fill: _TableFill | None = None,
    target_port: str | None = None,
) -> TraceResult:
    """One trace, under the plan its preview listed when that plan seeds anything.

    *table_fill* tells a Workbench Output's columns its traced frame fills: the traced
    column's refusal is raised when the frame does not fill it, and the clicked values it
    does not fill, nulls in the table, are not matched against the frame.
    *target_port* names the frame of a target that emits several, the one traced.
    """
    nodes = graph.nodes
    requested_columns = _requested_preview_columns_from_row(row_values, column)
    # A cold trace executes the graph itself, so it prepares its own snapshot
    # inputs first — before the strategy is planned and before the lineage cache
    # key is computed, so a refreshed generation is the one this entry is keyed
    # by. Only an admitted context can spawn the hard-capped build. A seed plan
    # already prepared exactly the inputs this trace computes.
    if snapshot_plan is None and execution_context.admission is not None:
        prepare_input_snapshots(
            lineage_preparation_order(graph, target_node_id, source),
            graph.node_map,
            profile=execution_context.profile,
            execution_context=execution_context,
            base_dir=preparation_base_dir(graph),
            schema_only=False,
        )
    execution_facade.plan_execution_strategy(
        execution_facade.ProjectionRequest(
            graph=graph,
            target_node_id=target_node_id,
            profile=execution_context.profile,
            required_columns_by_node=(
                {target_node_id: requested_columns} if requested_columns is not None else None
            ),
            source=source,
        ),
        execution_context=execution_context,
        # Work a seed covers is neither admitted nor estimated: the trace reads
        # the seed's generation instead of recomputing it.
        **_planned_strategy_scope(graph, snapshot_plan),
    )

    # ---------- Eager execution with a byte-bounded LRU cache ----------
    # Model-scoring nodes can take ~1s on large datasets (678K rows).
    # The pipeline structure doesn't change between trace clicks — only the
    # row_index and column change.  Cache the materialized DataFrames and
    # reuse them: first click ~1.7s, subsequent clicks <10ms.
    # A caller (the trace route) may pass in the request-scoped memo it
    # already used for the supersession key, so the preamble's utility
    # files are hashed once per request rather than once per call.
    if fingerprint_memo is None:
        fingerprint_memo = GraphFingerprintMemo()
    # The shared lineage key scopes both graph structure and runtime inputs
    # to this target's source-selected ancestors. The same full-materialisation
    # identity is used by preview, which makes reuse explicit rather than a
    # private reconstruction of executor key text.
    fp = execution_facade.preview_lineage_cache_key(
        graph,
        target_node_id=target_node_id,
        source=source,
        requested_columns=None,
        initial_column_limit=None,
        row_limit=row_limit,
        port_label=None,
        enforce_contracts=True,
        materialisation_scope="full",
        memo=fingerprint_memo,
        seed_plan_fingerprint=(
            _seeded_fingerprint(snapshot_plan.decision) if snapshot_plan is not None else None
        ),
    )
    prepared_lineage = execution_facade.prepare_graph(graph, target_node_id, source=source)
    selector_aliases = preamble_selector_aliases(graph.preamble or "")
    alignments, lineage_input_names, child_input_names, child_input_aliases = (
        _trace_lineage_alignments(prepared_lineage, selector_aliases)
    )
    prefixes = trace_head_prefixes(
        prepared_lineage.order,
        alignments,
        target_node_id=target_node_id,
        row_limit=row_limit,
    )

    cached = _cache.get(fp)
    if cached is not None:
        cache_hit = True
        execution_origin = "trace_cache"
        logger.debug(
            "trace_cache_hit",
            fingerprint=fp[:8],
            target=target_node_id,
            cached_nodes=len(cached["eager_outputs"]),
        )
        eager_outputs = cached["eager_outputs"]
        order = cached["order"]
        parents_of = cached["parents_of"]
        node_map = cached["node_map"]
        plans = None
    else:
        cache_hit = False
        logger.debug(
            "trace_cache_miss",
            fingerprint=fp[:8],
            target=target_node_id,
            prev_fingerprint=(_cache.most_recent_key or "")[:8],
        )

        execution_origin = "fresh_execution"
        (
            eager_outputs,
            order,
            parents_of,
            node_map,
            plans,
        ) = _materialize_eager_outputs(
            graph=graph,
            target_node_id=target_node_id,
            row_limit=row_limit,
            prefixes=prefixes,
            source=source,
            preamble_ns=preamble_ns,
            execution_context=execution_context,
            snapshot_plan=snapshot_plan,
        )

        # Populate cache — unmodified DataFrames from the single execution
        _cache.put(
            fp,
            {
                "eager_outputs": eager_outputs,
                "order": order,
                "parents_of": parents_of,
                "node_map": node_map,
            },
        )

    seeded_ids = (
        frozenset(snapshot_plan.decision.seeds) if snapshot_plan is not None else frozenset()
    )
    if seeded_ids:
        # A seeded point's row is read, not derived: correlation below it stops
        # there, as at any other source, until a recompute proves the row.
        parents_of = {
            node_id: ([] if node_id in seeded_ids else list(parent_ids))
            for node_id, parent_ids in parents_of.items()
        }

    # Multi-frame sources (e.g. a ≥2-table apiInput) store a
    # dict[label, DataFrame] in eager_outputs; a trace must target a node
    # downstream of a specific frame, never the bundle itself.
    target_output = eager_outputs.get(target_node_id)
    if isinstance(target_output, dict) and isinstance(target_output.get(target_port), pl.DataFrame):
        # The frame the traced cell came from, as a Workbench Output's table takes it.
        target_output = target_output[target_port]
        eager_outputs = {**eager_outputs, target_node_id: target_output}
    if isinstance(target_output, dict):
        raise TraceTargetUnsupportedError(
            f"Target node {node_display_name(graph, target_node_id)!r} emits multiple frames; "
            "trace a node downstream of a specific frame instead."
        )
    if not isinstance(target_output, pl.DataFrame):
        # The walk raises a node's failure and always collects the target, and
        # the cache holds only completed walks.
        raise RuntimeError(f"Trace target {target_node_id!r} produced no frame")
    if table_fill is not None:
        if column is not None and not table_fill.fills(target_output, column):
            raise TraceTargetUnsupportedError(table_fill.refusal)
        if row_values is not None:
            row_values = {
                name: value
                for name, value in row_values.items()
                if table_fill.fills(target_output, name)
            }

    # Preserve every physical edge.  Edge Join input roles are defined by
    # targetHandle, and a multi-frame source can feed both roles of one join.
    edge_metadata: dict[tuple[str, str], list[tuple[str | None, str | None]]] = {}
    incoming_edges_of: dict[str, list[GraphEdge]] = {}
    for e in graph.edges:
        edge_metadata.setdefault((e.source, e.target), []).append((e.sourceHandle, e.targetHandle))
        incoming_edges_of.setdefault(e.target, []).append(e)
    source_frames_of = {
        pair: [source_handle for source_handle, _ in metadata_edges]
        for pair, metadata_edges in edge_metadata.items()
    }
    edge_join_roles: dict[str, tuple[str, str]] = {}
    join_inputs: dict[str, JoinInputs] = {}
    for node in nodes:
        if not joins_by_role(node.data.nodeType):
            continue
        roles = edge_join_role_edges(node, edge_metadata)
        edge_join_roles[node.id] = (roles.base.source_id, roles.join.source_id)
        join_inputs[node.id] = JoinInputs(
            base=(roles.base.source_id, roles.base.source_handle),
            join=(roles.join.source_id, roles.join.source_handle),
        )

    # Plans hold Python scans bound to this request's execution context, so they
    # are built per request and never cached with the head frames.
    plan_state: dict[str, Any] = {"plans": plans}

    def _lineage_plans() -> dict[str, Any]:
        if plan_state["plans"] is None:
            plan_state["plans"] = _build_trace_plans(
                graph=graph,
                target_node_id=target_node_id,
                row_limit=row_limit,
                source=source,
                preamble_ns=preamble_ns,
                execution_context=execution_context,
                snapshot_plan=snapshot_plan,
            )
        return cast(dict[str, Any], plan_state["plans"])

    # Row-scoped lookups belong to this click only; never write them into the
    # cached head frames another click reuses.
    frames: dict[str, Any] = dict(eager_outputs)
    row_scope = RowScopeResolver(
        node_map=node_map,
        prefixes=prefixes,
        alignments=alignments,
        edge_metadata=edge_metadata,
        input_names=lineage_input_names,
        child_input_names=child_input_names,
        plans=_lineage_plans,
        frames=frames,
        head_resolved={target_node_id},
        execution_context=execution_context,
        selector_aliases=selector_aliases,
        child_input_aliases=child_input_aliases,
        node_name=functools.partial(node_display_name, graph),
    )

    # ---------- Verify row identity ----------
    # If the frontend sent the clicked row's values, verify that the
    # DataFrame at the target node has the same values at row_index.
    # A mismatch means the preview and trace are using different
    # DataFrames (e.g., due to non-deterministic Polars join ordering
    # after a cache miss).
    if row_values is not None:
        target_df = target_output
        row_matches = False
        if row_index < len(target_df):
            shared = [column for column in row_values if column in target_df.columns]
            row_matches = (
                bool(shared)
                and _match_rows_vectorized(
                    target_df.slice(row_index, 1),
                    row_values,
                    shared,
                ).status
                is _RowMatchStatus.UNIQUE_STRICT
            )

        if not row_matches:
            # The backend preview cache can be evicted between the GUI
            # preview request and the user's trace click. A cold trace
            # may still reproduce the clicked row, but joins can reorder
            # rows. Treat the clicked values as the source of truth and
            # relocate the target row before correlating upstream rows.
            matched_index = _find_target_row_index(
                target_df,
                row_values,
                node_id=target_node_id,
            )
            if matched_index is None:
                # The clicked row lies outside the limited target frame: look
                # it up in the target's uncapped plan. No head frame then
                # proves any ancestor's lineage.
                target_lookup = _lookup_clicked_row(row_scope, target_node_id, row_values)
                if target_lookup is not None:
                    matched_index = _find_target_row_index(
                        target_lookup,
                        row_values,
                        node_id=target_node_id,
                    )
                    if matched_index is not None:
                        frames[target_node_id] = target_lookup
                        target_output = target_lookup
                        row_scope.head_resolved.clear()
                        if target_lookup.height == 1:
                            row_scope.record_unique_row(target_node_id, target_lookup)
            if matched_index is not None:
                row_index = matched_index
            else:
                raise TraceRowMismatchError(
                    "Trace data does not match the preview row. "
                    "The preview data may have changed. "
                    "Please click the node to refresh, then retry."
                )

    correlation_diagnostics: list[dict[str, Any]] = []
    unresolved_rows: dict[str, tuple[str, int]] = {}
    row_positions: dict[str, int] = {}
    correlation_work = CorrelationWork()
    correlation_started = time.perf_counter()

    # Extract correct row from each node via post-hoc correlation
    try:
        cached_rows = _correlate_rows_posthoc(
            frames,
            order,
            parents_of,
            target_node_id,
            row_index,
            node_map=node_map,
            row_scope=row_scope,
            diagnostics=correlation_diagnostics,
            unresolved=unresolved_rows,
            traced_column=column,
            work=correlation_work,
            row_positions=row_positions,
        )
    finally:
        duration_ms = max(0.0, (time.perf_counter() - correlation_started) * 1000)
        logger.info(
            "trace_correlation_completed",
            execution_origin=execution_origin,
            duration_ms=duration_ms,
            candidate_frames_considered=correlation_work.candidate_frames_considered,
            match_scans=correlation_work.match_scans,
            rows_scanned=correlation_work.rows_scanned,
            key_columns_scanned=correlation_work.key_columns_scanned,
            comparison_cells=correlation_work.comparison_cells,
            ambiguity_count=correlation_work.ambiguity_count,
        )

    # ---------- Above each seed: prove the snapshot row, then trace ----------
    continuations: list[_SeedContinuation] = []
    if snapshot_plan is not None:
        for seed_id, seed_decision in snapshot_plan.decision.seeds.items():
            seed_row = cached_rows.get(seed_id)
            if not seed_row:
                continue
            continuation_started = time.perf_counter()
            continuation_work = CorrelationWork()
            continuation = _continue_above_seed(
                seed_id,
                seed_row=seed_row,
                leased_identity_digest=seed_decision.identity.digest,
                graph=graph,
                source=source,
                row_limit=row_limit,
                preamble_ns=preamble_ns,
                execution_context=execution_context,
                node_map=node_map,
                edge_metadata=edge_metadata,
                alignments=alignments,
                input_names=lineage_input_names,
                child_input_names=child_input_names,
                child_input_aliases=child_input_aliases,
                selector_aliases=selector_aliases,
                column=column,
                work=continuation_work,
            )
            logger.info(
                "trace_seed_continued",
                seed=seed_id,
                reason=continuation.reason,
                ancestors=len(continuation.ancestors),
                duration_ms=max(0.0, (time.perf_counter() - continuation_started) * 1000),
                match_scans=continuation_work.match_scans,
                rows_scanned=continuation_work.rows_scanned,
            )
            continuations.append(continuation)
    reproduced_seeds, reported_above_seeds = _merge_seed_continuations(
        continuations,
        node_name=functools.partial(node_display_name, graph),
        cached_rows=cached_rows,
        row_positions=row_positions,
        frames=frames,
        row_frames=row_scope.row_frames,
        diagnostics=correlation_diagnostics,
        unresolved=unresolved_rows,
    )
    # A proven seed regains its parents; the ancestors traced above it bring
    # theirs. Source ids follow from these final parents.
    for continuation in continuations:
        if continuation.reason is not None:
            continue
        for node_id in (*continuation.ancestors, continuation.seed_id):
            parents_of[node_id] = list(continuation.parents_of.get(node_id, ()))

    # ---------- Build trace steps from cached rows ----------
    # Ranks are positions in the whole lineage, so a node a seed skipped keeps
    # its place among the steps that did run.
    rank_order = list(prepared_lineage.order) if snapshot_plan is not None else order
    source_ids = {node_id for node_id in rank_order if not parents_of.get(node_id)}
    steps = _assemble_steps(
        order=rank_order,
        source_ids=source_ids,
        node_map=node_map,
        name_of=functools.partial(node_display_name, graph),
        parents_of=parents_of,
        cached_rows=cached_rows,
        typed_rows=_TypedRows(
            frames=frames,
            positions=row_positions,
            source_frames_of=source_frames_of,
            cached_rows=cached_rows,
        ),
        row_frames=row_scope.row_frames,
        source_frames_of=source_frames_of,
    )
    if snapshot_plan is not None:
        for step in steps:
            seed = snapshot_plan.decision.seeds.get(step.node_id)
            if seed is not None:
                step.snapshot_generation_id = seed.generation_id
                step.snapshot_reproduced = step.node_id in reproduced_seeds
    identical_row_counts = {
        diagnostic["node_id"]: diagnostic["candidate_count"]
        for diagnostic in correlation_diagnostics
        if diagnostic.get("code") == "identical_row_match"
    }
    for step in steps:
        step.identical_row_count = identical_row_counts.get(step.node_id)

    # ---------- Enrich steps with expression/detail data ----------
    # A seeded step no recompute reproduced stays in the list — it is where
    # downstream provenance ends — but enrichment never reconstructs its own
    # calculation. Formulas are evaluated with the names the node code ran
    # with: the compiled preamble (cached per process), then any
    # caller-supplied names.
    above_seed_plans = {
        node_id: plan
        for continuation in continuations
        if continuation.reason is None
        for node_id, plan in continuation.plans.items()
    }

    def _enrichment_plans() -> dict[str, Any]:
        return {**above_seed_plans, **_lineage_plans()}

    formula_names = node_code_globals(_trace_preamble_ns(graph, preamble_ns), graph, source)
    _enrich_steps(
        steps,
        node_map,
        frames,
        parents_of,
        column,
        source,
        preamble_ns=formula_names,
        source_frames_of=source_frames_of,
        incoming_edges_of=incoming_edges_of,
        lineage_plans=_enrichment_plans,
    )

    # ---------- Column relevance: the value's lineage, then prune ----------
    lineage: ValueLineage | None = None
    if column:
        lineage = trace_value_lineage(
            column=column,
            target_node_id=target_node_id,
            steps=steps,
            order=rank_order,
            parents_of=parents_of,
            node_map=node_map,
            attempted=unresolved_rows.keys(),
            output_columns=lambda node_id, handle: _frame_columns(frames.get(node_id), handle),
            source_handles=source_frames_of,
            join_inputs=join_inputs,
        )
        traced_steps = steps
        steps = _prune_to_column_relevance(steps, column, parents_of, node_map, lineage)
        _attach_derivations(steps, lineage, node_map, formula_names)
        _attach_input_sources(
            steps,
            traced_steps,
            column,
            lineage,
            node_map,
            formula_names,
            name_of=functools.partial(node_display_name, graph),
        )

    # A node not traced above a seed was never computed for this trace, so no
    # schema says whether it bears on a traced column: it is always reported.
    omissions = _build_trace_omissions(
        unresolved_rows=unresolved_rows,
        order=rank_order,
        node_map=node_map,
        lineage=lineage,
        always_relevant=reported_above_seeds,
        name_of=functools.partial(node_display_name, graph),
    )

    # ---------- Output value (already in cache from batch collect) ----------
    target_row = cached_rows.get(target_node_id) or {}
    output_value = target_row.get(column) if column else target_row

    row_id_column, row_id_value = request_row_identity(nodes, target_row)

    total_ms = round((time.perf_counter() - t_start) * 1000, 2)

    logger.info(
        "trace_executed",
        target=target_node_id,
        row_index=row_index,
        column=column,
        steps=len(steps),
        cache_hit=cache_hit,
        duration_ms=total_ms,
    )

    # Build waterfall from trace steps — derives each contribution from
    # consecutive observed output values along the traced path and must
    # reconcile with the traced output value displayed beside it (C8).
    waterfall_data: list[dict[str, Any]] | dict[str, Any] | None = None
    if column:
        integer_output_node_ids = _integer_output_node_ids(frames, steps, column)
        waterfall_data = build_waterfall_from_steps(
            steps,
            column,
            target_node_id=target_node_id,
            final_output_value=output_value,
            parents_of=parents_of,
            node_map=node_map,
            edge_join_roles=edge_join_roles,
            integer_output_node_ids=integer_output_node_ids,
            final_output_is_integer=_is_integer_output_column(
                frames,
                target_node_id,
                column,
            ),
        )

    return TraceResult(
        target_node_id=target_node_id,
        row_index=row_index,
        column=column,
        output_value=output_value,
        steps=steps,
        omissions=omissions,
        row_id_column=row_id_column,
        row_id_value=row_id_value,
        total_nodes_in_pipeline=len(nodes),
        nodes_in_trace=len(steps) + len(omissions),
        execution_ms=total_ms,
        waterfall=waterfall_data,
        correlation_diagnostics=correlation_diagnostics,
        generated_at=_utc_now_iso(),
        pipeline_source=graph.source_file or None,
        execution_origin=execution_origin,
    )


# ---------------------------------------------------------------------------
# execute_trace internals — materialize, assemble, prune
# ---------------------------------------------------------------------------


def _materialize_eager_outputs(
    *,
    graph: PipelineGraph,
    target_node_id: str,
    row_limit: int,
    prefixes: Mapping[str, int],
    source: str,
    preamble_ns: dict[str, Any] | None,
    execution_context: ExecutionContext | None,
    snapshot_plan: SeedPlan | None = None,
) -> tuple[
    dict[str, pl.DataFrame | dict[str, pl.DataFrame]],
    list[str],
    dict[str, list[str]],
    dict[str, Any],
    dict[str, Any],
]:
    """Execute the trace lineage for the trace cache.

    Only head-framed nodes (those whose own first *prefixes* rows contain the
    target preview's lineage) are materialised, each to its prefix length.
    If the frontend supplied clicked row values, execute_trace verifies or
    relocates the target row before correlation so the trace stays anchored
    to the preview row the user clicked.

    Returns ``(eager_outputs, order, parents_of, node_map, plans)``, where
    ``plans`` holds every lineage node's uncapped runtime plan.
    """
    # Run the graph — if it fails, let the original exception
    # propagate unchanged.  Previous versions of this code
    # regex-matched "unable to find column" in the error message
    # and silently retried with swallow_errors=True, which masked
    # genuine column-name typos whenever another node in the graph
    # happened to define the same kwarg name.  Fail loudly instead.
    result = walk_graph(
        graph,
        _build_node_fn,
        policy=CollectPolicy.display(
            collect=prefixes,
            row_limit=row_limit,
            row_limits_by_node=prefixes,
        ),
        target_node_id=target_node_id,
        preamble_ns=_trace_preamble_ns(graph, preamble_ns) or None,
        source=source,
        execution_context=execution_context,
        snapshot_plan=snapshot_plan,
    )
    eager_outputs = {nid: df for nid, df in result.collected.items() if df is not None}
    order = result.run_order
    parents_of = result.parents_of
    node_map = result.node_map
    return (
        eager_outputs,
        order,
        parents_of,
        node_map,
        dict(result.frames),
    )


def _build_trace_plans(
    *,
    graph: PipelineGraph,
    target_node_id: str,
    row_limit: int,
    source: str,
    preamble_ns: dict[str, Any] | None,
    execution_context: ExecutionContext | None,
    snapshot_plan: SeedPlan | None = None,
) -> dict[str, Any]:
    """Build the uncapped runtime plan of every lineage node without collecting."""
    result = walk_graph(
        graph,
        _build_node_fn,
        policy=CollectPolicy.display(collect=(), row_limit=row_limit),
        target_node_id=target_node_id,
        preamble_ns=_trace_preamble_ns(graph, preamble_ns) or None,
        source=source,
        execution_context=execution_context,
        snapshot_plan=snapshot_plan,
    )
    return dict(result.frames)


def _trace_preamble_ns(graph: PipelineGraph, preamble_ns: dict[str, Any] | None) -> dict[str, Any]:
    """The names node code runs with: the compiled preamble, then the caller's.

    Caller-supplied names win, for test convenience.
    """
    return {
        **_compile_preamble(graph.preamble or "", pipeline_dir=graph_pipeline_dir(graph)),
        **(preamble_ns or {}),
    }


def _planned_strategy_scope(graph: PipelineGraph, snapshot_plan: SeedPlan | None) -> dict[str, Any]:
    """Strategy planning scoped to what a planned execution builds, estimated from its seeds."""
    if snapshot_plan is None:
        return {}
    return {
        "materialising_node_ids": snapshot_plan.decision.executed_node_ids,
        "estimation_graph": snapshot_plan.estimation_graph(graph),
    }


def _trace_lineage_alignments(
    prepared: Any,
    selector_aliases: frozenset[str] = frozenset(),
) -> tuple[
    dict[TraceEdgeKey, TraceEdgeAlignment],
    dict[TraceEdgeKey, str],
    dict[str, tuple[str, ...]],
    dict[str, dict[str, str]],
]:
    """Classify every physical lineage edge for limited-preview tracing.

    Input names are keyed by physical edge: one source may feed several ports of
    a child, each under its own executable name.
    """
    input_names: dict[TraceEdgeKey, str] = {}
    child_inputs: dict[str, list[str]] = {}
    for edge in prepared.relevant_edges:
        try:
            name = edge_input_name(
                edge,
                prepared.node_map[edge.source],
                submodels=prepared.submodels,
            )
        except ValueError:
            # As in projection, the edge's target builder is the fail-loud point:
            # executing the trace refuses the malformed edge with the ports it
            # could name, before any correlation reads these names.
            continue
        input_names[(edge.source, edge.target, edge.sourceHandle, edge.targetHandle)] = name
        child_inputs.setdefault(edge.target, []).append(name)
    # A Transform's or Load File's ``input_mapping`` lets its code name an input
    # by a stable logical name (``logical -> current edge name``); the executor
    # binds both, so the trace analysers must read both too.
    input_aliases: dict[str, dict[str, str]] = {}
    for target, names in child_inputs.items():
        node = prepared.node_map[target]
        mapping = node.data.config.get("input_mapping")
        if not stepped_surface_allows_input_references(node.data.nodeType) or not isinstance(
            mapping, dict
        ):
            continue
        aliases = {
            logical: current
            for logical, current in mapping.items()
            if isinstance(logical, str) and logical and current in names and logical not in names
        }
        if aliases:
            input_aliases[target] = aliases
    alignments: dict[TraceEdgeKey, TraceEdgeAlignment] = {}
    for edge in prepared.relevant_edges:
        key = (edge.source, edge.target, edge.sourceHandle, edge.targetHandle)
        alignments[key] = trace_edge_alignment(
            prepared.node_map[edge.target],
            target_role=edge.targetHandle,
            edge_input=input_names.get(key),
            input_names=tuple(child_inputs.get(edge.target, ())),
            selector_aliases=selector_aliases,
            input_aliases=input_aliases.get(edge.target),
        )
    return (
        alignments,
        input_names,
        {child: tuple(names) for child, names in child_inputs.items()},
        input_aliases,
    )


def _lookup_clicked_row(
    row_scope: RowScopeResolver,
    target_node_id: str,
    row_values: Mapping[str, Any],
) -> pl.DataFrame | None:
    """Look the clicked preview row up in the target's uncapped plan."""
    schema = row_scope.schema_for(target_node_id, None)
    if schema is None:
        return None
    columns = set(schema.names())
    values = {name: value for name, value in row_values.items() if name in columns}
    if not values:
        return None
    return row_scope.lookup(target_node_id, None, values)


@dataclass(frozen=True)
class _TypedRows:
    """The correlated rows as one-row frames, sliced from the frames they were read in."""

    frames: Mapping[str, Any]
    positions: Mapping[str, int]
    source_frames_of: Mapping[tuple[str, str], Sequence[str | None]]
    cached_rows: Mapping[str, dict[str, Any] | None]

    def row(self, node_id: str, *, consumer: str | None = None) -> pl.DataFrame | None:
        """*node_id*'s traced row, as *consumer* reads it when that is a child.

        A multi-frame node's row is the one frame its consumer reads. The slice is
        used only when it is the very row the trace shows, so a frame that has
        since changed can never supply another row's values.
        """
        frame = self.frames.get(node_id)
        if isinstance(frame, dict):
            handles = {
                handle
                for handle in self.source_frames_of.get((node_id, consumer or ""), ())
                if handle is not None
            }
            frame = frame.get(next(iter(handles))) if len(handles) == 1 else None
        position = self.positions.get(node_id)
        shown = self.cached_rows.get(node_id)
        if not isinstance(frame, pl.DataFrame) or position is None or shown is None:
            return None
        if not 0 <= position < frame.height:
            return None
        row = frame.slice(position, 1)
        return row if _json_row(row, 0) == shown else None


def _typed_input_row(
    typed_rows: _TypedRows,
    node_id: str,
    parent_ids: Sequence[str],
    key_counts: Mapping[str, int],
) -> pl.DataFrame | None:
    """The parents' typed rows combined as ``input_values`` combines their values."""
    parts: list[pl.DataFrame] = []
    for parent_id in parent_ids:
        if typed_rows.cached_rows.get(parent_id) is None:
            continue
        parent_row = typed_rows.row(parent_id, consumer=node_id)
        if parent_row is None:
            return None
        parts.append(
            parent_row.rename(
                {
                    name: f"{parent_id}.{name}"
                    for name in parent_row.columns
                    if key_counts.get(name, 0) > 1
                }
            )
        )
    return (
        pl.DataFrame([column for part in parts for column in part.get_columns()]) if parts else None
    )


def _assemble_steps(
    *,
    order: list[str],
    source_ids: set[str],
    node_map: dict[str, Any],
    parents_of: dict[str, list[str]],
    cached_rows: dict[str, dict[str, Any] | None],
    typed_rows: _TypedRows | None = None,
    row_frames: Mapping[str, str] | None = None,
    source_frames_of: Mapping[tuple[str, str], Sequence[str | None]] | None = None,
    name_of: Callable[[str], str],
) -> list[TraceStep]:
    """Build TraceStep entries from the post-hoc-correlated per-node rows.

    Skips nodes where row correlation produced ``None`` (better to omit
    than to show wrong data). With *typed_rows*, each step also carries its
    rows as one-row frames for evaluating its formulas. *row_frames* names
    the frame a multi-frame node's row came from; a child reading none of
    that node's frames by that name (``source_frames_of``) is not given it.
    *name_of* names a step's node (``haute._node_addresses.node_display_name``).
    """
    steps: list[TraceStep] = []
    frames_read = source_frames_of or {}

    def reads_row(parent_id: str, child_id: str) -> bool:
        frame = (row_frames or {}).get(parent_id)
        return frame is None or frame in frames_read.get((parent_id, child_id), ())

    for topological_rank, nid in enumerate(order):
        is_source = nid in source_ids
        node_data = node_map[nid].data
        node_name = name_of(nid)
        node_type = node_data.nodeType

        output_row = cached_rows.get(nid)

        # Skip nodes where row correlation failed — better to show
        # nothing than to show incorrect data from a wrong row.
        # But keep nodes with empty dicts (they may still get enrichment).
        if output_row is None:
            continue

        input_row: dict[str, Any] | None
        typed_input: pl.DataFrame | None = None
        if is_source:
            input_row = None
            provenance_aliases: dict[str, str] = {}
        else:
            input_ids = [pid for pid in parents_of.get(nid, []) if reads_row(pid, nid)]
            provenance_aliases = {}
            if input_ids:
                input_row = {}
                parent_rows = {
                    pid: cached_rows.get(pid)
                    for pid in input_ids
                    if cached_rows.get(pid) is not None
                }
                key_counts: dict[str, int] = {}
                for parent_row in parent_rows.values():
                    assert parent_row is not None
                    for key in parent_row:
                        key_counts[key] = key_counts.get(key, 0) + 1
                for pid in input_ids:
                    parent_row = parent_rows.get(pid)
                    if parent_row is None:
                        # Parent row correlation failed — skip this parent
                        continue
                    for k, v in parent_row.items():
                        # Namespace every collision, irrespective of parent
                        # order: an unqualified first value would make the
                        # trace's provenance depend on graph ordering.
                        key = f"{pid}.{k}" if key_counts[k] > 1 else k
                        if key != k:
                            provenance_aliases[key] = k
                        input_row[key] = v
                if typed_rows is not None:
                    typed_input = _typed_input_row(typed_rows, nid, input_ids, key_counts)
            else:
                input_row = {}

        schema_diff = _compute_schema_diff(
            input_row,
            output_row,
            provenance_aliases=provenance_aliases,
        )

        steps.append(
            TraceStep(
                node_id=nid,
                node_name=node_name,
                node_type=node_type,
                schema_diff=schema_diff,
                input_values=input_row if input_row is not None else {},
                output_values=output_row,
                topological_rank=topological_rank,
                input_row=typed_input,
                output_row=typed_rows.row(nid) if typed_rows is not None else None,
            )
        )

    return steps


def _frame_columns(output: Any, handle: str | None) -> set[str] | None:
    """A materialised output's columns, of the frame *handle* names in a multi-frame one.

    ``None`` when unknown: nothing materialised, or no frame the handle names.
    """
    if isinstance(output, pl.DataFrame):
        return set(output.columns)
    if isinstance(output, dict):
        frame = output.get(handle) if isinstance(handle, str) else None
        return set(frame.columns) if isinstance(frame, pl.DataFrame) else None
    return None


def _build_trace_omissions(
    *,
    unresolved_rows: dict[str, tuple[str, int]],
    order: list[str],
    node_map: dict[str, Any],
    lineage: ValueLineage | None,
    always_relevant: frozenset[str] = frozenset(),
    name_of: Callable[[str], str],
) -> list[TraceOmission]:
    """Build evidence entries only for unresolved nodes relevant to the trace.

    Successful column pruning is deliberately not represented as a gap. In a
    column trace an unresolved node is relevant when the traced value's
    *lineage* reaches it; the lineage treats an unresolved node's derivation as
    unknown, so every attempted ancestor above one it reaches stays relevant.
    *name_of* names an omitted node (``haute._node_addresses.node_display_name``).
    """
    if not unresolved_rows:
        return []

    relevant_node_ids = set(unresolved_rows)
    if lineage is not None:
        relevant_node_ids &= lineage.reached
    relevant_node_ids |= always_relevant & set(unresolved_rows)

    ranks = {node_id: rank for rank, node_id in enumerate(order)}
    omissions: list[TraceOmission] = []
    for node_id in sorted(relevant_node_ids, key=lambda value: ranks.get(value, len(order))):
        reason, diagnostic_index = unresolved_rows[node_id]
        if diagnostic_index < 0:
            # execute_trace always supplies a diagnostics list; fail clearly if
            # a future call path violates the linkable-evidence invariant.
            raise ValueError(f"Trace omission for node {node_id!r} has no correlation diagnostic")
        node = node_map[node_id]
        omissions.append(
            TraceOmission(
                node_id=node_id,
                node_name=name_of(node_id),
                node_type=node.data.nodeType,
                topological_rank=ranks[node_id],
                reason=reason,
                diagnostic_index=diagnostic_index,
            )
        )
    return omissions


def _prune_to_column_relevance(
    steps: list[TraceStep],
    column: str,
    parents_of: dict[str, list[str]],
    node_map: dict[str, Any],
    lineage: ValueLineage,
) -> list[TraceStep]:
    """Prune steps that don't contribute to *column*, and tag the kept ones from *lineage*.

    Two cases:
      1. Pass-through column (e.g. VehGas): exists in multiple nodes' output.
         Keep only nodes whose output contains the column — this prunes
         unrelated source branches (e.g. claims/exposure when tracing VehGas
         which only comes from policies).
      2. Calculated or modified column (e.g. premium): nodes that assign the
         traced column define the value seen downstream.  Their referenced
         inputs must stay in the trace even when they live on branches that do
         not themselves carry the traced column.

    A kept step is ``column_relevant`` exactly when the value's lineage
    reaches it, and its ``contributed_columns`` are the columns it computes
    for the value.
    """
    carrier_ids = {s.node_id for s in steps if _carries_column(s, column)}

    # Find nodes where the traced value is assigned.  Later modifications are
    # origins for the downstream value just as much as the first creation is.
    origin_ids = {
        s.node_id
        for s in steps
        if column in s.schema_diff.columns_added or column in s.schema_diff.columns_modified
    }

    # Also keep nodes whose code assigns the column though their row shows no
    # change (an assignment of the value it already held).
    for s in steps:
        nd = node_map.get(s.node_id)
        if nd:
            cfg = nd.data.config if isinstance(nd.data.config, dict) else {}
            if assigns_column(wrap_node_code(_effective_node_code(cfg, node_map)), column):
                origin_ids.add(s.node_id)

    # Collect ancestors that actually contribute to the formula.
    # If the expression tells us which columns are referenced (e.g.
    # burn_cost = premium * 0.7 references ["premium"]), only keep
    # ancestors that produce those columns.  This prunes unrelated
    # branches (e.g. competitor_scoring when tracing burn_cost).
    # Multiple nodes may assign the traced column; later assignments can
    # reference side-branch columns that the first creation did not.
    ref_cols: set[str] = set()
    for s in steps:
        if s.node_id in origin_ids and s.expression:
            ref_cols.update(s.expression.get("referenced_columns", []))
    # With referenced columns known, only the steps producing them lead back
    # to the ancestors kept; with none, every ancestor of an origin is kept.
    contributing_ids = set(origin_ids)
    if ref_cols:
        for s in steps:
            sd = s.schema_diff
            produced = set(sd.columns_added) | set(sd.columns_modified)
            if produced & ref_cols or any(c in s.output_values for c in ref_cols):
                contributing_ids.add(s.node_id)
    ancestor_ids = {
        ancestor
        for node_id in contributing_ids
        for ancestor in upstream_node_ids(node_id, parents_of)
    }

    keep_ids = ancestor_ids | contributing_ids | carrier_ids
    kept = [s for s in steps if s.node_id in keep_ids]
    for s in kept:
        s.column_relevant = s.node_id in lineage.reached
        s.contributed_columns = lineage.contributed_columns(s.node_id)
    return kept


def _attach_derivations(
    steps: list[TraceStep],
    lineage: ValueLineage,
    node_map: dict[str, Any],
    preamble_ns: dict[str, Any] | None,
) -> None:
    """Explain every column a kept step contributes to the traced value."""
    for step in steps:
        step.derivations = [
            _column_derivation(
                step,
                column,
                node_map,
                preamble_ns,
                _reads_payload(lineage.column_reads(step.node_id, column)),
            )
            for column in step.contributed_columns
        ]


# Levels of input sources below a formula's own, as the trace panel's tree shows them.
_INPUT_SOURCE_DEPTH = 3


def _attach_input_sources(
    steps: Sequence[TraceStep],
    traced_steps: Sequence[TraceStep],
    column: str,
    lineage: ValueLineage,
    node_map: dict[str, Any],
    preamble_ns: dict[str, Any] | None,
    *,
    name_of: Callable[[str], str],
) -> None:
    """Name the node behind every value a kept step's formula for *column* read.

    The lineage's reads say which node computed each value a column read, as
    a step's ``derivations`` do: the formula's own reads and those of its
    chain's entries. A read of the step's own value (an earlier assignment
    the chain shows, a model's prediction) and a read no single node supplied
    (no source, several, or unknown) name none. Each named node's entry
    follows its own reads the same way, *_INPUT_SOURCE_DEPTH* levels deep.
    *traced_steps* are every step of the trace, the pruned ones included.
    """
    by_id = {step.node_id: step for step in traced_steps}
    entries: dict[tuple[str, str], dict[str, Any]] = {}

    def sources(node_id: str, computed: Sequence[str], depth: int) -> dict[str, Any]:
        found: dict[str, Any] = {}
        for computed_column in computed:
            for read in lineage.column_reads(node_id, computed_column) or ():
                if read.column in found or len(read.sources) != 1:
                    continue
                (source,) = read.sources
                if source.node_id == node_id:
                    continue
                key = (source.node_id, source.column)
                if key not in entries:
                    entries[key] = _input_source_entry(
                        by_id.get(source.node_id),
                        source.node_id,
                        source.column,
                        node_map,
                        preamble_ns,
                        name_of=name_of,
                    )
                entry = dict(entries[key])
                if depth < _INPUT_SOURCE_DEPTH:
                    nested = sources(source.node_id, [source.column], depth + 1)
                    if nested:
                        entry["input_sources"] = nested
                found[read.column] = entry
        return found

    for step in steps:
        expression = step.expression
        calculation = step.calculation
        if (
            column not in step.contributed_columns
            or not isinstance(calculation, dict)
            or not isinstance(expression, dict)
            or not expression.get("expression_text")
            or expression.get("expression_type") == "opaque"
        ):
            continue
        chain = calculation.get("expression_chain")
        computed = [column]
        if isinstance(chain, list):
            computed.extend(
                entry["target_column"]
                for entry in chain
                if isinstance(entry, dict) and entry.get("target_column") != column
            )
        try:
            input_sources = sources(step.node_id, computed, 0)
        except Exception as exc:
            logger.warning(
                "input_sources_failed",
                node_id=step.node_id,
                column=column,
                error=str(exc),
                error_type=type(exc).__name__,
                exc_info=True,
            )
            calculation.setdefault("error", f"input_sources build failed: {exc}")
            calculation.setdefault("error_type", type(exc).__name__)
            continue
        if input_sources:
            calculation["input_sources"] = input_sources


def _reads_payload(reads: tuple[ColumnRead, ...] | None) -> list[dict[str, Any]] | None:
    if reads is None:
        return None
    return [
        {
            "column": read.column,
            "sources": [
                {
                    "node_id": source.node_id,
                    "column": source.column,
                    "before_code": source.before_code,
                }
                for source in read.sources
            ],
        }
        for read in reads
    ]


def _carries_column(step: TraceStep, column: str) -> bool:
    """Whether *step*'s output holds the traced column."""
    sd = step.schema_diff
    return (
        column in sd.columns_added
        or column in sd.columns_modified
        or column in sd.columns_passed
        or column in step.output_values
    )


# ---------------------------------------------------------------------------
# Serialisation - TraceResult → JSON-safe dict
# ---------------------------------------------------------------------------


def trace_result_to_dict(result: TraceResult) -> dict[str, Any]:
    """Convert a TraceResult to a JSON-serialisable dict for the API."""
    payload = {
        "target_node_id": result.target_node_id,
        "row_index": result.row_index,
        "column": result.column,
        "output_value": result.output_value,
        "steps": [
            {
                "node_id": s.node_id,
                "node_name": s.node_name,
                "node_type": s.node_type,
                "schema_diff": {
                    "columns_added": s.schema_diff.columns_added,
                    "columns_removed": s.schema_diff.columns_removed,
                    "columns_modified": s.schema_diff.columns_modified,
                    "columns_passed": s.schema_diff.columns_passed,
                },
                "input_values": s.input_values,
                "output_values": s.output_values,
                "topological_rank": s.topological_rank,
                "column_relevant": s.column_relevant,
                "contributed_columns": s.contributed_columns,
                "derivations": s.derivations,
                "expression": s.expression,
                "calculation": s.calculation,
                "node_detail": s.node_detail,
                "row_lineage_type": s.row_lineage_type,
                "snapshot_generation_id": s.snapshot_generation_id,
                "identical_row_count": s.identical_row_count,
            }
            for s in result.steps
        ],
        "omissions": [
            {
                "node_id": omission.node_id,
                "node_name": omission.node_name,
                "node_type": omission.node_type,
                "topological_rank": omission.topological_rank,
                "reason": omission.reason,
                "diagnostic_index": omission.diagnostic_index,
            }
            for omission in result.omissions
        ],
        "row_id_column": result.row_id_column,
        "row_id_value": result.row_id_value,
        "total_nodes_in_pipeline": result.total_nodes_in_pipeline,
        "nodes_in_trace": result.nodes_in_trace,
        "execution_ms": result.execution_ms,
        "waterfall": result.waterfall,
        "correlation_diagnostics": result.correlation_diagnostics,
        "generated_at": result.generated_at,
        "pipeline_source": result.pipeline_source,
        "execution_origin": result.execution_origin,
    }
    return cast(dict[str, Any], to_json_safe(payload))
