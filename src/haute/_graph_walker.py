"""The graph walker: every execution builds its frames in one walk.

A walk prepares the graph once (``_prepare_execution``), plans the column
demand it will read, builds each node's function, then visits the nodes in
topological order. At each node it routes the parents' frames along the
node's incoming edges, invokes the node through the shared
``NodeBoundaryRunner``, applies the node's own column shaping and contract
checks and, under a seed plan, captures the node into the shared snapshot
store. What differs between executions is the ``CollectPolicy`` the caller
passes: its purpose, which nodes it collects, at which row limits, and
whether a node's failure is recorded against the node or raised.

No function in this module may exceed a cyclomatic complexity of 15; ruff's
C901 rule holds that, scoped to this module (``pyproject.toml``).
"""

from __future__ import annotations

import contextlib
import gc
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from functools import partial
from typing import TYPE_CHECKING, Any, Literal, Protocol

import polars as pl

import haute.execution as execution_facade
import haute.projection as projection_planner
from haute._builders import SourceWithCode, _passthrough_fn
from haute._chunked_writes import (
    JoinRecipe,
    RecipeEquivalenceError,
    WriteRecipe,
    check_recipe_equivalence,
)
from haute._edge_join import EDGE_JOIN_DEFAULT_HOW
from haute._execute_lazy import (
    _GC_BATCH_INTERVAL,
    NodeBoundary,
    NodeBoundaryRunner,
    PreparedExecution,
    PreparedExecutionRequest,
    _build_funcs,
    _check_snapshot_plan,
    _conservative_strategy_passthrough,
    _declared_api_input_frame_schema_items,
    _edge_join_recipe,
    _extract_error_line,
    _is_plain_model_score,
    _located_step,
    _pick_source_frame,
    _PlannedCaptures,
    _prepare_execution,
    _replanned_target_preview_strategy,
    _runtime_lineage_demands,
    _runtime_projectable_source_ids,
    _schema_pairs,
    _shapes_output,
    _write_recipe,
    missing_input_columns,
    node_failure_message,
)
from haute._execution_admission import ExecutionAdmissionError
from haute._execution_context import (
    ExecutionCancelledError,
    ExecutionContext,
    ExecutionMemoryLimitExceededError,
    ExecutionProfile,
    naming_nodes_from,
    reading_for,
)
from haute._frame_bytes import frame_bytes
from haute._global_constants import node_code_globals
from haute._graph_utils import edge_input_name, resolve_orig_source_names, upstream_node_ids
from haute._input_preparation import preparation_base_dir, prepare_input_snapshots
from haute._logging import get_logger
from haute._memory_errors import memory_error_in
from haute._mlflow_model import model_resolution_scope
from haute._node_addresses import node_display_name
from haute._node_apply import resolve_workbench_input_from_config, shape_node_output
from haute._node_specs import node_spec, node_type_table
from haute._polars_dtypes import refuse_wide_integers
from haute._polars_selectors import preamble_selector_aliases
from haute._polars_utils import _malloc_trim, projected_or_carrier_columns, streaming_collect
from haute._source_cache import SourceCacheError
from haute._step_progress import StepProgress
from haute._types import GraphEdge, GraphNode, NodeType, PipelineGraph, _Frame
from haute._workbench_output import WorkbenchOutputTables, with_quote_identity
from haute.errors import (
    ContractMismatchError,
    SchemaMismatchError,
    failing_node,
    is_public_contract_error,
    mark_failing_node,
)

if TYPE_CHECKING:
    from haute._node_snapshots import NodeSnapshotArtifact
    from haute._ram_estimate import RuntimeSourceFrames
    from haute._seed_plans import SeedPlan, SeedPlanDecision

logger = get_logger(component="execute")

_RequiredColumns = Mapping[str, Iterable[str] | projection_planner.AllExceptColumns]
_SchemaItems = list[tuple[str, str]]
_Collected = pl.DataFrame | dict[str, pl.DataFrame] | None


class WalkPurpose(StrEnum):
    """Why a walk runs, which fixes how it plans and shapes its frames."""

    SINK = "sink"
    """Hand each node's lazy frame to a sink: project every edge to its planned
    demand, plan the execution strategy, prepare inputs, build write recipes. The
    rows of a node several others read are held where the run is one quote's
    (``ExecutionContext.in_memory``)."""
    DISPLAY = "display"
    """Show frames to a person (preview and trace): plan demand only from the
    caller, report every node's full schema, collect nodes under the policy's
    limits, and keep every node's plan for the caller."""
    MEASURE = "measure"
    """Measure checked nodes (the assistant's data check): build the lineage as
    a display walk does, but at each checked node collect one-row aggregates
    over its input frames and then its output ports, each cut to the row
    bound, never a frame; record each failure against the node it is
    attributed to and keep walking independent branches."""


@dataclass(frozen=True, slots=True)
class MeasuredInput:
    """One input frame of a checked node, as a measuring walk hands it to its queries."""

    position: int
    """The input's position among the node's incoming edges (the frame order it is called with)."""
    name: str
    """The input's code-visible name (the producer's id when it has none)."""
    producer: str
    port: str | None
    """The producer's frame the edge reads (its ``sourceHandle``)."""
    role: str | None
    """The edge's ``targetHandle``: an Edge Join's ``base`` or ``join``."""
    frame: pl.LazyFrame
    """The input frame cut to the walk's row bound."""


class MeasurementQueries(Protocol):
    """The one-row lazy aggregates a measuring walk collects at each checked node.

    Each query is built from frames already cut to the row bound and must
    produce exactly one row. Building a query, or resolving its schema, is
    the node's own work, so a failure there is the node's; collecting an
    input query reads the input, so a failure there is the producer's.
    """

    def input_query(self, node: GraphNode, measured: MeasuredInput) -> pl.LazyFrame:
        """The aggregate over one input frame, which reads nothing but that frame."""
        ...

    def joint_query(self, node: GraphNode, inputs: Sequence[MeasuredInput]) -> pl.LazyFrame | None:
        """An aggregate that reads several inputs together (an Edge Join's matches).

        Built once every input's aggregate collected, so it may also raise a
        failure the node's own configuration gave its input measurements: the
        inputs are counted, and the failure is the node's.
        """
        ...

    def output_query(
        self,
        node: GraphNode,
        port: str | None,
        frame: pl.LazyFrame,
        inputs: Sequence[MeasuredInput],
    ) -> pl.LazyFrame | None:
        """The aggregate over one output port, or ``None`` to leave the port unmeasured."""
        ...


@dataclass(frozen=True, slots=True)
class AttributedFailure:
    """A failure a measuring walk recorded, against the node it is attributed to."""

    node_id: str
    error: Exception
    at_or_upstream: bool
    """Raised collecting an input of a checked node: the raising operation may
    lie in an ancestor the walk does not measure."""


@dataclass(frozen=True, slots=True)
class NodeMeasurement:
    """What a measuring walk learnt about one checked node: aggregates, never a frame."""

    node_id: str
    status: Literal["measured", "failed", "upstream_failed"]
    inputs: tuple[tuple[str, Mapping[str, object]], ...] = ()
    """Each input's name and aggregate row, in edge order, for those that collected."""
    joint: Mapping[str, object] | None = None
    outputs: tuple[tuple[str | None, Mapping[str, object]], ...] = ()
    """Each measured output port and its aggregate row (``None`` for a single frame)."""
    failure: AttributedFailure | None = None
    """The node's own failure (``failed``) or the one it inherits (``upstream_failed``)."""


@dataclass(frozen=True, slots=True)
class CollectPolicy:
    """What a walk collects, at which row limits, and whether node failures are recorded."""

    purpose: WalkPurpose = WalkPurpose.SINK
    collect: frozenset[str] | None = frozenset()
    """The nodes collected into DataFrames; ``None`` collects every node the walk builds."""
    row_limit: int | None = None
    """Each collection's row limit (SQL ``LIMIT``), and the builders' interactive signal."""
    row_limits_by_node: Mapping[str, int] = field(default_factory=dict)
    column_limits_by_node: Mapping[str, int] = field(default_factory=dict)
    """A cap on the columns a collection keeps; the node's full schema is still reported."""
    record_failures: bool = False
    """Record a node's failure against the node and carry on, rather than raise."""
    queries: MeasurementQueries | None = None
    """A measuring walk's aggregates (``WalkPurpose.MEASURE`` only)."""

    def __post_init__(self) -> None:
        for limits in (self.row_limits_by_node, self.column_limits_by_node):
            for node_id, limit in limits.items():
                if not isinstance(node_id, str) or not node_id:
                    raise ValueError("collection limit keys must be node ids")
                if type(limit) is not int or limit < 1:
                    raise ValueError("collection limits must be positive integers")
        if (self.purpose is WalkPurpose.MEASURE) != (self.queries is not None):
            raise ValueError("a measuring walk, and only a measuring walk, carries queries")
        if self.purpose is WalkPurpose.MEASURE and (
            type(self.row_limit) is not int or self.row_limit < 1
        ):
            raise ValueError("a measuring walk needs a positive row bound")

    @classmethod
    def sink(cls) -> CollectPolicy:
        """Collect nothing for the caller, who sinks or collects the lazy frames itself."""
        return cls(purpose=WalkPurpose.SINK)

    @classmethod
    def display(
        cls,
        *,
        collect: Iterable[str] | None = None,
        row_limit: int | None = None,
        row_limits_by_node: Mapping[str, int] | None = None,
        column_limits_by_node: Mapping[str, int] | None = None,
        record_failures: bool = False,
    ) -> CollectPolicy:
        """Collect *collect* (every node the walk builds when ``None``) under these limits."""
        return cls(
            purpose=WalkPurpose.DISPLAY,
            collect=None if collect is None else frozenset(collect),
            row_limit=row_limit,
            row_limits_by_node=dict(row_limits_by_node or {}),
            column_limits_by_node=dict(column_limits_by_node or {}),
            record_failures=record_failures,
        )

    @classmethod
    def measuring(
        cls,
        *,
        checked: Iterable[str],
        row_bound: int,
        queries: MeasurementQueries,
    ) -> CollectPolicy:
        """Measure *checked* with *queries*, each measured frame cut to *row_bound* rows.

        The bound is also the builders' interactive signal, as a preview's row
        limit is, so a Model Score scores lazily rather than at build time.
        """
        return cls(
            purpose=WalkPurpose.MEASURE,
            collect=frozenset(checked),
            row_limit=row_bound,
            record_failures=True,
            queries=queries,
        )

    def collects(self, node_id: str) -> bool:
        return self.collect is None or node_id in self.collect

    def row_limit_for(self, node_id: str) -> int | None:
        return self.row_limits_by_node.get(node_id, self.row_limit or None)


@dataclass(frozen=True, slots=True)
class WalkRequest:
    """The graph and execution-independent inputs of one walk."""

    graph: PipelineGraph
    build_node_fn: Callable[..., Any]
    target_node_id: str | None = None
    preamble_ns: dict[str, Any] | None = None
    source: str = "live"
    enforce_contracts: bool = True
    required_columns_by_node: _RequiredColumns | None = None
    execution_context: ExecutionContext | None = None
    snapshot_plan: SeedPlan | None = None
    source_by_node: Mapping[str, str] = field(default_factory=dict)
    """Per-node builder source; graph pruning still uses ``source``."""
    preserve_node_ids: frozenset[str] = frozenset()
    """Non-source outputs kept after their last consumer ran."""
    schema_only: bool = False
    """The caller reads ``collect_schema()`` and never collects or sinks."""
    runtime_source_frames_by_node: RuntimeSourceFrames | None = None
    prepare_inputs: bool = True
    """A sink walk prepares snapshot-backed inputs; a display walk's caller does."""
    reuse_loaded_model_by_node: Mapping[str, bool] | None = None
    """Model Score nodes whose scorer keeps its loaded model across builds."""


@dataclass(frozen=True, slots=True)
class WalkResult:
    """Everything one walk produced."""

    frames: dict[str, _Frame]
    """Each built node's frame as its consumers read it (a frame bundle for a
    multi-frame source). A sink walk drops a frame once its consumers ran; a
    display walk keeps every node's uncapped plan."""
    order: list[str] = field(default_factory=list)
    """The prepared lineage order."""
    run_order: list[str] = field(default_factory=list)
    """What the walk visited: the order, restricted under a plan to its seeds and executed nodes."""
    parents_of: dict[str, list[str]] = field(default_factory=dict)
    node_map: dict[str, GraphNode] = field(default_factory=dict)
    id_to_name: dict[str, str] = field(default_factory=dict)
    collected: dict[str, _Collected] = field(default_factory=dict)
    """Each collected node's DataFrame (per-frame for a bundle); ``None`` for a failed node."""
    errors: dict[str, str] = field(default_factory=dict)
    error_lines: dict[str, int] = field(default_factory=dict)
    timings: dict[str, float] = field(default_factory=dict)
    memory_bytes: dict[str, int] = field(default_factory=dict)
    available_columns: dict[str, _SchemaItems] = field(default_factory=dict)
    """A display walk's node schemas before the node's own selection and renames."""
    output_columns: dict[str, _SchemaItems] = field(default_factory=dict)
    frame_columns: dict[tuple[str, str], _SchemaItems] = field(default_factory=dict)
    """Per-frame schemas of a multi-frame producer, collected or not."""
    join_recipes: dict[str, JoinRecipe] = field(default_factory=dict)
    write_recipes: dict[str, WriteRecipe] = field(default_factory=dict)
    unshaped_frames: dict[str, pl.LazyFrame] = field(default_factory=dict)
    measurements: dict[str, NodeMeasurement] = field(default_factory=dict)
    """A measuring walk's record of each checked node it visited."""
    attributed_failures: dict[str, AttributedFailure] = field(default_factory=dict)
    """A measuring walk's failures, once per node each is attributed to, in walk order."""


@dataclass(frozen=True, slots=True)
class _WalkProjection:
    """The column demand a walk plans before building anything."""

    needed_by_node: Mapping[str, frozenset[str] | None]
    edge_demands: Mapping[projection_planner.ProjectionEdgeKey, frozenset[str] | None]
    projects_edges: bool
    """A sink walk narrows every edge to its planned demand; a display walk
    narrows an edge only to a demand its runtime schema proves."""
    runtime_plan: projection_planner.ProjectionPlan | None
    """Demand of the run itself, narrower than the plan's when a seed plan
    negotiated a broader capture demand."""
    collect_needed: Mapping[str, frozenset[str] | None]
    """The caller's own demand, which a display walk collects."""
    builder_needed: Mapping[str, frozenset[str] | None]
    api_port_columns: Mapping[str, Mapping[str, frozenset[str] | None]]
    strategy_required: Mapping[str, set[str] | projection_planner.AllExceptColumns]
    boundary_operators: Mapping[str, str]
    optional_by_edge: Mapping[projection_planner.ProjectionEdgeKey, frozenset[str]] = field(
        default_factory=dict
    )
    """Per edge, demanded columns its parent may lack (``ProjectionPlan.optional_by_edge``)."""


@dataclass(slots=True)
class _NodeFrame:
    """A node's frame before any capture, with what the walk learnt building it."""

    frame: Any
    """A lazy frame, a display walk's collected DataFrame, or a multi-frame bundle."""
    boundary: NodeBoundary
    seeded: bool = False
    pass_through: bool = False
    output_names: list[str] | None = None
    """A display walk's output column names, after the node's own shaping."""
    scored: NodeSnapshotArtifact | None = None
    scored_write: tuple[bool, Mapping[str, str]] = (False, {})
    inputs: list[_Frame] | None = None
    """The frames a stepped transform was given, kept until it collects: a step Polars 2
    refuses only on rows fails there, and its locator replays their schemas."""


def _locates_steps(fn: Callable[..., Any]) -> bool:
    """Whether a node's function can name the step its failed run came from."""
    return getattr(fn, "failed_step", None) is not None


class _UpstreamFailedError(Exception):
    """A node's input failed, and the walk recorded that against the node."""


def walk_graph(
    graph: PipelineGraph,
    build_node_fn: Callable[..., Any],
    *,
    policy: CollectPolicy,
    target_node_id: str | None = None,
    preamble_ns: dict[str, Any] | None = None,
    source: str = "live",
    enforce_contracts: bool = True,
    required_columns_by_node: _RequiredColumns | None = None,
    execution_context: ExecutionContext | None = None,
    snapshot_plan: SeedPlan | None = None,
    source_by_node: Mapping[str, str] | None = None,
    preserve_node_ids: Iterable[str] = (),
    schema_only: bool = False,
    runtime_source_frames_by_node: RuntimeSourceFrames | None = None,
    prepare_inputs: bool = True,
) -> WalkResult:
    """Walk *graph* once under *policy* and return what it built.

    ``target_node_id`` restricts the walk to that node's lineage. Under a
    leased ``snapshot_plan`` the walk runs exactly that plan: seeds read their
    generations, nothing above a seed is built, a pass-through node is its
    selected input, and every capture point is written to the shared store
    before anything below it reads it.

    A walk given an ``execution_context`` reads for it, inside a stage or not:
    each input's snapshot lease is released with that execution.
    """
    request = WalkRequest(
        graph=graph,
        build_node_fn=build_node_fn,
        target_node_id=target_node_id,
        preamble_ns=preamble_ns,
        source=source,
        enforce_contracts=enforce_contracts,
        required_columns_by_node=required_columns_by_node,
        execution_context=execution_context,
        snapshot_plan=snapshot_plan,
        source_by_node=dict(source_by_node or {}),
        preserve_node_ids=frozenset(preserve_node_ids),
        schema_only=schema_only,
        runtime_source_frames_by_node=runtime_source_frames_by_node,
        prepare_inputs=prepare_inputs,
    )
    with (
        reading_for(execution_context)
        if execution_context is not None
        else contextlib.nullcontext()
    ):
        return _Walk(request, policy).run()


class _Walk:
    """One walk's state; each method is one step of the walk."""

    def __init__(self, request: WalkRequest, policy: CollectPolicy) -> None:
        self.request = request
        self.policy = policy
        self.display = policy.purpose is WalkPurpose.DISPLAY
        self.measuring = policy.purpose is WalkPurpose.MEASURE
        self.context = request.execution_context
        self.plan = request.snapshot_plan
        self.decision: SeedPlanDecision | None = (
            self.plan.decision if self.plan is not None else None
        )
        self.prepared: PreparedExecution = _prepare_execution(
            PreparedExecutionRequest(
                graph=request.graph,
                target_node_id=request.target_node_id,
                source=request.source,
                required_columns_by_node=request.required_columns_by_node,
                profile=self.context.profile if self.context is not None else None,
            )
        )
        self.graph = self.prepared.graph
        self.graph_plan = self.prepared.graph_plan
        self.node_map = self.graph_plan.node_map
        self.order = self.graph_plan.order
        self.parents_of = self.graph_plan.parents_of
        self.selector_aliases = preamble_selector_aliases(self.graph.preamble or "")
        self.original_node_map = dict(self.graph.node_map)
        self.all_edges_by_target = {
            target: list(edges)
            for target, edges in self.prepared.all_incoming_edges_by_target.items()
        }
        self.profile = self._default_profile()
        self.run_order = self._run_order()
        self.preserved = request.preserve_node_ids | frozenset(
            self.decision.consumed_node_ids if self.decision is not None else ()
        )
        self.strategy: projection_planner.ExecutionStrategyResult | None = None
        self.seed_frames: dict[str, _Frame] = {}

    def _default_profile(self) -> ExecutionProfile:
        if self.context is not None:
            return self.context.profile
        return ExecutionProfile.PREVIEW_EAGER if self.display else ExecutionProfile.LAZY_SINK

    def _init_walk_state(self) -> None:
        # Each node's frame as its consumers read it (lazy, collected, or a bundle).
        self.frames: dict[str, Any] = {}
        self.prebuilt: dict[str, _NodeFrame | Exception] = {}
        self.column_cache: dict[tuple[str, str | None], frozenset[str]] = {}
        self.file_backed: set[str] = set(self.seed_frames)
        self.remaining = dict(self.prepared.children_count)
        # One cache per shared frame, so every edge reading it reads the same plan node.
        self.shared_inputs: dict[tuple[str, str | None], pl.LazyFrame] = {}
        self.join_recipes: dict[str, JoinRecipe] = {}
        self.write_recipes: dict[str, WriteRecipe] = {}
        self.unshaped_frames: dict[str, pl.LazyFrame] = {}
        self.materialisations_since_gc = 0
        self.store_failures: list[BaseException] = []
        # What a display walk reports.
        self.failed: set[str] = set()
        self.collected: dict[str, _Collected] = {}
        self.errors: dict[str, str] = {}
        self.error_lines: dict[str, int] = {}
        # The input frames of a node that failed while built, kept until its
        # failure is recorded so a stepped transform can name its failing step.
        self.failed_inputs: dict[str, list[_Frame]] = {}
        self.timings: dict[str, float] = {}
        self.memory_bytes: dict[str, int] = {}
        self.available_columns: dict[str, _SchemaItems] = {}
        self.output_columns: dict[str, _SchemaItems] = {}
        self.frame_columns: dict[tuple[str, str], _SchemaItems] = {}
        self.runtime_demands: dict[projection_planner.ProjectionEdgeKey, frozenset[str]] = {}
        # What a measuring walk reports.
        self.measurements: dict[str, NodeMeasurement] = {}
        self.attributed: dict[str, AttributedFailure] = {}
        self.ancestors_of: dict[str, frozenset[str]] = {}

    # ------------------------------------------------------------------ run

    @model_resolution_scope()
    def run(self) -> WalkResult:
        # What the walk raises names its nodes from the graph it walks.
        with naming_nodes_from(self.request.graph):
            if self.measuring:
                from haute._mlflow_io import disk_cache_only_model_loads

                # A measuring walk loads a model only from the disk model cache:
                # a model it does not find there is the node's failure, never a
                # registry call or a download.
                with disk_cache_only_model_loads():
                    self.prepare()
                    return self.walk()
            self.prepare()
            return self.walk()

    def prepare(self) -> None:
        """Everything a walk does once: check, prepare, seed, plan, and build."""
        if self.context is not None:
            # The metrics address the nodes they name from the graph walked.
            self.context.provenance.record_node_addresses(self.request.graph)
        self._check_plan()
        if self.policy.purpose is WalkPurpose.SINK:
            if self.context is not None:
                self.context.checkpoint(label="lazy_start")
            self._prepare_inputs()
        self._read_seeds()
        self.projection = self._plan_projection()
        self.shared_frames = self._frames_to_share() if self.display else frozenset()
        self.held = self._nodes_to_hold()
        self.boundaries = self._build_boundaries()
        self.captures = _PlannedCaptures(
            self.plan,
            self.request.graph,
            execution_context=self.context,
            incoming_edges_by_target=self.prepared.incoming_edges_by_target,
        )

    def walk(self) -> WalkResult:
        """Visit the nodes once."""
        self._init_walk_state()
        self._bind_plan_sources()
        self._start_step_progress()
        try:
            with self.captures.budget_check():
                for node_id in self.run_order:
                    self._walk_node(node_id)
                    if node_id in self.held:
                        self._hold(node_id)
        finally:
            # A run that fails reports the demands it had proven by then.
            self._refine_strategy()
        if self.display:
            self._replan_target_preview()
        return self._result()

    # ------------------------------------------------------- step progress

    def _start_step_progress(self) -> None:
        """Count a display walk's heavy steps: its planned captures and its collections.

        Every other node only builds a lazy plan, so these steps are where the
        time goes; each counts once, with equal weight.
        """
        self.steps_done: set[tuple[str, str]] = set()
        self.step_reporter = (
            self.context.step_progress if self.display and self.context is not None else None
        )
        self.steps_total = 0
        if self.step_reporter is None:
            return
        captures = (
            set(self.decision.captures) - set(self.decision.seeds)
            if self.decision is not None
            else set()
        )
        self.steps_total = sum(1 for node_id in self.run_order if node_id in captures) + sum(
            1 for node_id in self.run_order if self.policy.collects(node_id)
        )
        if self.steps_total:
            self.step_reporter(StepProgress(done=0, total=self.steps_total, label=""))

    def _name(self, node_id: str) -> str:
        """How a message names *node_id*: its label, a submodel child's with its
        occurrence's (``haute._node_addresses.node_display_name``)."""
        return node_display_name(self.request.graph, node_id)

    def _step_label(self, kind: str, node_id: str) -> str:
        name = self._name(node_id) or node_id
        return f"{'Caching' if kind == 'capture' else 'Computing'} {name}"

    def _step_started(self, kind: str, node_id: str) -> None:
        if self.step_reporter is None:
            return
        self.step_reporter(
            StepProgress(
                done=len(self.steps_done),
                total=max(self.steps_total, len(self.steps_done) + 1),
                label=self._step_label(kind, node_id),
            )
        )

    def _step_finished(self, kind: str, node_id: str) -> None:
        if self.step_reporter is None:
            return
        self.steps_done.add((kind, node_id))
        done = len(self.steps_done)
        self.step_reporter(
            StepProgress(
                done=done,
                total=max(self.steps_total, done),
                label=self._step_label(kind, node_id),
            )
        )

    def _result(self) -> WalkResult:
        if self.measuring:
            # A measuring walk returns its records, never a frame.
            return WalkResult(
                frames={},
                order=self.order,
                run_order=self.run_order,
                parents_of=self.parents_of,
                node_map=self.node_map,
                id_to_name=self.graph_plan.id_to_name,
                measurements=self.measurements,
                attributed_failures=self.attributed,
            )
        frames = (
            {node_id: _plan_of(frame) for node_id, frame in self.frames.items()}
            if self.display
            else self.frames
        )
        return WalkResult(
            frames=frames,
            order=self.order,
            run_order=self.run_order,
            parents_of=self.parents_of,
            node_map=self.node_map,
            id_to_name=self.graph_plan.id_to_name,
            collected=self.collected,
            errors=self.errors,
            error_lines=self.error_lines,
            timings=self.timings,
            memory_bytes=self.memory_bytes,
            available_columns=self.available_columns,
            output_columns=self.output_columns,
            frame_columns=self.frame_columns,
            join_recipes=self.join_recipes,
            write_recipes=self.write_recipes,
            unshaped_frames=self.unshaped_frames,
        )

    def _run_order(self) -> list[str]:
        """The prepared order, restricted under a plan to its seeds and executed nodes."""
        if self.decision is None:
            return list(self.order)
        planned = set(self.decision.executed_node_ids) | set(self.decision.seeds)
        return [node_id for node_id in self.order if node_id in planned]

    def _check_plan(self) -> None:
        if self.decision is not None:
            _check_snapshot_plan(
                self.decision,
                self.request.graph,
                target_node_id=self.request.target_node_id,
                source=self.request.source,
                profile=self.profile,
            )

    def _prepare_inputs(self) -> None:
        """Build or refresh snapshot-backed inputs before strategy planning reads them.

        A schema-only walk reads no data, and a seed plan was opened after
        preparing exactly the inputs it reads.
        """
        request = self.request
        prepare_input_snapshots(
            self.order,
            self.node_map,
            profile=self.context.profile if self.context is not None else None,
            execution_context=self.context,
            base_dir=preparation_base_dir(self.graph),
            schema_only=(
                request.schema_only or not request.prepare_inputs or self.decision is not None
            ),
        )

    def _read_seeds(self) -> None:
        """Bind each seed's leased generation and record the plan's evidence."""
        decision = self.decision
        if decision is None or self.plan is None:
            return
        from haute._seed_plans import SharedSnapshotCaptureSkipRecord, SharedSnapshotSeedRecord

        for node_id, seed in decision.seeds.items():
            self.seed_frames[node_id] = self.plan.seed_frame(node_id)
            if self.context is not None:
                self.context.record_shared_snapshot_seed(
                    SharedSnapshotSeedRecord(
                        node_id=node_id,
                        identity_digest=seed.identity.digest,
                        generation_id=seed.generation_id,
                        columns=seed.demand,
                    )
                )
        if self.context is not None:
            for node_id, reason in sorted(decision.skipped_captures.items()):
                self.context.record_shared_snapshot_capture_skip(
                    SharedSnapshotCaptureSkipRecord(node_id=node_id, reason=reason)
                )

    # ------------------------------------------------------------ planning

    def _planning_required_columns(
        self,
    ) -> dict[str, set[str] | projection_planner.AllExceptColumns]:
        """The caller's demand, or under a plan the demand it negotiated for its captures."""
        if self.decision is None:
            return dict(self.prepared.normalised_required_columns)
        return {
            node_id: (
                demand if isinstance(demand, projection_planner.AllExceptColumns) else set(demand)
            )
            for node_id, demand in self.decision.planning_required_columns.items()
        }

    def _prepared_plan(
        self, required: Mapping[str, set[str] | projection_planner.AllExceptColumns]
    ) -> projection_planner.ProjectionPlan:
        return projection_planner.compute_prepared_plan(
            self.order,
            self.prepared.children_of,
            self.node_map,
            required,
            relevant_edges=self.graph_plan.relevant_edges,
            submodels=self.graph.submodels,
            selector_aliases=self.selector_aliases,
        )

    def _plan_projection(self) -> _WalkProjection:
        if self.display or self.measuring:
            return self._plan_display_projection()
        return self._plan_sink_projection()

    def _plan_sink_projection(self) -> _WalkProjection:
        """Plan the execution strategy and the column demand of every edge and builder."""
        planning_required = self._planning_required_columns()
        planned_ids = self.decision.executed_node_ids if self.decision is not None else None
        operators = {
            node_id: operator
            for node_id, operator in projection_planner.materialising_operators_by_node(
                self.order,
                self.node_map,
                relevant_edges=self.graph_plan.relevant_edges,
                submodels=self.graph.submodels,
            ).items()
            if planned_ids is None or node_id in planned_ids
        }
        self.strategy = self._plan_strategy(planning_required, planned_ids, operators)
        plan = self.strategy.projection_plan
        normalised = self.prepared.normalised_required_columns
        broadened = planning_required != normalised
        return _WalkProjection(
            needed_by_node=plan.needed_by_node,
            edge_demands=plan.edge_demands,
            projects_edges=True,
            runtime_plan=self._prepared_plan(normalised) if broadened else plan,
            collect_needed={},
            builder_needed=self._builder_demand(plan.needed_by_node, broadened=broadened),
            api_port_columns=projection_planner.api_input_port_columns_by_node(
                self.node_map, self.graph_plan.relevant_edges, plan
            ),
            strategy_required=planning_required,
            boundary_operators=operators,
            optional_by_edge=plan.optional_by_edge,
        )

    def _plan_display_projection(self) -> _WalkProjection:
        """Plan demand from the caller only; the caller already planned the strategy.

        Under a plan the negotiated demand is what the walk reads, builds and
        captures; what a collected node collects is still the caller's own.
        """
        planning_required = self._planning_required_columns()
        normalised = self.prepared.normalised_required_columns
        plan = self._prepared_plan(planning_required) if planning_required else None
        needed = plan.needed_by_node if plan is not None else {}
        collect_needed: Mapping[str, frozenset[str] | None] = needed
        if planning_required != normalised:
            collect_needed = self._prepared_plan(normalised).needed_by_node if normalised else {}
        strategy = self.context.projection_plan if self.context is not None else None
        if isinstance(strategy, projection_planner.ExecutionStrategyResult):
            self.strategy = strategy
        # The caller's strategy proves API-port demand only for the caller's
        # own request; under a plan the ports load the negotiated demand.
        port_plan = (
            self.strategy.projection_plan
            if self.decision is None and self.strategy is not None
            else plan
        )
        return _WalkProjection(
            needed_by_node=needed,
            edge_demands=plan.edge_demands if plan is not None else {},
            projects_edges=False,
            runtime_plan=None,
            collect_needed=collect_needed,
            builder_needed=projection_planner.builder_required_output_columns_by_node(
                self.node_map, needed, preserve_eager_model_score_inputs=True
            ),
            api_port_columns=(
                projection_planner.api_input_port_columns_by_node(
                    self.node_map, self.graph_plan.relevant_edges, port_plan
                )
                if port_plan is not None
                else {}
            ),
            strategy_required=normalised,
            boundary_operators=projection_planner.materialising_operators_by_node(
                self.order,
                self.node_map,
                relevant_edges=self.graph_plan.relevant_edges,
                submodels=self.graph.submodels,
            ),
            optional_by_edge=plan.optional_by_edge if plan is not None else {},
        )

    def _plan_strategy(
        self,
        planning_required: Mapping[str, set[str] | projection_planner.AllExceptColumns],
        planned_ids: Iterable[str] | None,
        operators: Mapping[str, str],
    ) -> projection_planner.ExecutionStrategyResult:
        """Plan and admit the strategy; a materialising group-by needs the RAM estimate."""
        request = self.request
        if operators and not request.schema_only:
            return execution_facade.plan_execution_strategy(
                execution_facade.ProjectionRequest(
                    graph=self.graph,
                    target_node_id=request.target_node_id,
                    profile=self.profile,
                    required_columns_by_node=planning_required,
                    source=request.source,
                ),
                execution_context=self.context,
                runtime_source_frames_by_node=request.runtime_source_frames_by_node,
                materialising_node_ids=planned_ids,
                estimation_graph=(
                    self.plan.estimation_graph(self.graph) if self.plan is not None else None
                ),
            )
        return execution_facade.plan_prepared_execution_strategy(
            self.order,
            {node_id: list(children) for node_id, children in self.prepared.children_of.items()},
            self.node_map,
            profile=self.profile,
            required_columns_by_node=planning_required,
            execution_context=self.context,
            schema_only=request.schema_only,
            relevant_edges=self.graph_plan.relevant_edges,
            submodels=self.graph.submodels,
            selector_aliases=self.selector_aliases,
            materialising_node_ids=planned_ids,
        )

    def _builder_demand(
        self,
        needed_by_node: Mapping[str, frozenset[str] | None],
        *,
        broadened: bool,
    ) -> dict[str, frozenset[str] | None]:
        """Each builder's output demand.

        A source builder cannot validate a best-effort capture-only demand
        before its lazy schema exists, so under a broadened demand it scans
        broadly and the first edge projection narrows it.
        """
        demand = projection_planner.builder_required_output_columns_by_node(
            self.node_map,
            needed_by_node,
            preserve_eager_model_score_inputs=False,
        )
        if broadened:
            for node_id in self.order:
                if not self.parents_of.get(node_id):
                    demand[node_id] = None
        return demand

    def _build_boundaries(self) -> NodeBoundaryRunner:
        """Build every node the walk invokes: not seeds, and not pass-through nodes."""
        pass_through = self.decision.pass_through_edges if self.decision is not None else {}
        build_order = [
            node_id
            for node_id in self.run_order
            if node_id not in self.seed_frames and node_id not in pass_through
        ]
        sink = self.policy.purpose is WalkPurpose.SINK
        with self._stage("lazy_build_functions" if sink else None):
            if self.measuring:
                funcs = self._build_funcs_parking_failures(build_order)
            else:
                funcs = self._build_funcs(build_order)
        self.funcs = funcs
        return NodeBoundaryRunner(
            prepared=self.prepared,
            funcs=funcs,
            enforce_contracts=self.request.enforce_contracts,
            execution_context=self.context,
            needed_columns=self.projection.needed_by_node,
            produced_columns=self.projection.builder_needed,
        )

    def _build_funcs(self, build_order: list[str]) -> dict[str, tuple[Callable[..., Any], bool]]:
        request = self.request
        return _build_funcs(
            build_order,
            self.node_map,
            self.graph_plan.id_to_name,
            self.prepared.all_parents,
            request.build_node_fn,
            incoming_edges_by_target=self.prepared.incoming_edges_by_target,
            all_incoming_edges_by_target=self.prepared.all_incoming_edges_by_target,
            all_node_map=self.graph.node_map,
            row_limit=self.policy.row_limit,
            # Constants resolve for the routing source, never a per-node builder override.
            preamble_ns=node_code_globals(request.preamble_ns, self.graph, request.source),
            source=request.source,
            source_by_node=request.source_by_node,
            required_output_columns_by_node=self.projection.builder_needed,
            required_output_columns_by_port_by_node=self.projection.api_port_columns,
            reuse_loaded_model_by_node=request.reuse_loaded_model_by_node,
            execution_profile=self.context.profile if self.context is not None else None,
            schema_only=request.schema_only,
            submodels=self.graph.submodels,
        )

    def _build_funcs_parking_failures(
        self, build_order: list[str]
    ) -> dict[str, tuple[Callable[..., Any], bool]]:
        """Build each node's function alone, parking a builder's failure until its visit.

        A failure raised while a node is built is that node's own, so it must
        surface when the walk reaches the node, not abort the walk here.
        """
        funcs: dict[str, tuple[Callable[..., Any], bool]] = {}
        for node_id in build_order:
            try:
                funcs.update(self._build_funcs([node_id]))
            except Exception as exc:
                if _is_execution_control(exc):
                    raise
                funcs[node_id] = (_raising(exc), not self.parents_of.get(node_id))
        return funcs

    # ------------------------------------------------------------- walking

    def _stage(
        self, name: str | None, node_id: str | None = None
    ) -> contextlib.AbstractContextManager[Any]:
        if self.context is None or name is None:
            return contextlib.nullcontext()
        return self.context.stage(name, node_id=node_id)

    def _bind_plan_sources(self) -> None:
        """Under a plan, build every source, then prove the inputs are the planned ones.

        Nothing is collected or captured before the runtime inputs are
        checked against the fingerprint the plan was resolved with. A display
        walk holds a source's failure until the walk reaches the node, where
        it is recorded like any other.
        """
        if self.decision is None:
            return
        pass_through = self.decision.pass_through_edges
        for node_id in self.run_order:
            if (
                node_id in self.seed_frames
                or node_id in pass_through
                or self.parents_of.get(node_id)
            ):
                continue
            try:
                self.prebuilt[node_id] = self._build_node(node_id, self.boundaries.open(node_id))
            except Exception as exc:
                if not self.display:
                    raise
                self.prebuilt[node_id] = exc
        self.captures.verify_inputs()

    def _walk_node(self, node_id: str) -> None:
        if self.measuring:
            self._measure_node(node_id)
            return
        started = time.perf_counter()
        if not self.policy.record_failures:
            try:
                self._visit(node_id)
            except Exception as exc:
                # A run that raises says which node it was building or running.
                mark_failing_node(exc, node_id)
                raise
        else:
            try:
                self._visit(node_id)
            except _UpstreamFailedError:
                return
            except Exception as exc:
                self._end_on_memory(exc)
                if not self._recordable(exc):
                    raise
                self._record_failure(node_id, exc)
        if self.display:
            self.timings[node_id] = round((time.perf_counter() - started) * 1000, 1)

    def _visit(self, node_id: str) -> None:
        built = self._node_frame(node_id)
        captured = False
        frame = built.frame
        if self.decision is not None and not built.seeded:
            frame, captured = self._capture(node_id, built)
        if isinstance(frame, dict):
            self._finish_bundle(node_id, built)
        elif self.display:
            try:
                self._collect(node_id, built, frame)
            except Exception:
                if built.inputs is not None:
                    self.failed_inputs[node_id] = built.inputs
                raise
        else:
            self.frames[node_id] = frame
            if captured or built.pass_through:
                self._release_consumed_parents(node_id)

    def _node_frame(self, node_id: str) -> _NodeFrame:
        """The node's frame before any capture: passed through, seeded, or built."""
        if self.decision is not None and node_id in self.decision.pass_through_edges:
            return self._pass_through(node_id, self.decision.pass_through_edges[node_id])
        seed = self.seed_frames.get(node_id)
        if seed is not None:
            return self._read_seed(node_id, seed)
        prebuilt = self.prebuilt.pop(node_id, None)
        if isinstance(prebuilt, Exception):
            raise prebuilt
        if prebuilt is not None:
            return prebuilt
        boundary = self.boundaries.open(node_id)
        return self._build_scored_node(node_id, boundary, self._stage_scored_capture(node_id))

    def _read_seed(self, node_id: str, seed: _Frame) -> _NodeFrame:
        """A seed's frame is its leased generation: nothing is built or checked for it."""
        self.column_cache[(node_id, None)] = _columns_of(seed)
        self._restore_full_term(node_id)
        if not self.display:
            logger.info("lazy_seed_hit", node_id=node_id)
            if self.context is not None:
                self.context.checkpoint(label="lazy_seed_hit", node_id=node_id)
        node = self.node_map[node_id]
        boundary = NodeBoundary(
            node_id=node_id,
            node=node,
            fn=_passthrough_fn,
            is_source=True,
            parent_ids=(),
            incoming_edges=(),
            contract=None,
            check_contract=False,
            is_passthrough_runtime=False,
        )
        names = self._describe(node_id, node, seed, seed, seeded=True) if self.display else None
        return _NodeFrame(frame=seed, boundary=boundary, seeded=True, output_names=names)

    def _restore_full_term(self, node_id: str) -> None:
        """A seeded Model Score says what its scoring filled, though nothing rescores it."""
        if self.plan is None or self.context is None:
            return
        facts = self.plan.seed_full_term(node_id)
        if facts is not None:
            column, rows, empty, missing = facts
            self.context.provenance.full_term_tally(node_id).record(
                column, rows=rows, empty=empty, missing=missing
            )

    def _stage_scored_capture(self, node_id: str) -> NodeSnapshotArtifact | None:
        """A batch Model Score whose output is its scored file writes it into its capture.

        A display walk captures a Model Score only when a capture below drains
        its whole output; otherwise it scores just the rows it collects.
        """
        if self.decision is None:
            return None
        scenario = self.request.source_by_node.get(node_id, self.request.source or "live")
        return self.captures.stage_scored_output(node_id, self.node_map[node_id], scenario=scenario)

    def _build_scored_node(
        self,
        node_id: str,
        boundary: NodeBoundary,
        scored: NodeSnapshotArtifact | None,
    ) -> _NodeFrame:
        from haute._model_scorer import model_score_output_destination, model_score_whole_output

        # A captured Model Score's whole output is written, so it scores every
        # row a batch at a time even under a preview's row limit.
        whole_output = (
            model_score_whole_output()
            if self.decision is not None
            and node_id in self.decision.captures
            and node_spec(self.node_map[node_id].data.nodeType).batch_scored
            else contextlib.nullcontext()
        )
        if scored is None:
            with whole_output:
                return self._build_node(node_id, boundary)
        try:
            with whole_output, model_score_output_destination(scored.directory) as destination:
                built = self._build_node(node_id, boundary)
        except BaseException:
            scored.close()
            raise
        built.scored = scored
        built.scored_write = (destination.used, destination.digests)
        return built

    def _build_node(self, node_id: str, boundary: NodeBoundary) -> _NodeFrame:
        """Invoke one node and shape and check its output, inside its build stage."""
        with self._stage(_NODE_STAGES.get(self.policy.purpose), node_id):
            inputs = [] if boundary.is_source else self._node_inputs(boundary)
            try:
                frame = self._invoke(boundary, inputs)
                if isinstance(frame, WorkbenchOutputTables):
                    # Answered under the quote its Workbench Input read, as a run's response.
                    frame = with_quote_identity(frame, self._workbench_quote(node_id))
                # A display walk resolves the node's schema here, so a lazy
                # plan's failure surfaces while the inputs are still in hand.
                built = self._shape_output(boundary, frame)
            except Exception:
                if inputs and self.policy.record_failures:
                    self.failed_inputs[node_id] = inputs
                raise
            if inputs and self.policy.record_failures and _locates_steps(self.funcs[node_id][0]):
                built.inputs = inputs
            return built

    def _workbench_quote(self, node_id: str) -> object:
        """The quote of the Workbench Input *node_id* reads from, its frames by port, every
        port: the request the walk was given for it, else the quote it reads from its config,
        as its builder reads it (its sample, under the stand-in identity). Not the frames the
        walk built, which hold only the ports its consumers read, and none above a seed. None
        when it reads from no Workbench Input."""
        source = next(
            (
                parent
                for parent in upstream_node_ids(node_id, self.prepared.all_parents)
                if node_spec(self.node_map[parent].data.nodeType).request_input
                and node_spec(self.node_map[parent].data.nodeType).workbench
            ),
            None,
        )
        if source is None:
            return None
        given = (self.request.runtime_source_frames_by_node or {}).get(source)
        if given is not None:
            return given
        return resolve_workbench_input_from_config(self.node_map[source].data.config)

    def _check_parents(self, boundary: NodeBoundary) -> None:
        failed = [parent for parent in boundary.parent_ids if parent in self.failed]
        if failed:
            self._record_upstream_failure(boundary.node_id, failed)
            raise _UpstreamFailedError(boundary.node_id)
        missing = [parent for parent in boundary.parent_ids if parent not in self.frames]
        if missing:
            raise ValueError(
                f"Node '{boundary.node_id}' is missing input(s) from: {missing}. "
                "Upstream node(s) may have failed or not been registered."
            )

    def _input_frame(self, edge: GraphEdge) -> _Frame:
        """The frame *edge* delivers: its source frame, picked by port.

        A display walk hands a frame it shares (``_frames_to_share``) to every edge
        through one ``cache()``, so the collected query computes it once.
        """
        picked = _pick_source_frame(self.frames[edge.source], edge)
        if not self.display:
            return picked
        key = (edge.source, edge.sourceHandle)
        if key not in self.shared_frames or not isinstance(picked, pl.LazyFrame):
            return _lazy(picked)
        shared = self.shared_inputs.get(key)
        if shared is None:
            shared = self.shared_inputs[key] = picked.cache()
        return shared

    def _frames_to_share(self) -> frozenset[tuple[str, str | None]]:
        """The frames a display walk computes once for consumers that meet below them.

        A cache in a collected query holds the whole frame and stops the row limit
        reaching what produced it; recomputing the frame once per path instead reads
        only the rows the limit lets through. So a frame several edges read is shared
        only when two of them reach one collected node (a limited collection feeds
        its consumers its plan, so a path runs on through it; one without a limit
        feeds them its DataFrame, so a path stops there), and that collection has no
        row limit or the frame's lineage holds an operation the limit cannot reach
        (``NodeRecomputeFacts.limit_blocker``: an aggregation, a window, ``unique``,
        opaque Python). A seeded node is read from its snapshot, so the lineage
        stops at it. A frame the analysis cannot classify is recomputed.
        """
        run = frozenset(self.run_order)
        readers: dict[tuple[str, str | None], list[str]] = {}
        for edge in self.graph_plan.relevant_edges:
            if edge.source in run and edge.target in run:
                readers.setdefault((edge.source, edge.sourceHandle), []).append(edge.target)
        fanned = {key: targets for key, targets in readers.items() if len(targets) > 1}
        if not fanned:
            return frozenset()
        facts = projection_planner.recompute_facts_by_node(
            self.run_order,
            self.node_map,
            relevant_edges=self.graph_plan.relevant_edges,
            submodels=self.graph.submodels,
            preamble=self.graph.preamble or "",
        )
        limit_inputs = self._inputs_the_limit_reaches(run, facts)
        blocks_the_limit: dict[str, bool] = {}
        for node_id in self.run_order:
            node_facts = facts.get(node_id)
            blocks_the_limit[node_id] = node_id not in self.seed_frames and (
                (node_facts is not None and node_facts.limit_blocker is not None)
                or any(blocks_the_limit.get(parent, False) for parent in limit_inputs[node_id])
            )
        collected_below: dict[str, frozenset[str]] = {}
        for node_id in reversed(self.run_order):
            if _READS_INPUT_IN_SEPARATE_QUERY[self.node_map[node_id].data.nodeType]:
                # Its builder reads its input in a query of its own (a Python scan), so
                # no path through it meets another in a collected query.
                collected_below[node_id] = frozenset()
                continue
            collects = self.policy.collects(node_id)
            below = {node_id} if collects else set()
            if not (collects and self.policy.row_limit_for(node_id) is None):
                for child in self.prepared.children_of.get(node_id, ()):
                    below |= collected_below.get(child, frozenset())
            collected_below[node_id] = frozenset(below)
        shared: set[tuple[str, str | None]] = set()
        for key, targets in fanned.items():
            paths = Counter(
                collected for target in targets for collected in collected_below[target]
            )
            meeting = [collected for collected, count in paths.items() if count > 1]
            if meeting and (
                blocks_the_limit[key[0]]
                or any(self.policy.row_limit_for(collected) is None for collected in meeting)
            ):
                shared.add(key)
        return frozenset(shared)

    def _inputs_the_limit_reaches(
        self,
        run: frozenset[str],
        facts: Mapping[str, projection_planner.NodeRecomputeFacts],
    ) -> dict[str, tuple[str, ...]]:
        """Each node's parents a row limit on its output reaches through it.

        A node with one input passes the limit to it, unless its code joins frames (it
        may join its input as the lookup side, read whole). An Edge Join passes it to
        its probe side, the one whose rows it keeps: its base input for a left, semi or
        anti join, its join input for a right join; the other side is read whole, and
        of an inner, full or cross join neither side is proven. Of a node with several
        inputs the analysis cannot tell which the limit reaches, so it names none: a
        blocker above it is then not a reason to share its frame.
        """
        inputs: dict[str, list[GraphEdge]] = {node_id: [] for node_id in self.run_order}
        for edge in self.graph_plan.relevant_edges:
            if edge.source in run and edge.target in run:
                inputs[edge.target].append(edge)
        reached: dict[str, tuple[str, ...]] = {}
        for node_id, edges in inputs.items():
            node = self.node_map[node_id]
            node_facts = facts.get(node_id)
            if node_spec(node.data.nodeType).input_roles:
                how = node.data.config.get("how") or EDGE_JOIN_DEFAULT_HOW
                probe = _EDGE_JOIN_PROBE_ROLE.get(how)
                reached[node_id] = tuple(e.source for e in edges if e.targetHandle == probe)
            elif len(edges) == 1 and not (node_facts is not None and node_facts.joins_frames):
                reached[node_id] = (edges[0].source,)
            else:
                reached[node_id] = ()
        return reached

    def _node_inputs(self, boundary: NodeBoundary) -> list[_Frame]:
        """Route, project and contract-check the frames a node receives."""
        node_id = boundary.node_id
        self._check_parents(boundary)
        inputs = [self._input_frame(edge) for edge in boundary.incoming_edges]
        if not inputs:
            raise ValueError(f"No input data available for node '{self._name(node_id)}'")
        runtime_demands = self._runtime_demands(boundary, inputs)
        projected: list[_Frame] = []
        known: list[frozenset[str] | None] = []
        for edge, frame in zip(boundary.incoming_edges, inputs, strict=True):
            demand = runtime_demands.get(projection_planner.ProjectionEdgeKey.from_edge(edge))
            projected_frame, columns = self._project_edge(edge, frame, runtime_demand=demand)
            projected.append(projected_frame)
            known.append(columns)
        if self.context is not None and all(columns is not None for columns in known):
            self.context.record_column_widths(
                node_id=node_id,
                input_width=sum(len(columns) for columns in known if columns is not None),
            )
        if boundary.check_contract and boundary.contract is not None:
            if boundary.contract.inputs is not None:
                self.boundaries.assert_inputs(
                    boundary, self._input_columns(boundary, projected, known)
                )
        self._record_recipes(boundary, projected)
        return projected

    def _input_columns(
        self,
        boundary: NodeBoundary,
        inputs: Sequence[_Frame],
        known: Sequence[frozenset[str] | None],
    ) -> frozenset[str]:
        """The union of a node's input columns, projected or read from each input's schema."""
        column_sets: list[frozenset[str]] = []
        for edge, frame, columns in zip(boundary.incoming_edges, inputs, known, strict=True):
            if columns is None:
                key = (edge.source, edge.sourceHandle)
                columns = self.column_cache.get(key)
                if columns is None:
                    columns = _columns_of(frame)
                    self.column_cache[key] = columns
            column_sets.append(columns)
        return frozenset().union(*column_sets)

    def _runtime_demands(
        self,
        boundary: NodeBoundary,
        inputs: Sequence[_Frame],
    ) -> dict[projection_planner.ProjectionEdgeKey, set[str]]:
        """Demands only the parents' built schemas prove."""
        demands = _runtime_lineage_demands(
            boundary.node,
            boundary.incoming_edges,
            inputs,
            self.projection.needed_by_node.get(boundary.node_id),
            self.projection.edge_demands,
            self.node_map,
            self.graph.submodels,
            self.selector_aliases,
        )
        self.runtime_demands.update((key, frozenset(columns)) for key, columns in demands.items())
        return demands

    def _refine_strategy(self) -> None:
        """Record the edge demands the walk proved on the execution's strategy diagnostic.

        Once, for all of them: an edge's demand is proven once, and nothing reads the
        diagnostic while the walk runs.
        """
        previous = self.strategy
        if not self.runtime_demands or self.context is None or previous is None:
            return
        refined_plan = projection_planner.with_runtime_inferred_streaming_edges(
            previous.projection_plan,
            demands_by_edge=self.runtime_demands,
            resolved_parent_ids=_runtime_projectable_source_ids(
                self.runtime_demands, self.node_map
            ),
            relevant_edges=self.graph_plan.relevant_edges,
        )
        diagnostic = previous.diagnostic
        self.strategy = projection_planner.build_execution_strategy_result(
            refined_plan,
            profile=self.context.profile,
            order=self.order,
            children_of=self.prepared.children_of,
            node_map=self.node_map,
            has_projection_seed=bool(self.projection.strategy_required),
            required_columns_by_node=self.projection.strategy_required,
            estimated_peak_bytes=diagnostic.estimated_peak_bytes,
            raw_estimated_peak_bytes=diagnostic.raw_estimated_peak_bytes,
            estimate_calibration_factor_basis_points=(
                diagnostic.estimate_calibration_factor_basis_points
            ),
            estimate_admission_basis=diagnostic.estimate_admission_basis,
            headroom_bytes=diagnostic.headroom_bytes,
            assumptions=diagnostic.assumptions,
            boundary_operators=self.projection.boundary_operators,
            node_name=self._name,
            **_conservative_strategy_passthrough(diagnostic),
        )
        self.context.projection_plan = self.strategy

    def _project_edge(
        self,
        edge: GraphEdge,
        frame: _Frame,
        *,
        runtime_demand: set[str] | None = None,
    ) -> tuple[_Frame, frozenset[str] | None]:
        """Narrow an input to its edge's demand; ``None`` columns when left whole."""
        demand: set[str] | frozenset[str] | None = runtime_demand
        if demand is None and self.projection.projects_edges:
            demand = self.projection.edge_demands.get(
                projection_planner.ProjectionEdgeKey.from_edge(edge)
            )
        if demand is None:
            return frame, None
        lazy_frame = frame if isinstance(frame, pl.LazyFrame) else frame.lazy()
        schema_columns = lazy_frame.collect_schema().names()
        missing = set(demand) - set(schema_columns)
        required = set(demand) if runtime_demand is not None else self._run_demand(edge)
        # A column only nodes that read it where it exists ask for through this edge is
        # dropped, not required.
        required -= self.projection.optional_by_edge.get(
            projection_planner.ProjectionEdgeKey.from_edge(edge), frozenset()
        )
        if missing & required:
            raise missing_input_columns(
                self.node_map[edge.target],
                sorted(missing & required),
                # What the parent put out, where it was held without what no reader wants.
                self.column_cache.get((edge.source, None), frozenset(schema_columns)),
                self._name(edge.target),
                parent_id=edge.source,
                required_columns=sorted(demand),
            )
        if missing:
            # A seed plan's negotiated demand may be broader than this run's
            # own. A capture-only column the schema lacks is dropped from the
            # capture and must not fail an otherwise valid execution.
            logger.warning(
                "planned_projection_column_missing",
                node_id=edge.target,
                parent_id=edge.source,
                missing=sorted(missing),
            )
            demand = set(demand) - missing
        ordered = projected_or_carrier_columns(schema_columns, demand)
        return lazy_frame.select(ordered), frozenset(ordered)

    def _run_demand(self, edge: GraphEdge) -> set[str]:
        """The columns the run itself reads over *edge*, as opposed to a capture's."""
        runtime_plan = self.projection.runtime_plan
        assert runtime_plan is not None
        return set(runtime_plan.demand_for_edge(edge) or ())

    def _invoke(self, boundary: NodeBoundary, inputs: Sequence[_Frame]) -> Any:
        """Invoke one node; a source with post-load code also records its write recipe.

        Such a source opens its scan once here, so the recipe slices exactly the
        scan its output was built from.
        """
        source = boundary.fn
        if not isinstance(source, SourceWithCode) or self.measuring or self.display:
            return self.boundaries.invoke(boundary, inputs)
        scan, frame = source.opened()
        write = _write_recipe(
            source.apply_code,
            boundary.node,
            (scan,),
            frame_names=["df"],
            selector_aliases=self.selector_aliases,
        )
        if write is not None:
            self.write_recipes[boundary.node_id] = write
        return frame

    def _record_recipes(self, boundary: NodeBoundary, inputs: Sequence[_Frame]) -> None:
        """The recipes a full write of this node can be chunked by."""
        node = boundary.node
        if self.measuring:
            return
        join = _edge_join_recipe(boundary.fn, node, inputs)
        if join is not None:
            self.join_recipes[boundary.node_id] = join
        if self.display:
            return
        write = _write_recipe(
            boundary.fn,
            node,
            inputs,
            frame_names=self._input_names(boundary),
            orig_frame_names=resolve_orig_source_names(
                node, self.original_node_map, self.all_edges_by_target
            ),
            selector_aliases=self.selector_aliases,
        )
        if write is not None:
            self.write_recipes[boundary.node_id] = write

    def _input_names(self, boundary: NodeBoundary) -> list[str]:
        names: list[str] = []
        for edge in boundary.incoming_edges:
            try:
                names.append(
                    edge_input_name(
                        edge, self.node_map[edge.source], submodels=self.graph.submodels
                    )
                )
            except ValueError:
                # A request input's edge naming no table: the node's own function
                # refuses it when invoked (_build_funcs raises first for every other).
                pass
        return names

    def _shape_output(
        self, boundary: NodeBoundary, result: Any, *, pass_through: bool = False
    ) -> _NodeFrame:
        """Check the node's output contract, then apply its own column selection and renames."""
        node_id = boundary.node_id
        frame = self._as_frame(node_id, result)
        if isinstance(frame, dict):
            # A multi-frame source's bundle: consumers pick a frame per edge,
            # so the per-frame shaping and checks apply to what they pick.
            if not self.display:
                for port, port_frame in frame.items():
                    self.column_cache[(node_id, port)] = _columns_of(port_frame)
            return _NodeFrame(frame=frame, boundary=boundary)
        shapes = _shapes_output(boundary.node) and not pass_through
        if shapes:
            # Its columns before its own selection and renames, which a
            # snapshot records so a seeded preview can still report them.
            self.unshaped_frames[node_id] = frame
        shaped = shape_node_output(frame, boundary.node.data.config, node_label=self._name(node_id))
        names = self._describe(node_id, boundary.node, frame, shaped) if self.display else None
        self._check_output(boundary, shaped, names, created=frame if shapes else None)
        return _NodeFrame(frame=shaped, boundary=boundary, output_names=names)

    def _as_frame(self, node_id: str, result: Any) -> Any:
        """A node's result as a lazy frame, or a multi-frame source's bundle as returned."""
        sink = self.policy.purpose is WalkPurpose.SINK
        if isinstance(result, pl.DataFrame):
            if self.context is not None and sink:
                self.context.record_column_widths(node_id=node_id, output_width=result.width)
            return result.lazy()
        if isinstance(result, pl.LazyFrame | dict) or sink:
            return result
        raise TypeError(
            f"'{self._name(node_id)}' returned {type(result).__name__}; expected a Polars frame."
        )

    def _check_output(
        self,
        boundary: NodeBoundary,
        shaped: pl.LazyFrame,
        names: list[str] | None,
        *,
        created: pl.LazyFrame | None,
    ) -> None:
        """Assert the output contract; record the shaped columns a sink walk resolved.

        The contract describes what the builder creates, so a node that
        shapes its output is checked against *created*, its frame before its
        own selection and renames: deselecting or renaming a column it
        creates is the author's choice, not a missing output.
        """
        contract = boundary.contract
        if (
            not boundary.check_contract
            or contract is None
            or contract.outputs is None
            or boundary.is_passthrough_runtime
        ):
            return
        if names is not None:
            columns = frozenset(names)
        else:
            columns = _columns_of(shaped)
            refuse_wide_integers(_lazy(shaped).collect_schema(), node=self._name(boundary.node_id))
            self.column_cache[(boundary.node_id, None)] = columns
            if self.context is not None:
                self.context.record_column_widths(
                    node_id=boundary.node_id, output_width=len(columns)
                )
        if created is not None:
            columns = _columns_of(created)
        self.boundaries.assert_outputs(boundary, columns)

    def _pass_through(self, node_id: str, edge: GraphEdge) -> _NodeFrame:
        """A pass-through node is its selected input: its builder is never called."""
        if self.context is not None:
            self.context.checkpoint(label="before_node", node_id=node_id)
        boundary = NodeBoundary(
            node_id=node_id,
            node=self.node_map[node_id],
            fn=_passthrough_fn,
            is_source=False,
            parent_ids=(edge.source,),
            incoming_edges=(edge,),
            contract=None,
            check_contract=False,
            is_passthrough_runtime=True,
        )
        self._check_parents(boundary)
        selected = self._input_frame(edge)
        if not self.display:
            self._pass_through_recipe(node_id, edge, selected)
        projected, _columns = self._project_edge(edge, selected)
        built = self._shape_output(boundary, projected, pass_through=True)
        built.pass_through = True
        return built

    def _pass_through_recipe(self, node_id: str, edge: GraphEdge, selected: _Frame) -> None:
        """Compose a pass-through's write recipe forward from its parent's."""
        parent_recipe = self.write_recipes.get(edge.source)
        if parent_recipe is None:
            return
        if parent_recipe.fn is None:
            self.write_recipes[node_id] = WriteRecipe(
                input=parent_recipe.input,
                fn=None,
                reason=parent_recipe.reason,
                blocking_operator=parent_recipe.blocking_operator,
            )
            return
        if not self._recipe_link_proved(edge, selected, parent_recipe):
            return
        config = self.node_map[node_id].data.config
        name = self._name(node_id)

        def project(lf: pl.LazyFrame) -> pl.LazyFrame:
            return _lazy(self._project_edge(edge, lf)[0])

        def column_step(lf: pl.LazyFrame) -> pl.LazyFrame:
            return shape_node_output(lf, config, node_label=name)

        self.write_recipes[node_id] = parent_recipe.then(project).then(column_step)

    def _recipe_link_proved(
        self, edge: GraphEdge, selected: _Frame, parent_recipe: WriteRecipe
    ) -> bool:
        """Whether the parent's recipe still describes the frame the pass-through selected.

        The identity test is the multi-frame guard: the source pick returns
        the parent's own object for a single-frame parent and a different one
        for a sub-frame the parent's recipe does not describe. The second is
        the replacement test: every site that replaces a parent's frame after
        a capture or a seed records it as file-backed.
        """
        if selected is self.frames[edge.source] and edge.source not in self.file_backed:
            return True
        try:
            check_recipe_equivalence(parent_recipe, _lazy(selected))
        except RecipeEquivalenceError:
            return False
        return True

    def _capture(self, node_id: str, built: _NodeFrame) -> tuple[_Frame, bool]:
        """Record the node's closure and, at a capture point, sink it and continue from it.

        A capture's storage failure is the store's, never the node's: it
        propagates even from a walk that records node failures.
        """
        assert self.decision is not None
        closure = self.captures.record_closure(node_id)
        if node_id not in self.decision.captures:
            return built.frame, False
        prewritten, digests = built.scored_write
        unshaped = self.unshaped_frames.get(node_id)
        self._step_started("capture", node_id)
        try:
            captured = self.captures.capture(
                node_id,
                built.frame,
                closure,
                artifact=built.scored,
                prewritten=prewritten,
                prewritten_digests=digests,
                join=self.join_recipes.get(node_id),
                recipe=self.write_recipes.get(node_id),
                unshaped_columns=_schema_pairs(unshaped) if unshaped is not None else None,
            )
        except (SourceCacheError, OSError) as exc:
            self.store_failures.append(exc)
            raise
        self._step_finished("capture", node_id)
        if not self.display:
            self._after_sink_capture(node_id, captured)
        return captured, True

    def _after_sink_capture(self, node_id: str, captured: pl.LazyFrame) -> None:
        """A captured frame is a scan of the published file; free memory every few captures."""
        self.file_backed.add(node_id)
        self.column_cache[(node_id, None)] = _columns_of(captured)
        self.materialisations_since_gc += 1
        if self.materialisations_since_gc >= _GC_BATCH_INTERVAL:
            gc.collect()
            _malloc_trim()
            self.materialisations_since_gc = 0

    def _nodes_to_hold(self) -> frozenset[str]:
        """The nodes a run that keeps its frames in memory works out once, as it reaches them.

        A lazy frame carries its whole plan into each node that reads it, so what several
        nodes read is worked out again on every path below it, and again for every table a
        Workbench Output answers, each a query of its own. A bounded run writes such a node
        into its snapshots (its seed plan's captures); a request of one quote
        (``ExecutionContext.in_memory``) has none and is small, so it holds the node's rows.

        Only a node below the request is held. What is worked out from reference tables alone
        is as large as they are, whatever is asked, and stays a plan that each reader's own
        filter and columns reach into. A walk that only resolves schemas reads no rows.
        """
        if (
            self.policy.purpose is not WalkPurpose.SINK
            or self.context is None
            or not self.context.in_memory
            or self.decision is not None
            or self.request.schema_only
        ):
            return frozenset()
        readers = Counter(edge.source for edge in self.graph_plan.relevant_edges)
        below_request: set[str] = set()
        held: set[str] = set()
        for node_id in self.run_order:
            if node_spec(self.node_map[node_id].data.nodeType).request_input:
                # Its tables are in memory already.
                below_request.add(node_id)
            elif below_request.intersection(self.parents_of.get(node_id, ())):
                below_request.add(node_id)
                if readers[node_id] > 1:
                    held.add(node_id)
        return frozenset(held)

    def _hold(self, node_id: str) -> None:
        """Work out the rows of a node several read, and hand them on in place of its plan.

        Holding decides no answer. Only the columns its readers ask for are worked out, as in
        their own queries, and a frame that cannot be worked out here stays a plan: the query
        that reads what failed refuses it, in the words it always has, and one that does not
        read it still answers. One longer than a quote's stays a plan too, read no further than
        it takes to tell: a join that matches a quote to a whole reference table is as large as
        that is, and each reader's own filter reaches into it.
        """
        try:
            frame = self.frames[node_id]
            names = frame.collect_schema().names()
            # Whole, so a reader that wants a column the node never had is told what it does have.
            self.column_cache[(node_id, None)] = frozenset(names)
            needed = self.projection.needed_by_node.get(node_id)
            if needed is not None:
                read = needed.intersection(names)
                frame = frame.select(projected_or_carrier_columns(names, read))
            rows = self._run_collect(node_id, frame.head(_HELD_ROWS + 1))
        except Exception as exc:
            self._end_on_memory(exc)
            if _is_execution_control(exc):
                raise
            logger.info("frame_not_held", node_id=node_id, error_type=type(exc).__name__)
            return
        if rows.height > _HELD_ROWS:
            logger.info("frame_not_held", node_id=node_id, more_rows_than=_HELD_ROWS)
            return
        self.frames[node_id] = rows.lazy()

    def _release_consumed_parents(self, node_id: str) -> None:
        """Drop parent frames no consumer still needs, so Polars can free their buffers.

        Sources (cheap scans callers may still read), preserved outputs and
        file-backed frames (scans a downstream plan composes from) are kept.
        """
        for parent_id in self.parents_of.get(node_id, []):
            self.remaining[parent_id] -= 1
            _fn, parent_is_source = self.funcs.get(parent_id, (None, False))
            if (
                self.remaining[parent_id] <= 0
                and parent_id in self.frames
                and not parent_is_source
                and parent_id not in self.preserved
                and parent_id not in self.file_backed
            ):
                del self.frames[parent_id]

    # -------------------------------------------------------- display walk

    def _describe(
        self,
        node_id: str,
        node: GraphNode,
        unshaped: pl.LazyFrame,
        shaped: pl.LazyFrame,
        *,
        seeded: bool = False,
    ) -> list[str]:
        """Report a node's schema before and after its own shaping; return its output names.

        A seed is its shaped output, so its columns before shaping come from
        what its generation recorded.
        """
        available = _schema_items(unshaped)
        if seeded and self.plan is not None:
            recorded = self.plan.seed_unshaped_columns(node_id)
            if recorded is not None:
                available = list(recorded)
        output = self._full_model_score_schema(node_id, node, _schema_items(shaped))
        # The schema is resolved: a 128-bit integer is refused at the node that makes it.
        refuse_wide_integers(shaped.collect_schema(), node=self._name(node_id))
        if _is_plain_model_score(node):
            available = output
        self.available_columns[node_id] = available
        self.output_columns[node_id] = output
        if self.context is not None:
            self.context.record_column_widths(node_id=node_id, output_width=len(output))
        return [name for name, _dtype in output]

    def _full_model_score_schema(
        self, node_id: str, node: GraphNode, actual: _SchemaItems
    ) -> _SchemaItems:
        """A plain Model Score reports its parent's columns plus what it generates.

        Its collection may carry only the columns the preview asked for, but
        its schema is the whole scored frame.
        """
        parent_ids = self.parents_of.get(node_id, [])
        parent_columns = self.output_columns.get(parent_ids[0]) if parent_ids else None
        if not _is_plain_model_score(node) or parent_columns is None:
            return actual
        actual_by_name = dict(actual)
        generated = [str(node.data.config.get("output_column") or "prediction")]
        if f"{generated[0]}_proba" in actual_by_name:
            generated.append(f"{generated[0]}_proba")
        full = [(name, actual_by_name.get(name, dtype)) for name, dtype in parent_columns]
        seen = {name for name, _dtype in full}
        full.extend(
            (name, actual_by_name[name])
            for name in generated
            if name not in seen and name in actual_by_name
        )
        return full

    def _collect(self, node_id: str, built: _NodeFrame, frame: pl.LazyFrame) -> None:
        """Collect a node the policy names, under its limits; keep its plan either way.

        Consumers read the collection only when it holds every row and every
        column they need; a limited or narrowed collection never feeds them.
        """
        names = built.output_names or []
        projected = self._collect_projection(node_id, built.boundary.node, names)
        self.column_cache[(node_id, None)] = frozenset(names)
        if not self.policy.collects(node_id):
            self.frames[node_id] = frame
            return
        collect_frame = self._collect_frame(node_id, frame, names, projected)
        row_limit = self.policy.row_limit_for(node_id)
        if row_limit:
            collect_frame = collect_frame.head(row_limit)
        df = self._run_collect(node_id, collect_frame)
        self.collected[node_id] = df
        consumer_columns = self.projection.needed_by_node.get(node_id)
        covers = (
            consumer_columns <= set(df.columns)
            if consumer_columns is not None
            else df.width == len(names)
        )
        self.frames[node_id] = df if not row_limit and covers else frame
        self.memory_bytes[node_id] = frame_bytes(df)

    def _collect_projection(
        self, node_id: str, node: GraphNode, names: list[str]
    ) -> list[str] | None:
        """The columns a collection keeps when the caller named fewer than the node has."""
        projection = self.projection.collect_needed.get(node_id)
        if projection is None:
            return None
        missing = projection - set(names)
        if missing and node_id not in self.prepared.normalised_required_columns:
            raise ContractMismatchError(
                "Eager projection references columns missing from the node output schema.",
                node_id=node_id,
                node_type=node.data.nodeType.value,
                missing=sorted(missing),
                required_columns=sorted(projection),
                output_columns=sorted(names),
            )
        kept = [name for name in names if name in projection]
        return kept if len(kept) < len(names) else None

    def _collect_frame(
        self,
        node_id: str,
        frame: pl.LazyFrame,
        names: list[str],
        projected: list[str] | None,
    ) -> pl.LazyFrame:
        collect_frame = frame
        if projected is not None:
            logger.info(
                "eager_projection",
                node_id=node_id,
                total_cols=len(names),
                projected_cols=len(projected),
            )
            collect_frame = frame.select(projected)
        column_limit = self.policy.column_limits_by_node.get(node_id)
        if (
            column_limit is not None
            and self.projection.collect_needed.get(node_id) is None
            and len(names) > column_limit
        ):
            collect_frame = frame.select(names[:column_limit])
        return collect_frame

    def _run_collect(self, node_id: str, frame: pl.LazyFrame) -> pl.DataFrame:
        optimizations = _DISPLAY_COLLECT_OPTIMIZATIONS if self.display else None
        if self.context is None:
            return streaming_collect(frame, optimizations=optimizations)
        self.context.checkpoint(label="before_collect", node_id=node_id)
        self._step_started("collect", node_id)
        with self.context.stage("eager_collect", node_id=node_id):
            df = streaming_collect(
                frame, execution_context=self.context, optimizations=optimizations
            )
        self._step_finished("collect", node_id)
        self.context.checkpoint(label="after_collect", node_id=node_id)
        return df

    def _finish_bundle(self, node_id: str, built: _NodeFrame) -> None:
        """A multi-frame source's bundle: stored as returned, or reported frame by frame."""
        bundle = built.frame
        assert isinstance(bundle, dict)
        if not self.display:
            self.frames[node_id] = bundle
            return
        node = built.boundary.node
        declared = _declared_api_input_frame_schema_items(node)
        multi = len(declared) > 1 if declared else len(bundle) > 1
        if multi and declared:
            # Loading is demand-scoped, but a port's schema is a config
            # contract: every declared port is reported without opening it.
            for label, items in declared.items():
                self.frame_columns[(node_id, label)] = items
        plans = _bundle_plans(self._name(node_id), bundle)
        if self.policy.collects(node_id):
            self._collect_bundle(node_id, bundle, plans, multi=multi, declared=declared)
        else:
            self._describe_bundle(node_id, plans, multi=multi, declared=declared)
        self.available_columns.setdefault(node_id, [])
        self.output_columns.setdefault(node_id, [])
        if self.context is not None:
            self.context.checkpoint(label="after_node", node_id=node_id)

    def _collect_bundle(
        self,
        node_id: str,
        bundle: Mapping[str, pl.LazyFrame | pl.DataFrame],
        plans: dict[str, pl.LazyFrame],
        *,
        multi: bool,
        declared: Mapping[str, _SchemaItems],
    ) -> None:
        """Collect each frame of a bundle to the node's limit; consumers read the plans."""
        limit = self.policy.row_limit_for(node_id)
        collected: dict[str, pl.DataFrame] = {}
        self._step_started("collect", node_id)
        for label, port_frame in bundle.items():
            capped = port_frame.head(limit) if limit else port_frame
            collected[label] = (
                streaming_collect(
                    capped,
                    execution_context=self.context,
                    optimizations=_DISPLAY_COLLECT_OPTIMIZATIONS,
                )
                if isinstance(capped, pl.LazyFrame)
                else capped
            )
        self._step_finished("collect", node_id)
        self.frames[node_id] = plans if limit else collected
        for label, df in collected.items():
            self.column_cache[(node_id, label)] = frozenset(df.columns)
            if multi and not declared:
                self.frame_columns[(node_id, label)] = _schema_items(df.lazy())
        if self.context is not None:
            self.context.record_column_widths(
                node_id=node_id, output_width=sum(df.width for df in collected.values())
            )
        self.collected[node_id] = collected
        if not multi and len(collected) == 1:
            port, df = next(iter(collected.items()))
            self._report_single_port(node_id, declared.get(port) or _schema_items(df.lazy()))

    def _describe_bundle(
        self,
        node_id: str,
        plans: dict[str, pl.LazyFrame],
        *,
        multi: bool,
        declared: Mapping[str, _SchemaItems],
    ) -> None:
        """An uncollected bundle keeps its per-frame plans; schemas come without collecting."""
        for label, plan in plans.items():
            self.column_cache[(node_id, label)] = frozenset(plan.collect_schema().names())
            if multi and not declared:
                self.frame_columns[(node_id, label)] = _schema_items(plan)
        self.frames[node_id] = plans
        if not multi and len(plans) == 1:
            port, plan = next(iter(plans.items()))
            self._report_single_port(node_id, declared.get(port) or _schema_items(plan))

    def _report_single_port(self, node_id: str, schema: _SchemaItems) -> None:
        """A one-frame bundle's schema is the node's ordinary schema."""
        self.available_columns[node_id] = schema
        self.output_columns[node_id] = schema

    def _recordable(self, exc: Exception) -> bool:
        """Whether a failure is the node's own, recorded rather than raised.

        Contract and schema mismatches, public contract errors, execution
        control signals and a capture's storage failure are run-level and
        always propagate.
        """
        if isinstance(
            exc,
            (
                ContractMismatchError,
                SchemaMismatchError,
                ExecutionCancelledError,
                ExecutionMemoryLimitExceededError,
            ),
        ):
            return False
        if is_public_contract_error(exc):
            return False
        return not any(exc is failure for failure in self.store_failures)

    def _end_on_memory(self, exc: Exception) -> None:
        """End the run where memory refused it is behind *exc*, however many translations wrap it.

        Native code fails a request the process's memory cap refuses with a
        ``MemoryError`` (CatBoost's ``bad allocation``, or a kind of its own, as NumPy's
        and Arrow's are) or another error that carries the refusal (``memory_error_in``).
        That is the run exceeding its budget, not a fault of the node that happened to
        allocate, so it ends the run with the budget named, as a sampled overrun does.
        """
        refused = _memory_refused(exc)
        if refused is None:
            return
        budgeted = isinstance(refused, ExecutionMemoryLimitExceededError)
        named = refused if budgeted else self._budget_error(refused)
        if named is refused:
            raise refused
        raise named from exc

    def _budget_error(self, exc: MemoryError) -> MemoryError:
        """A native allocation failure as the run's memory-budget error; itself in a run that
        has no budget."""
        context = self.context
        limit = context.memory_limit_bytes if context is not None else None
        rss = context.memory_sampler() if context is not None else None
        if context is None or limit is None or rss is None:
            return exc
        return ExecutionMemoryLimitExceededError(
            context.operation,
            job_id=context.job_id,
            rss_bytes=rss,
            limit_bytes=limit,
            baseline_rss_bytes=context.budget.memory_baseline_bytes,
            rss_limit_bytes=context.rss_limit_bytes,
        )

    def _record_failure(self, node_id: str, exc: Exception) -> None:
        logger.error("node_failed", node_id=node_id, error=str(exc))
        self.failed.add(node_id)
        self.frames.pop(node_id, None)
        self.collected[node_id] = None
        message = node_failure_message(exc)
        self.errors[node_id] = message
        error_line = _extract_error_line(exc)
        inputs = self.failed_inputs.pop(node_id, None)
        if error_line is None and inputs is not None:
            # A lazy plan fails after its code ran, so no line came with it.
            located = _located_step(self.funcs[node_id][0], inputs, exc)
            if located is not None:
                error_line = located.line
                if located.remedy is not None:
                    # What to change comes first: the card's badge shows the first line.
                    self.errors[node_id] = f"{located.remedy}\n{message}"
        if error_line is not None:
            self.error_lines[node_id] = error_line

    def _record_upstream_failure(self, node_id: str, failed: Sequence[str]) -> None:
        self.failed.add(node_id)
        self.collected[node_id] = None
        # The failed nodes by their labels, a submodel child's with its occurrence's.
        named = {parent: node_display_name(self.request.graph, parent) for parent in failed}
        self.errors[node_id] = "Upstream node(s) failed: " + "; ".join(
            f"{named[parent]}: {self.errors[parent]}"
            if parent in self.errors
            else f"{named[parent]}: failed"
            for parent in failed
        )
        for parent in failed:
            if parent in self.error_lines:
                self.error_lines[node_id] = self.error_lines[parent]
                break

    # ------------------------------------------------------- measuring walk

    def _measure_node(self, node_id: str) -> None:
        """Build a lineage node, or measure a checked one, recording what fails where."""
        inherited = self._failed_ancestor(node_id)
        if inherited is not None:
            self._record_inherited(node_id, inherited)
            return
        progress = _MeasureProgress()
        try:
            if self.policy.collects(node_id):
                self._measure_checked(node_id, progress)
            else:
                self._keep(node_id, self._build_node(node_id, self.boundaries.open(node_id)))
        except _AttributedError as attributed:
            self._record_attributed(node_id, attributed.failure, progress)
        except Exception as exc:
            self._end_on_memory(exc)
            if _is_execution_control(exc):
                raise
            mark_failing_node(exc, node_id)
            owner = failing_node(exc) or node_id
            self._record_attributed(
                node_id, AttributedFailure(owner, exc, at_or_upstream=False), progress
            )

    def _failed_ancestor(self, node_id: str) -> AttributedFailure | None:
        """The earliest recorded failure in *node_id*'s lineage, in walk order."""
        if not self.attributed:
            return None
        ancestors = self._ancestors(node_id)
        for failed_id, failure in self.attributed.items():
            if failed_id in ancestors:
                return failure
        return None

    def _ancestors(self, node_id: str) -> frozenset[str]:
        known = self.ancestors_of.get(node_id)
        if known is None:
            parents = self.parents_of.get(node_id, [])
            known = frozenset(parents).union(*(self._ancestors(parent) for parent in parents))
            self.ancestors_of[node_id] = known
        return known

    def _measure_checked(self, node_id: str, progress: _MeasureProgress) -> None:
        """Measure the node's inputs, then build it and measure its output ports."""
        boundary = self.boundaries.open(node_id)
        inputs = [] if boundary.is_source else self._node_inputs(boundary)
        measured = self._measured_inputs(boundary, inputs)
        node = boundary.node
        queries = self._queries()
        for item in measured:
            input_query = _resolved(queries.input_query(node, item))
            row = _by_producer(item, partial(self._collect_row, node_id, input_query))
            progress.inputs.append((item.name, row))
        joint = queries.joint_query(node, measured)
        if joint is not None:
            progress.joint = self._collect_row(node_id, _resolved(joint))
        built = self._shape_output(boundary, self.boundaries.invoke(boundary, inputs))
        for port, frame in _output_ports(self._name(node_id), built.frame):
            output_query = queries.output_query(node, port, frame.head(self._row_bound()), measured)
            if output_query is not None:
                progress.outputs.append((port, self._collect_row(node_id, _resolved(output_query))))
        self._keep(node_id, built)
        self.measurements[node_id] = NodeMeasurement(
            node_id=node_id,
            status="measured",
            inputs=tuple(progress.inputs),
            joint=progress.joint,
            outputs=tuple(progress.outputs),
        )

    def _measured_inputs(
        self, boundary: NodeBoundary, inputs: Sequence[_Frame]
    ) -> list[MeasuredInput]:
        """Each input cut to the row bound, its schema resolved as its producer's work."""
        measured: list[MeasuredInput] = []
        for position, (edge, frame) in enumerate(zip(boundary.incoming_edges, inputs, strict=True)):
            item = MeasuredInput(
                position=position,
                name=self._edge_input_name(edge),
                producer=edge.source,
                port=edge.sourceHandle,
                role=edge.targetHandle,
                frame=_lazy(frame).head(self._row_bound()),
            )
            _by_producer(item, item.frame.collect_schema)
            measured.append(item)
        return measured

    def _edge_input_name(self, edge: GraphEdge) -> str:
        try:
            return edge_input_name(edge, self.node_map[edge.source], submodels=self.graph.submodels)
        except ValueError:
            # An API Input edge without a port; the node's own build reports it.
            return edge.source

    def _collect_row(self, node_id: str, query: pl.LazyFrame) -> Mapping[str, object]:
        """Collect one measurement aggregate: exactly one row, kept as plain values."""
        collected = self._run_collect(node_id, query)
        if collected.height != 1:
            raise RuntimeError(
                f"A measurement of node {node_id!r} returned {collected.height} rows, not one."
            )
        return collected.row(0, named=True)

    def _keep(self, node_id: str, built: _NodeFrame) -> None:
        """Keep the node's uncut plan for the nodes that read it."""
        frame = built.frame
        self.frames[node_id] = (
            _bundle_plans(self._name(node_id), frame) if isinstance(frame, dict) else frame
        )

    def _queries(self) -> MeasurementQueries:
        queries = self.policy.queries
        assert queries is not None  # CollectPolicy guarantees it for MEASURE
        return queries

    def _row_bound(self) -> int:
        bound = self.policy.row_limit
        assert bound is not None  # CollectPolicy guarantees it for MEASURE
        return bound

    def _record_inherited(self, node_id: str, failure: AttributedFailure) -> None:
        self.failed.add(node_id)
        if self.policy.collects(node_id):
            self.measurements[node_id] = NodeMeasurement(
                node_id=node_id, status="upstream_failed", failure=failure
            )

    def _record_attributed(
        self, node_id: str, failure: AttributedFailure, progress: _MeasureProgress
    ) -> None:
        """Record *failure* once against its node; the visited node fails or inherits it."""
        logger.info(
            "measured_node_failed",
            node_id=node_id,
            attributed_to=failure.node_id,
            at_or_upstream=failure.at_or_upstream,
            error_type=type(failure.error).__name__,
        )
        self.attributed.setdefault(failure.node_id, failure)
        self.failed.add(failure.node_id)
        self.frames.pop(failure.node_id, None)
        if failure.node_id != node_id:
            self._record_inherited(node_id, failure)
        elif self.policy.collects(node_id):
            self.measurements[node_id] = NodeMeasurement(
                node_id=node_id,
                status="failed",
                inputs=tuple(progress.inputs),
                joint=progress.joint,
                failure=failure,
            )

    def _replan_target_preview(self) -> None:
        """Re-plan a target-only preview's diagnostic from the frames it built.

        Before execution an edge join cannot route demand to a parent whose
        schema is known only once built, so the executed strategy is planned
        again from the built schemas and the runtime-proven demands.
        """
        context = self.context
        target = self.request.target_node_id
        if (
            context is None
            or context.profile is not ExecutionProfile.PREVIEW_EAGER
            or target is None
            or self.policy.collect != frozenset({target})
            or not isinstance(context.projection_plan, projection_planner.ExecutionStrategyResult)
        ):
            return
        required = dict(self.prepared.normalised_required_columns)
        target_output = self.collected.get(target)
        if target not in required and isinstance(target_output, pl.DataFrame):
            # A preview that named no columns demands exactly what it collected.
            required[target] = set(target_output.columns)
        context.projection_plan = _replanned_target_preview_strategy(
            context.projection_plan,
            order=self.run_order,
            node_map=self.node_map,
            required_columns_by_node=required,
            relevant_edges=self.graph_plan.relevant_edges,
            graph=self.graph,
            known_output_columns={
                key: columns
                for key, columns in self.column_cache.items()
                if key[0] not in self.errors
            },
            runtime_edge_demands=self.runtime_demands,
            runtime_resolved_parent_ids=_runtime_projectable_source_ids(
                self.runtime_demands, self.node_map
            ),
            profile=context.profile,
            seeded_node_ids=frozenset(self.seed_frames),
        )


_NODE_STAGES = {WalkPurpose.SINK: "lazy_build"}

# A display walk decides which frames its collects share (_frames_to_share), so Polars
# does not share a subplan of its own: its common-subplan elimination caches a simple
# diamond's producer, which stops a preview's row limit reaching the source.
_DISPLAY_COLLECT_OPTIMIZATIONS = pl.QueryOptFlags(comm_subplan_elim=False)
#: The most rows of a frame one quote holds in memory: more than a quote's own tables come to.
_HELD_ROWS = 100_000

# The Edge Join input a row limit on its output reaches: the side whose rows it keeps.
_EDGE_JOIN_PROBE_ROLE = {"left": "base", "semi": "base", "anti": "base", "right": "join"}

# Whether a node type's builder reads its input through a Python scan (eager scoring, online
# optimiser apply and its ratebook's miss guard, scenario expansion, OUTPUT assembly, the
# Workbench Output's tables), which collects it in a query of its own. A Rating Step reports
# no miss, so its lookup is a plain left join in the query that reads it.
_READS_INPUT_IN_SEPARATE_QUERY: Mapping[NodeType, bool] = node_type_table(
    "reads its input in a separate query",
    {
        NodeType.API_INPUT: False,
        NodeType.WORKBENCH_INPUT: False,
        NodeType.WORKBENCH_OUTPUT: True,
        NodeType.DATA_INPUT: False,
        NodeType.DATA_OUTPUT: False,
        NodeType.POLARS: False,
        NodeType.EDGE_JOIN: False,
        NodeType.MODEL_SCORE: True,
        NodeType.BANDING: False,
        NodeType.RATING_STEP: False,
        NodeType.OUTPUT: True,
        NodeType.EXPLORE: False,
        NodeType.EXTERNAL_FILE: False,
        NodeType.LIVE_SWITCH: False,
        NodeType.MODELLING: False,
        NodeType.OPTIMISER: False,
        NodeType.SCENARIO_EXPANDER: True,
        NodeType.OPTIMISER_APPLY: True,
        NodeType.CONSTANT: False,
        NodeType.SUBMODEL: False,
        NodeType.SUBMODEL_PORT: False,
    },
)


@dataclass(slots=True)
class _MeasureProgress:
    """A checked node's measurements so far, kept when its own output fails."""

    inputs: list[tuple[str, Mapping[str, object]]] = field(default_factory=list)
    joint: Mapping[str, object] | None = None
    outputs: list[tuple[str | None, Mapping[str, object]]] = field(default_factory=list)


class _AttributedError(Exception):
    """Carries a failure a measuring walk attributes to a node other than the visited one."""

    def __init__(self, failure: AttributedFailure) -> None:
        super().__init__(failure.node_id)
        self.failure = failure


def _is_execution_control(exc: BaseException) -> bool:
    """A cancellation or the run's memory budget: it ends the walk, never a node."""
    return isinstance(exc, (ExecutionCancelledError, ExecutionMemoryLimitExceededError))


def _memory_refused(exc: BaseException) -> MemoryError | None:
    """The memory refused to the run behind *exc*, by the machine or by the run's own budget;
    None for any other failure, another run turned away for want of room among them."""
    refused = memory_error_in(exc)
    return None if isinstance(refused, ExecutionAdmissionError) else refused


def _raising(exc: Exception) -> Callable[..., Any]:
    """A node function that raises its builder's parked failure when invoked."""

    def fail(*_frames: Any, **_named: Any) -> Any:
        raise exc

    return fail


def _resolved(query: pl.LazyFrame) -> pl.LazyFrame:
    """Resolve a measurement's schema as the node's own work, before anything is read."""
    query.collect_schema()
    return query


def _by_producer(item: MeasuredInput, action: Callable[[], Any]) -> Any:
    """Run *action*, which reads *item*'s frame; a failure is its producer's, at or upstream."""
    try:
        return action()
    except Exception as exc:
        if _memory_refused(exc) is not None or _is_execution_control(exc):
            raise
        raise _AttributedError(AttributedFailure(item.producer, exc, at_or_upstream=True)) from exc


def _output_ports(name: str, frame: Any) -> list[tuple[str | None, pl.LazyFrame]]:
    """A node's output ports: a bundle's frames by label, or its one frame as ``None``.
    *name* names the node in a refusal."""
    if isinstance(frame, dict):
        return list(_bundle_plans(name, frame).items())
    return [(None, _lazy(frame))]


def _lazy(frame: pl.LazyFrame | pl.DataFrame) -> pl.LazyFrame:
    return frame.lazy() if isinstance(frame, pl.DataFrame) else frame


def _columns_of(frame: pl.LazyFrame | pl.DataFrame) -> frozenset[str]:
    return frozenset(_lazy(frame).collect_schema().names())


def _schema_items(frame: pl.LazyFrame) -> _SchemaItems:
    schema = frame.collect_schema()
    return [(name, str(schema[name])) for name in schema.names()]


def _plan_of(frame: Any) -> Any:
    """A frame's uncapped plan, or a bundle's per-frame plans."""
    if isinstance(frame, dict):
        return {port: _lazy(port_frame) for port, port_frame in frame.items()}
    return _lazy(frame)


def _bundle_plans(name: str, bundle: Mapping[str, Any]) -> dict[str, pl.LazyFrame]:
    """A bundle's frames as plans; a frame that is none is refused naming the node by *name*."""
    plans: dict[str, pl.LazyFrame] = {}
    for label, port_frame in bundle.items():
        if not isinstance(port_frame, pl.LazyFrame | pl.DataFrame):
            raise TypeError(
                f"'{name}' multi-frame output for frame {label!r} is not a Polars "
                f"frame (got {type(port_frame).__name__})."
            )
        plans[label] = _lazy(port_frame)
    return plans


__all__ = [
    "AttributedFailure",
    "CollectPolicy",
    "MeasuredInput",
    "MeasurementQueries",
    "NodeMeasurement",
    "WalkPurpose",
    "WalkRequest",
    "WalkResult",
    "walk_graph",
]
