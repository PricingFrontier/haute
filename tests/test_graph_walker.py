"""The graph walker: one walk per execution, under a collect policy."""

from __future__ import annotations

import errno
from collections.abc import Callable, Iterator
from contextlib import nullcontext
from pathlib import Path
from typing import Any, cast

import numpy as np
import polars as pl
import pyarrow as pa
import pytest

from haute import _graph_walker, projection
from haute._execution_admission import ExecutionAdmissionError
from haute._execution_context import (
    ExecutionAdmission,
    ExecutionContext,
    ExecutionMemoryLimitExceededError,
    ExecutionProfile,
)
from haute._graph_walker import (
    CollectPolicy,
    MeasuredInput,
    WalkPurpose,
    WalkRequest,
    WalkResult,
    _Walk,
    walk_graph,
)
from haute._node_snapshots import NodeSnapshotStore
from haute._project_context import graph_pipeline_dir
from haute._seed_plans import SeedPlan, SeedPlanRequest, open_seed_plan
from haute._types import GraphEdge, GraphNode, NodeData, NodeType, PipelineGraph
from haute.deploy._scorer import admit_deploy_execution
from haute.errors import ContractMismatchError, SnapshotPlanInputsChangedError
from haute.executor import _build_node_fn, _compile_preamble
from haute.projection import (
    RUNTIME_INFERRED_STREAMING_RULE_NAME,
    ExecutionStrategyResult,
    ProjectionEdgeKey,
)
from tests._project import use_project
from tests.test_snapshot_seeding import _context, _identity, _staging_dirs


def _edge(source: str, target: str, target_handle: str | None = None) -> GraphEdge:
    return GraphEdge(
        id=f"e_{source}_{target}", source=source, target=target, targetHandle=target_handle
    )


def _node(node_id: str, node_type: NodeType, **config: object) -> GraphNode:
    return GraphNode(
        id=node_id, data=NodeData(label=node_id, nodeType=node_type, config=dict(config))
    )


def _source(root: Path, node_id: str, frame: pl.DataFrame, **config: object) -> GraphNode:
    path = root / f"{node_id}.parquet"
    frame.write_parquet(path)
    return _node(
        node_id, NodeType.DATA_INPUT, input_type="file", format="parquet", path=str(path), **config
    )


def test_sink_policy_collects_nothing() -> None:
    assert CollectPolicy.sink().purpose is WalkPurpose.SINK


def test_a_sink_walk_returns_each_node_lazy_frame_and_the_prepared_order(
    haute_scratch: Path,
) -> None:
    graph = PipelineGraph(
        nodes=[
            _source(haute_scratch, "src", pl.DataFrame({"x": [1, 2, 3]})),
            _node("double", NodeType.POLARS, code="df = src.with_columns(y=pl.col('x') * 2)"),
        ],
        edges=[_edge("src", "double")],
    )

    walked = walk_graph(graph, _build_node_fn, policy=CollectPolicy.sink())

    assert walked.order == ["src", "double"]
    assert walked.parents_of == {"src": [], "double": ["src"]}
    assert walked.id_to_name == {"src": "src", "double": "double"}
    assert all(isinstance(frame, pl.LazyFrame) for frame in walked.frames.values())
    assert walked.frames["double"].collect()["y"].to_list() == [2, 4, 6]


def test_a_sink_walk_computes_nothing_until_its_caller_collects() -> None:
    evaluated: list[int] = []

    def counted(frame: pl.DataFrame) -> pl.DataFrame:
        evaluated.append(frame.height)
        return frame.with_columns(y=pl.col("x") * 10)

    def build(node: GraphNode, **_kwargs: Any) -> tuple[str, Callable[..., Any], bool]:
        if node.id == "src":
            return node.id, lambda: pl.LazyFrame({"x": [1, 2, 3]}), True
        return (
            node.id,
            lambda frame: frame.map_batches(counted, schema={"x": pl.Int64, "y": pl.Int64}),
            False,
        )

    graph = PipelineGraph(
        nodes=[_node("src", NodeType.DATA_INPUT), _node("udf", NodeType.POLARS)],
        edges=[_edge("src", "udf")],
    )

    walked = walk_graph(graph, build, policy=CollectPolicy.sink(), enforce_contracts=False)

    assert evaluated == []
    assert walked.frames["udf"].collect()["y"].to_list() == [10, 20, 30]
    assert evaluated == [3]


def test_a_sink_walk_hands_back_the_recipes_a_full_write_is_chunked_by(
    haute_scratch: Path,
) -> None:
    graph = PipelineGraph(
        nodes=[
            _source(haute_scratch, "base", pl.DataFrame({"k": [1, 2], "a": [10, 20]})),
            _source(haute_scratch, "lookup", pl.DataFrame({"k": [1, 2], "b": ["x", "y"]})),
            _node(
                "joined",
                NodeType.EDGE_JOIN,
                how="left",
                on=["k"],
                maintain_order="left_right",
            ),
            _node(
                "shaped",
                NodeType.POLARS,
                code="df = joined.with_columns(c=pl.col('a') + 1)",
                selected_columns=["k", "c"],
            ),
        ],
        edges=[
            _edge("base", "joined", "base"),
            _edge("lookup", "joined", "join"),
            _edge("joined", "shaped"),
        ],
    )

    walked = walk_graph(graph, _build_node_fn, policy=CollectPolicy.sink())

    assert set(walked.join_recipes) == {"joined"}
    recipe = walked.write_recipes["shaped"]
    assert recipe.fn is not None
    # The pre-shaping frame of a node that selects its own columns.
    assert set(walked.unshaped_frames) == {"shaped"}
    assert walked.unshaped_frames["shaped"].collect_schema().names() == ["k", "a", "b", "c"]
    assert walked.frames["shaped"].collect().sort("k").to_dicts() == [
        {"k": 1, "c": 11},
        {"k": 2, "c": 21},
    ]


def test_a_walk_result_needs_only_its_frames() -> None:
    result = WalkResult(frames={})

    assert (result.order, result.write_recipes, result.unshaped_frames) == ([], {}, {})


@pytest.mark.parametrize("fails", [False, True], ids=["the-run-ends", "the-run-fails"])
def test_what_a_runs_joins_prove_is_recorded_once_however_it_ends(
    haute_scratch: Path, monkeypatch: pytest.MonkeyPatch, fails: bool
) -> None:
    # What each join reads of its inputs is known only from their schemas, once built.
    graph = PipelineGraph(
        nodes=[
            _source(haute_scratch, "quotes", pl.DataFrame({"k": [1], "a": [10], "a_unread": [0]})),
            _source(haute_scratch, "areas", pl.DataFrame({"k": [1], "b": [20], "b_unread": [0]})),
            _source(haute_scratch, "claims", pl.DataFrame({"k": [1], "c": [30], "c_unread": [0]})),
            _node("placed", NodeType.POLARS, code="df = quotes.join(areas, on='k')"),
            _node("known", NodeType.POLARS, code="df = quotes.join(claims, on='k')"),
            _node("area", NodeType.POLARS, code="df = placed.select('k', 'a', 'b')"),
            _node("claim", NodeType.POLARS, code="df = known.select('k', 'c')"),
            _node("answer", NodeType.POLARS, code="df = area.join(claim, on='k')"),
        ],
        edges=[
            _edge("quotes", "placed"),
            _edge("areas", "placed"),
            _edge("quotes", "known"),
            _edge("claims", "known"),
            _edge("placed", "area"),
            _edge("known", "claim"),
            _edge("area", "answer"),
            _edge("claim", "answer"),
        ],
    )

    def build_node(node: GraphNode, **kwargs: Any) -> tuple[str, Callable[..., Any], bool]:
        def refused(*_frames: pl.LazyFrame) -> pl.LazyFrame:
            raise ZeroDivisionError

        name, run, is_source = _build_node_fn(node, **kwargs)
        return name, refused if fails and node.id == "answer" else run, is_source

    planned: list[ExecutionStrategyResult] = []
    build = projection.build_execution_strategy_result

    def built(*args: Any, **kwargs: Any) -> ExecutionStrategyResult:
        planned.append(build(*args, **kwargs))
        return planned[-1]

    monkeypatch.setattr(projection, "build_execution_strategy_result", built)
    context = admit_deploy_execution(operation="price", row_count=2)

    try:
        with pytest.raises(ZeroDivisionError) if fails else nullcontext():
            walk_graph(
                graph,
                build_node,
                policy=CollectPolicy.sink(),
                preamble_ns={},
                execution_context=context,
            )
    finally:
        context.release_admission()

    assert len(planned) == 1
    assert context.projection_plan is planned[0]
    plan = planned[0].projection_plan
    proven = {
        (edge.source, edge.target): plan.edge_demands[ProjectionEdgeKey.from_edge(edge)]
        for edge in graph.edges
        if plan.diagnostics.edge_reasons[ProjectionEdgeKey.from_edge(edge)].rule
        == RUNTIME_INFERRED_STREAMING_RULE_NAME
    }
    assert proven == {
        ("quotes", "placed"): {"k", "a"},
        ("areas", "placed"): {"k", "b"},
        ("quotes", "known"): {"k"},
        ("claims", "known"): {"k", "c"},
    }
    # Both joins read the quotes, which need what the two read between them.
    assert plan.needed_by_node["quotes"] == {"k", "a"}


# ---------------------------------------------------------------------------
# A request of one quote: a frame several nodes read is worked out once
# ---------------------------------------------------------------------------


@pytest.fixture()
def one_quote() -> Iterator[ExecutionContext]:
    context = admit_deploy_execution(operation="price", row_count=1)
    yield context
    context.release_admission()


def _from_request(target: str) -> GraphEdge:
    """An edge out of the request, which names the table it takes, ``quotes``."""
    return GraphEdge(
        id=f"e_request_{target}", source="request", target=target, sourceHandle="quotes"
    )


def _counted(worked_out: list[str], name: str) -> Callable[[pl.LazyFrame], pl.LazyFrame]:
    """A step that notes *name* each time its rows are worked out, and changes nothing."""

    def noted(frame: pl.DataFrame) -> pl.DataFrame:
        worked_out.append(name)
        return frame

    return lambda frame: frame.map_batches(noted)


def _asked(
    edges: list[tuple[str, str]], worked_out: list[str], *sources: str
) -> tuple[PipelineGraph, Callable[..., Any]]:
    """A pipeline of a request, any other *sources*, and steps that note when each is worked
    out and join the rows they are given."""
    names = list(dict.fromkeys(name for edge in edges for name in edge))
    kinds = {"request": NodeType.API_INPUT, **dict.fromkeys(sources, NodeType.DATA_INPUT)}

    def build(node: GraphNode, **_kwargs: Any) -> tuple[str, Callable[..., Any], bool]:
        counted = _counted(worked_out, node.id)
        if node.id == "request":
            return node.id, lambda: {"quotes": pl.LazyFrame({"k": [1], "limit": [10]})}, True
        if node.id in kinds:
            return node.id, lambda: counted(pl.LazyFrame({"k": [1], node.id: [10]})), True

        def step(first: pl.LazyFrame, *others: pl.LazyFrame) -> pl.LazyFrame:
            for other in others:
                first = first.join(other, on="k", suffix=f"_{node.id}")
            return counted(first)

        return node.id, step, False

    graph = PipelineGraph(
        nodes=[_node(name, kinds.get(name, NodeType.POLARS)) for name in names],
        edges=[
            _from_request(target) if source == "request" else _edge(source, target)
            for source, target in edges
        ],
    )
    return graph, build


@pytest.mark.parametrize(
    ("rows", "profile", "at_once", "in_all"),
    [
        (1, None, 1, 1),
        (2, None, 0, 2),
        (1, ExecutionProfile.DEPLOY_LIVE, 0, 2),
    ],
    ids=["one-quote", "several-quotes", "a-named-profile-is-not-a-quote"],
)
def test_one_quote_works_out_a_frame_several_nodes_read_once(
    rows: int, profile: ExecutionProfile | None, at_once: int, in_all: int
) -> None:
    worked_out: list[str] = []
    edges = [("request", "rated"), ("rated", "premiums"), ("rated", "items")]
    graph, build = _asked(edges, worked_out)
    context = admit_deploy_execution(operation="price", row_count=rows, profile=profile)

    try:
        walked = walk_graph(
            graph,
            build,
            policy=CollectPolicy.sink(),
            enforce_contracts=False,
            execution_context=context,
        )
        assert worked_out.count("rated") == at_once
        # Each a query of its own, as the tables a Workbench Output answers are.
        for name in ("premiums", "items"):
            assert walked.frames[name].collect().to_dicts() == [{"k": 1, "limit": 10}]
    finally:
        context.release_admission()

    assert worked_out.count("rated") == in_all


def test_one_quote_holds_only_what_several_nodes_below_its_request_read(
    one_quote: ExecutionContext,
) -> None:
    worked_out: list[str] = []
    edges = [
        # Reference tables alone, read twice: as large as they are, whatever is asked.
        ("rates", "loaded"),
        ("loaded", "priced"),
        ("loaded", "checked"),
        # The request, joined to them, read twice.
        ("request", "typed"),
        ("typed", "priced"),
        ("priced", "checked"),
        ("priced", "premium"),
        # Read once.
        ("checked", "answer"),
    ]
    graph, build = _asked(edges, worked_out, "rates")

    walked = walk_graph(
        graph,
        build,
        policy=CollectPolicy.sink(),
        enforce_contracts=False,
        execution_context=one_quote,
    )

    assert sorted(worked_out) == ["loaded", "priced", "rates", "typed"]
    assert walked.frames["answer"].collect().height == 1
    assert worked_out.count("priced") == 1
    # Still a plan, which `checked` reads for itself.
    assert worked_out.count("loaded") == 2


def test_a_walk_that_only_resolves_schemas_works_nothing_out(one_quote: ExecutionContext) -> None:
    worked_out: list[str] = []
    edges = [("request", "rated"), ("rated", "premiums"), ("rated", "items")]
    graph, build = _asked(edges, worked_out)

    walked = walk_graph(
        graph,
        build,
        policy=CollectPolicy.sink(),
        enforce_contracts=False,
        execution_context=one_quote,
        schema_only=True,
    )

    assert walked.frames["items"].collect_schema().names() == ["k", "limit"]
    assert worked_out == []


def _typed(source: Path, first: str, second: str, built: str = "not a year") -> PipelineGraph:
    """A request whose columns, one of which cannot be typed, two nodes read by their code."""
    frame = pl.DataFrame({"limit": ["100"], "built": [built]})
    typed = "limit=pl.col('limit').cast(pl.Int64), built=pl.col('built').cast(pl.Int64)"
    return PipelineGraph(
        nodes=[
            _source(source, "rows", frame),
            _node("request", NodeType.API_INPUT),
            _node("typed", NodeType.POLARS, code=f"df = quotes.select({typed})"),
            _node("first", NodeType.POLARS, code=first),
            _node("second", NodeType.POLARS, code=second),
        ],
        edges=[_from_request("typed"), _edge("typed", "first"), _edge("typed", "second")],
    )


def _walk_request(graph: PipelineGraph, context: ExecutionContext, **asked: Any) -> WalkResult:
    """*graph* walked for one quote, its request the table its ``rows`` hold."""
    rows = pl.scan_parquet(graph.node_map["rows"].data.config["path"])

    def build(node: GraphNode, **kwargs: Any) -> tuple[str, Callable[..., Any], bool]:
        if node.id == "request":
            return node.id, lambda: {"quotes": rows}, True
        return _build_node_fn(node, **kwargs)

    return walk_graph(
        graph,
        build,
        policy=CollectPolicy.sink(),
        preamble_ns={},
        execution_context=context,
        **asked,
    )


def test_a_held_frame_holds_only_what_its_readers_ask_for(
    haute_scratch: Path, one_quote: ExecutionContext
) -> None:
    graph = _typed(
        haute_scratch,
        "df = typed.select(double=pl.col('limit') * 2)",
        "df = typed.select(half=pl.col('limit') / 2)",
    )

    walked = _walk_request(graph, one_quote)

    # `built` cannot be worked out, and no node reads it.
    assert walked.frames["typed"].collect_schema().names() == ["limit"]
    assert walked.frames["first"].collect().to_dicts() == [{"double": 200}]
    assert walked.frames["second"].collect().to_dicts() == [{"half": 50.0}]


@pytest.mark.parametrize("built", ["not a year", "out of memory"])
def test_a_frame_that_cannot_be_held_is_refused_only_by_what_reads_it(
    haute_scratch: Path, one_quote: ExecutionContext, built: str
) -> None:
    # Code the analysis cannot read asks for every column, among them one that fails.
    graph = _typed(
        haute_scratch,
        "df = typed.pipe(lambda frame: frame.select('limit'))",
        "df = typed.pipe(lambda frame: frame.select('built'))",
        built,
    )

    walked = _walk_request(graph, one_quote)

    assert walked.frames["first"].collect().to_dicts() == [{"limit": 100}]
    with pytest.raises(pl.exceptions.InvalidOperationError, match=built):
        walked.frames["second"].collect()


@pytest.mark.parametrize(("rows", "worked"), [(100_000, 1), (100_001, 3), (250_000, 3)])
def test_a_frame_longer_than_a_quotes_own_stays_a_plan_each_reader_filters(
    one_quote: ExecutionContext, monkeypatch: pytest.MonkeyPatch, rows: int, worked: int
) -> None:
    """A quote matched to a whole reference table is as large as that is, so no more of it is read
    than tells it from a quote's own."""
    read: list[int] = []
    collect = _graph_walker.streaming_collect

    def counted(plan: pl.LazyFrame, **options: Any) -> pl.DataFrame:
        held = collect(plan, **options)
        read.append(held.height)
        return held

    monkeypatch.setattr(_graph_walker, "streaming_collect", counted)
    worked_out: list[str] = []

    def build(node: GraphNode, **_kwargs: Any) -> tuple[str, Callable[..., Any], bool]:
        if node.id == "request":
            return node.id, lambda: {"quotes": pl.LazyFrame({"k": [1]})}, True
        if node.id != "matched":
            return node.id, lambda frame: frame.filter(pl.col("place") == 7), False
        places = _counted(worked_out, "matched")(pl.LazyFrame({"place": range(rows)}))
        return node.id, lambda frame: frame.join(places, how="cross"), False

    graph, _build = _asked([("request", "matched"), ("matched", "a"), ("matched", "b")], [])
    walked = walk_graph(
        graph,
        build,
        policy=CollectPolicy.sink(),
        enforce_contracts=False,
        execution_context=one_quote,
    )

    assert read == [min(rows, 100_001)]
    for name in ("a", "b"):
        assert walked.frames[name].collect().to_dicts() == [{"k": 1, "place": 7}]
    assert len(worked_out) == worked


def _refused_by_numpy() -> Exception:
    """NumPy's own kind of memory error, as it raises it for an array no machine can hold."""
    try:
        np.empty(1 << 62, dtype=np.int8)
    except MemoryError as exc:
        return exc
    raise AssertionError("an array of 2^62 bytes was held")


def _wrapping(inner: Exception) -> Exception:
    """A failure of a library's caller raised from *inner*."""
    outer = ValueError("The table could not be read")
    outer.__cause__ = inner
    return outer


@pytest.mark.parametrize(
    "refused",
    [
        MemoryError("bad allocation"),
        OSError(errno.ENOMEM, "Cannot allocate memory"),
        pl.exceptions.ComputeError("Cannot allocate memory (os error 12)"),
        pa.ArrowMemoryError("malloc of size 64 failed"),
        _refused_by_numpy(),
    ],
    ids=["native", "the-machine's", "polars", "arrow", "numpy"],
)
@pytest.mark.parametrize("wrapped", [False, True])
def test_a_quote_refused_memory_ends_where_its_frame_is_held_and_works_nothing_out_again(
    one_quote: ExecutionContext, refused: Exception, wrapped: bool
) -> None:
    tried: list[str] = []

    def build(node: GraphNode, **_kwargs: Any) -> tuple[str, Callable[..., Any], bool]:
        if node.id == "request":
            return node.id, lambda: {"quotes": pl.LazyFrame({"k": [1]})}, True

        def fails(frame: pl.DataFrame) -> pl.DataFrame:
            tried.append(node.id)
            raise _wrapping(refused) if wrapped else refused

        return node.id, lambda frame: frame.map_batches(fails), False

    graph, _build = _asked([("request", "rated"), ("rated", "a"), ("rated", "b")], [])
    with pytest.raises(MemoryError):
        walk_graph(
            graph,
            build,
            policy=CollectPolicy.sink(),
            enforce_contracts=False,
            execution_context=one_quote,
        )

    assert tried == ["rated"]


def test_a_reader_is_told_what_a_held_frames_node_puts_out(
    haute_scratch: Path, one_quote: ExecutionContext
) -> None:
    # What a join puts out is known only once its inputs are.
    graph = PipelineGraph(
        nodes=[
            _source(haute_scratch, "rows", pl.DataFrame({"state": ["TX"], "built": [1990]})),
            _source(haute_scratch, "rates", pl.DataFrame({"state": ["TX"], "rate": [0.5]})),
            _node("request", NodeType.API_INPUT),
            _node(
                "rated", NodeType.EDGE_JOIN, how="left", on=["state"], maintain_order="left_right"
            ),
            _node("first", NodeType.POLARS, code="df = rated.select(double=pl.col('rate') * 2)"),
            _node("second", NodeType.POLARS, code="df = rated.select(year=pl.col('biult'))"),
        ],
        edges=[
            _from_request("rated").model_copy(update={"targetHandle": "base"}),
            _edge("rates", "rated", "join"),
            _edge("rated", "first"),
            _edge("rated", "second"),
        ],
    )

    with pytest.raises(ContractMismatchError) as refused:
        _walk_request(graph, one_quote)

    # `built` is the column meant, and no node reads it.
    assert str(refused.value) == (
        "'second' needs the column 'biult', which is not in its input. "
        "Its input has a similar column: 'built'."
    )


def test_a_quote_over_its_memory_limit_stops_where_its_frame_is_held() -> None:
    limit = 1024**3
    grown: list[int] = []

    def build(node: GraphNode, **_kwargs: Any) -> tuple[str, Callable[..., Any], bool]:
        if node.id == "request":
            return node.id, lambda: {"quotes": pl.LazyFrame({"k": [1]})}, True

        def grows(frame: pl.DataFrame) -> pl.DataFrame:
            grown.append(limit + 1)
            return frame

        return node.id, lambda frame: frame.map_batches(grows), False

    graph, _build = _asked([("request", "rated"), ("rated", "a"), ("rated", "b")], [])
    context = ExecutionContext(
        operation="price",
        profile=ExecutionProfile.DEPLOY_LIVE,
        memory_limit_bytes=limit,
        memory_baseline_bytes=0,
        admission=ExecutionAdmission(
            operation="price",
            profile=ExecutionProfile.DEPLOY_LIVE,
            memory_limit_bytes=limit,
            rss_at_admission_bytes=0,
            rss_limit_bytes=None,
            headroom_bytes=limit,
            config_key="test",
            in_memory=True,
        ),
        # One reading over the limit, and none after it.
        memory_sampler=lambda: grown.pop() if grown else 0,
    )

    with pytest.raises(ExecutionMemoryLimitExceededError):
        walk_graph(
            graph,
            build,
            policy=CollectPolicy.sink(),
            enforce_contracts=False,
            execution_context=context,
        )


# ---------------------------------------------------------------------------
# Planned sink walks: a captured source waits for the input check
# ---------------------------------------------------------------------------


@pytest.fixture()
def project(haute_scratch: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    use_project(haute_scratch)
    (haute_scratch / "main.py").write_text("# pipeline\n", encoding="utf-8")
    return haute_scratch


def _shaped_source_graph(project: Path) -> PipelineGraph:
    """A Data Input with post-load code (a captured point) that selects its own columns."""
    return PipelineGraph(
        nodes=[
            _source(
                project,
                "src",
                pl.DataFrame({"id": [0, 1, 2], "a": [5, 6, 7], "b": [8, 9, 10]}),
                code="df = df.with_columns((pl.col('a') + 1).alias('a1')).sort('a1')",
                selected_columns=["id", "a1"],
            ),
            _node("T", NodeType.MODELLING),
        ],
        edges=[_edge("src", "T")],
        source_file=str(project / "main.py"),
    )


def _plan_request(graph: PipelineGraph) -> SeedPlanRequest:
    return SeedPlanRequest(
        graph=graph,
        target_node_id="T",
        source="live",
        profile=ExecutionProfile.TRAINING_PREP,
        required_columns_by_node={"T": ["a1"]},
    )


def _walk_under(plan: SeedPlan, graph: PipelineGraph, context: ExecutionContext) -> WalkResult:
    return walk_graph(
        graph,
        _build_node_fn,
        policy=CollectPolicy.sink(),
        target_node_id="T",
        preamble_ns=_compile_preamble(graph.preamble or "", pipeline_dir=graph_pipeline_dir(graph))
        or None,
        required_columns_by_node={"T": ["a1"]},
        execution_context=context,
        prepare_inputs=False,
        snapshot_plan=plan,
    )


def test_a_planned_walk_captures_a_shaped_source_with_its_columns_before_shaping(
    project: Path,
) -> None:
    store = NodeSnapshotStore(project)
    graph = _shaped_source_graph(project)
    context = _context(ExecutionProfile.TRAINING_PREP)
    with open_seed_plan(_plan_request(graph), store=store, execution_context=context) as plan:
        walked = _walk_under(plan, graph, context)
        output = walked.frames["T"].collect()

    metrics = context.metrics_payload(status="completed")
    captures = cast(list[dict[str, Any]], metrics["shared_snapshot_captures"])
    assert [(capture["node_id"], capture["outcome"]) for capture in captures] == [
        ("src", "published")
    ]
    latest = store.latest_generation(_identity(store, graph, "src"))
    assert latest is not None
    # The capture records what the source offered before its own selection.
    assert latest.unshaped_columns == tuple(
        (name, str(dtype)) for name, dtype in walked.unshaped_frames["src"].collect_schema().items()
    )
    assert [name for name, _dtype in latest.unshaped_columns] == ["id", "a", "b", "a1"]
    assert output["a1"].to_list() == [6, 7, 8]


def test_a_planned_walk_refuses_changed_inputs_before_capturing_a_source(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = NodeSnapshotStore(project)
    graph = _shaped_source_graph(project)
    context = _context(ExecutionProfile.TRAINING_PREP)
    staged: list[str] = []

    def staging_tripwire(self: NodeSnapshotStore, identity: Any, **_kwargs: Any) -> Any:
        staged.append(identity.digest)
        raise AssertionError("a capture was staged before the input check")

    with open_seed_plan(_plan_request(graph), store=store, execution_context=context) as plan:
        pl.DataFrame({"id": [0], "a": [1], "b": [2]}).write_parquet(project / "src.parquet")
        monkeypatch.setattr(NodeSnapshotStore, "stage_node_output", staging_tripwire)
        with pytest.raises(SnapshotPlanInputsChangedError):
            _walk_under(plan, graph, context)

    # The walk refused before staging anything, not after writing and discarding it.
    assert staged == []

    # Refused before anything was sunk, not merely before it was published.
    assert context.metrics_payload()["shared_snapshot_captures"] == []
    assert store.latest_generation(_identity(store, graph, "src")) is None
    assert not _staging_dirs(store)


# ---------------------------------------------------------------------------
# Display walks: preview and trace
# ---------------------------------------------------------------------------


def _chain_graph(root: Path) -> PipelineGraph:
    return PipelineGraph(
        nodes=[
            _source(root, "src", pl.DataFrame({"x": list(range(10))})),
            _node("double", NodeType.POLARS, code="df = src.with_columns(y=pl.col('x') * 2)"),
            _node(
                "shaped",
                NodeType.POLARS,
                code="df = double.with_columns(z=pl.col('y') + 1)",
                selected_columns=["x", "z"],
            ),
        ],
        edges=[_edge("src", "double"), _edge("double", "shaped")],
    )


def test_a_display_walk_collects_each_node_to_its_limit_and_keeps_uncapped_plans(
    haute_scratch: Path,
) -> None:
    walked = walk_graph(
        _chain_graph(haute_scratch),
        _build_node_fn,
        policy=CollectPolicy.display(row_limit=4, row_limits_by_node={"double": 2}),
    )

    assert walked.run_order == ["src", "double", "shaped"]
    assert {node_id: frame.height for node_id, frame in walked.collected.items()} == {
        "src": 4,
        "double": 2,
        "shaped": 4,
    }
    # Consumers never read a limited collection: every plan is the whole output.
    assert walked.frames["shaped"].collect().height == 10
    assert walked.available_columns["shaped"] == [
        ("x", "Int64"),
        ("y", "Int64"),
        ("z", "Int64"),
    ]
    assert walked.output_columns["shaped"] == [("x", "Int64"), ("z", "Int64")]
    assert set(walked.timings) == {"src", "double", "shaped"}


def test_a_display_walk_collects_only_the_named_nodes(haute_scratch: Path) -> None:
    walked = walk_graph(
        _chain_graph(haute_scratch),
        _build_node_fn,
        policy=CollectPolicy.display(collect={"shaped"}, row_limit=3),
    )

    assert set(walked.collected) == {"shaped"}
    assert walked.collected["shaped"].columns == ["x", "z"]
    # An uncollected ancestor still reports its full schema.
    assert walked.output_columns["double"] == [("x", "Int64"), ("y", "Int64")]


def test_a_display_walk_records_node_failures_when_the_policy_says_so(
    haute_scratch: Path,
) -> None:
    graph = _chain_graph(haute_scratch)
    graph.nodes[1] = _node("double", NodeType.POLARS, code="df = src.with_columns(y=undefined)")

    walked = walk_graph(graph, _build_node_fn, policy=CollectPolicy.display(record_failures=True))

    assert walked.collected["double"] is None
    assert "undefined" in walked.errors["double"]
    assert walked.errors["shaped"].startswith("Upstream node(s) failed: double: ")
    # The failing node was timed; the node below it never ran.
    assert "double" in walked.timings and "shaped" not in walked.timings
    assert set(walked.frames) == {"src"}

    with pytest.raises(NameError, match="undefined"):
        walk_graph(graph, _build_node_fn, policy=CollectPolicy.display())


@pytest.mark.parametrize(
    "code",
    ["df = src.with_columns(y=pl.col('missing'))", "df = src.unpivot(on=['x'], index=['missing'])"],
    ids=["expression", "unpivot"],
)
def test_a_missing_column_reads_as_one_sentence_naming_it(haute_scratch: Path, code: str) -> None:
    graph = _chain_graph(haute_scratch)
    graph.nodes[1] = _node("double", NodeType.POLARS, code=code)

    walked = walk_graph(graph, _build_node_fn, policy=CollectPolicy.display(record_failures=True))

    # Polars words it `unable to find column "missing"; valid columns: [...]` or
    # `"missing" not found`, then appends the plan it resolved (whose scan prints the
    # source's path) and the operations it was resolving.
    assert walked.errors["double"] == 'Column "missing" does not exist.'
    assert (
        walked.errors["shaped"]
        == 'Upstream node(s) failed: double: Column "missing" does not exist.'
    )


def test_any_other_recorded_polars_failure_is_its_sentence_without_the_plan(
    haute_scratch: Path,
) -> None:
    graph = _chain_graph(haute_scratch)
    graph.nodes[1] = _node(
        "double", NodeType.POLARS, code="df = src.with_columns(y=pl.col('x') + 'a')"
    )

    walked = walk_graph(graph, _build_node_fn, policy=CollectPolicy.display(record_failures=True))

    assert walked.errors["double"].startswith("arithmetic on dtypes i64 and str is not allowed")
    assert "\n" not in walked.errors["double"]


def _expander_graph(root: Path, *consumers: GraphNode, **shaping: object) -> PipelineGraph:
    """A Scenario Expander whose builder contract promises price_adjustment."""
    return PipelineGraph(
        nodes=[
            _source(root, "src", pl.DataFrame({"quote_id": [1, 2], "premium": [100.0, 200.0]})),
            _node(
                "grid",
                NodeType.SCENARIO_EXPANDER,
                column_name="price_adjustment",
                min_value=0.9,
                max_value=1.1,
                step_count=3,
                **shaping,
            ),
            *consumers,
        ],
        edges=[_edge("src", "grid"), *(_edge("grid", node.id) for node in consumers)],
    )


_DISPLAY_AND_LAZY_WALKS = pytest.mark.parametrize(
    "policy",
    [CollectPolicy.display(), CollectPolicy.sink()],
    ids=["display", "lazy"],
)


@_DISPLAY_AND_LAZY_WALKS
@pytest.mark.parametrize(
    ("shaping", "columns"),
    [
        (
            {"selected_columns": ["quote_id", "premium", "scenario_index"]},
            ["quote_id", "premium", "scenario_index"],
        ),
        (
            {"column_renames": {"price_adjustment": "adj"}},
            ["quote_id", "premium", "scenario_index", "adj"],
        ),
    ],
    ids=["deselected", "renamed"],
)
def test_a_node_may_deselect_or_rename_a_column_it_creates(
    haute_scratch: Path, policy: CollectPolicy, shaping: dict[str, object], columns: list[str]
) -> None:
    walked = walk_graph(
        _expander_graph(haute_scratch, **shaping),
        _build_node_fn,
        policy=policy,
        enforce_contracts=True,
    )

    output = walked.frames["grid"].collect()
    assert output.columns == columns
    assert output.height == 6


@_DISPLAY_AND_LAZY_WALKS
def test_a_consumer_of_a_deselected_column_fails_at_its_own_input(
    haute_scratch: Path, policy: CollectPolicy
) -> None:
    consumer = _node(
        "uses_adj",
        NodeType.POLARS,
        code="df = grid.with_columns(scaled=pl.col('premium') * pl.col('price_adjustment'))",
        contract={"inputs": ["premium", "price_adjustment"], "outputs": ["scaled"]},
    )
    graph = _expander_graph(
        haute_scratch, consumer, selected_columns=["quote_id", "premium", "scenario_index"]
    )

    with pytest.raises(ContractMismatchError) as raised:
        walk_graph(graph, _build_node_fn, policy=policy, enforce_contracts=True)

    assert str(raised.value) == (
        "'uses_adj' needs the column 'price_adjustment', which is not in its input."
    )
    assert raised.value.context["node_id"] == "uses_adj"


@_DISPLAY_AND_LAZY_WALKS
def test_a_shaping_node_that_does_not_create_a_promised_column_still_fails(
    haute_scratch: Path, policy: CollectPolicy
) -> None:
    graph = PipelineGraph(
        nodes=[
            _source(haute_scratch, "src", pl.DataFrame({"a": [1, 2], "b": [3, 4]})),
            _node(
                "t",
                NodeType.POLARS,
                code="df = src.with_columns(c=pl.col('a'))",
                contract={"inputs": ["a"], "outputs": ["new_col"]},
                selected_columns=["a", "c"],
            ),
        ],
        edges=[_edge("src", "t")],
    )

    with pytest.raises(ContractMismatchError) as raised:
        walk_graph(graph, _build_node_fn, policy=policy, enforce_contracts=True)

    assert str(raised.value) == (
        "'t' did not create the column 'new_col', which its contract says it outputs."
    )


@pytest.mark.parametrize("budgeted", [True, False])
@pytest.mark.parametrize(
    "refused",
    [
        "raise MemoryError('bad allocation')",
        "raise OSError(12, 'Cannot allocate memory')",
        "raise pl.exceptions.ComputeError('Cannot allocate memory (os error 12)')",
        "raise ValueError('The table could not be read') from MemoryError('bad allocation')",
        "import numpy as np\ndf = pl.LazyFrame({'x': np.empty(1 << 62, dtype=np.int8)})",
        "import pyarrow as pa\nraise pa.ArrowMemoryError('malloc of size 64 failed')",
    ],
    ids=["native", "the-machine's", "polars", "wrapped", "numpy", "arrow"],
)
def test_a_native_allocation_failure_ends_the_walk_as_a_memory_error(
    haute_scratch: Path, budgeted: bool, refused: str
) -> None:
    """Memory refused is the run exceeding its memory cap, never the node's own failure.

    Native code (CatBoost's ``bad allocation``) fails an allocation the
    process's cap refuses with a bare MemoryError, NumPy and Arrow with a kind
    of their own, the operating system and Polars with other errors; recorded
    at the node it read as a fault of whichever node happened to allocate.
    """
    from haute._execution_context import ExecutionMemoryLimitExceededError, current_rss_bytes

    graph = _chain_graph(haute_scratch)
    graph.nodes[1] = _node("double", NodeType.POLARS, code=refused)
    limit = 4 * 1024**3
    context = (
        ExecutionContext(
            "pipeline_preview",
            ExecutionProfile.PREVIEW_EAGER,
            memory_limit_bytes=limit,
            memory_baseline_bytes=current_rss_bytes(),
        )
        if budgeted
        else None
    )

    with pytest.raises(MemoryError) as raised:
        walk_graph(
            graph,
            _build_node_fn,
            policy=CollectPolicy.display(record_failures=True),
            execution_context=context,
        )

    if budgeted:
        assert isinstance(raised.value, ExecutionMemoryLimitExceededError)
        assert raised.value.limit_bytes == limit
        assert "memory growth budget" in str(raised.value)
    else:
        # No budget to name: the allocation failure itself ends the walk.
        assert not isinstance(raised.value, ExecutionMemoryLimitExceededError)


def _shown_with(refused: Exception, context: ExecutionContext) -> WalkResult:
    """A request's one step, which raises *refused*, walked as a preview shows it."""

    def build(node: GraphNode, **_kwargs: Any) -> tuple[str, Callable[..., Any], bool]:
        if node.id == "src":
            return node.id, lambda: pl.LazyFrame({"x": [1]}), True

        def fails(frame: pl.LazyFrame) -> pl.LazyFrame:
            raise refused

        return node.id, fails, False

    graph, _build = _asked([("src", "rated")], [], "src")
    return walk_graph(
        graph,
        build,
        policy=CollectPolicy.display(record_failures=True),
        execution_context=context,
    )


def test_a_run_past_its_budget_ends_with_the_figures_it_was_found_with(
    one_quote: ExecutionContext,
) -> None:
    past = ExecutionMemoryLimitExceededError("price", rss_bytes=2, limit_bytes=1)

    with pytest.raises(ExecutionMemoryLimitExceededError) as raised:
        _shown_with(past, one_quote)

    assert raised.value is past


def test_a_step_whose_own_run_is_turned_away_has_failed_and_not_the_run_it_is_in(
    one_quote: ExecutionContext,
) -> None:
    """No memory was refused this run: another was given no room to start."""
    turned_away = ExecutionAdmissionError(
        "score",
        profile=ExecutionProfile.DEPLOY_LIVE,
        memory_limit_bytes=1,
        rss_at_admission_bytes=None,
        reason="in_flight_limit_reached",
    )

    walked = _shown_with(turned_away, one_quote)

    assert walked.errors == {"rated": str(turned_away)}


@pytest.mark.parametrize(
    ("limits", "message"),
    [
        ({"": 1}, "must be node ids"),
        ({"node": 0}, "positive integers"),
        ({"node": True}, "positive integers"),
    ],
)
def test_collection_limits_are_positive_integers_keyed_by_node(
    limits: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        CollectPolicy.display(row_limits_by_node=limits)
    with pytest.raises(ValueError, match=message):
        CollectPolicy.display(column_limits_by_node=limits)


# ---------------------------------------------------------------------------
# Failure paths every walk keeps
# ---------------------------------------------------------------------------


def _two_node_graph() -> PipelineGraph:
    return PipelineGraph(
        nodes=[_node("src", NodeType.DATA_INPUT), _node("child", NodeType.POLARS)],
        edges=[_edge("src", "child")],
    )


def _builder(
    source_result: object, child: Callable[..., Any] | None = None
) -> Callable[..., tuple[str, Callable[..., Any], bool]]:
    def build(node: GraphNode, **_kwargs: Any) -> tuple[str, Callable[..., Any], bool]:
        if node.id == "src":
            return node.id, lambda: source_result, True
        return node.id, child or (lambda frame: frame), False

    return build


def test_a_sink_walk_records_the_width_of_a_collected_source() -> None:
    context = ExecutionContext(operation="walk", profile=ExecutionProfile.LAZY_SINK)

    walked = walk_graph(
        _two_node_graph(),
        _builder(pl.DataFrame({"x": [1], "y": [2]})),
        policy=CollectPolicy.sink(),
        enforce_contracts=False,
        execution_context=context,
    )

    assert isinstance(walked.frames["src"], pl.LazyFrame)
    widths = cast(dict[str, Any], context.metrics_payload(status="completed")["column_widths"])
    by_node = {item["node_id"]: item for item in widths["items"]}
    assert by_node["src"]["output_width"] == 2


@pytest.mark.parametrize("record_failures", [False, True])
def test_a_display_walk_refuses_a_result_that_is_not_a_frame(record_failures: bool) -> None:
    policy = CollectPolicy.display(record_failures=record_failures)
    if not record_failures:
        with pytest.raises(TypeError, match="returned int; expected a Polars frame"):
            walk_graph(_two_node_graph(), _builder(7), policy=policy, enforce_contracts=False)
        return

    walked = walk_graph(_two_node_graph(), _builder(7), policy=policy, enforce_contracts=False)

    assert walked.errors["src"] == "'src' returned int; expected a Polars frame."
    assert walked.errors["child"].startswith("Upstream node(s) failed: src: ")


def test_a_display_walk_refuses_a_bundle_frame_that_is_not_a_frame() -> None:
    bundle = {"quotes": pl.LazyFrame({"x": [1]}), "broken": "not a frame"}

    with pytest.raises(TypeError, match="frame 'broken' is not a Polars frame"):
        walk_graph(
            _two_node_graph(),
            _builder(bundle),
            policy=CollectPolicy.display(),
            enforce_contracts=False,
            target_node_id="src",
        )


def test_a_display_walk_refuses_a_projection_its_node_does_not_produce() -> None:
    """The caller's demand, carried to a parent that lacks the column, fails loudly."""
    graph = PipelineGraph(
        nodes=[
            _node("src", NodeType.DATA_INPUT),
            _node("child", NodeType.POLARS, code="df = src.with_columns(b=pl.col('a') + 1)"),
        ],
        edges=[_edge("src", "child")],
    )

    def build(node: GraphNode, **kwargs: Any) -> tuple[str, Callable[..., Any], bool]:
        if node.id == "src":
            return node.id, lambda: pl.LazyFrame({"x": [1]}), True
        return _build_node_fn(node, **kwargs)

    with pytest.raises(ContractMismatchError, match="Eager projection references columns"):
        walk_graph(
            graph,
            build,
            policy=CollectPolicy.display(),
            required_columns_by_node={"child": ["b"]},
            enforce_contracts=False,
        )


def test_a_planned_sink_walk_stops_at_a_source_that_fails_to_build(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failing source stops the walk while sources bind: nothing is captured first.

    The captured source binds before the failing one, so a walk that held the
    failure until the node's turn would capture it before reporting.
    """
    store = NodeSnapshotStore(project)
    captured = _shaped_source_graph(project)
    good = captured.nodes[0].model_copy(update={"id": "good"})
    good.data.label = "good"
    bad = _source(project, "bad", pl.DataFrame({"id": [0], "w": [1]}), code="df = df")
    graph = PipelineGraph(
        nodes=[
            good,
            bad,
            _node("J", NodeType.POLARS, code="df = good.join(bad, on='id', how='left')"),
            _node("T", NodeType.MODELLING),
        ],
        edges=[_edge("good", "J"), _edge("bad", "J"), _edge("J", "T")],
        source_file=str(project / "main.py"),
    )
    context = _context(ExecutionProfile.TRAINING_PREP)
    staged: list[str] = []
    real_stage = NodeSnapshotStore.stage_node_output

    def recording_stage(self: NodeSnapshotStore, identity: Any, **kwargs: Any) -> Any:
        staged.append(identity.digest)
        return real_stage(self, identity, **kwargs)

    def failing(node: GraphNode, **kwargs: Any) -> tuple[str, Callable[..., Any], bool]:
        name, fn, is_source = _build_node_fn(node, **kwargs)
        if node.id != "bad":
            return name, fn, is_source

        def broken() -> pl.LazyFrame:
            raise RuntimeError("the source cannot be read")

        return name, broken, is_source

    request = SeedPlanRequest(
        graph=graph, target_node_id="T", source="live", profile=ExecutionProfile.TRAINING_PREP
    )
    with open_seed_plan(request, store=store, execution_context=context) as plan:
        assert "good" in plan.decision.captures
        monkeypatch.setattr(NodeSnapshotStore, "stage_node_output", recording_stage)
        with pytest.raises(RuntimeError, match="the source cannot be read"):
            walk_graph(
                graph,
                failing,
                policy=CollectPolicy.sink(),
                target_node_id="T",
                execution_context=context,
                prepare_inputs=False,
                snapshot_plan=plan,
            )

    assert staged == []


def test_a_walk_refuses_a_node_whose_parent_frame_is_missing() -> None:
    """A defensive invariant: every parent is built or seeded before its children."""
    walk = _Walk(
        WalkRequest(graph=_two_node_graph(), build_node_fn=_builder(pl.LazyFrame({"x": [1]}))),
        CollectPolicy.sink(),
    )
    walk.prepare()
    walk._init_walk_state()

    with pytest.raises(ValueError, match=r"Node 'child' is missing input\(s\) from: \['src'\]"):
        walk._visit("child")


class _RowCounts:
    """Measurement queries that count rows and read every column."""

    def input_query(self, node: GraphNode, measured: MeasuredInput) -> pl.LazyFrame:
        return measured.frame.select(pl.len().alias("rows"), pl.all().null_count().sum())

    def joint_query(self, node: GraphNode, inputs: object) -> None:
        return None

    def output_query(
        self, node: GraphNode, port: str | None, frame: pl.LazyFrame, inputs: object
    ) -> pl.LazyFrame:
        return frame.select(pl.len().alias("rows"), pl.all().null_count().sum())


def test_a_measuring_walk_records_each_failure_against_the_node_it_belongs_to(
    haute_scratch: Path,
) -> None:
    """A builder's failure is its own node's; a failure collecting an input is
    its producer's, at or upstream; independent branches still measure."""
    graph = PipelineGraph(
        nodes=[
            _source(haute_scratch, "src", pl.DataFrame({"x": ["1", "two", "3"]})),
            _node("unbuildable", NodeType.RATING_STEP, tables="not a list"),
            _node(
                "as_int", NodeType.POLARS, code="df = src.with_columns(pl.col('x').cast(pl.Int64))"
            ),
            _node("reads_unbuildable", NodeType.POLARS, code="df = unbuildable"),
            _node("reads_as_int", NodeType.POLARS, code="df = as_int"),
            _node("also_reads_as_int", NodeType.POLARS, code="df = as_int.head(1)"),
            _node("independent", NodeType.POLARS, code="df = src.with_columns(y=pl.lit(1))"),
        ],
        edges=[
            _edge("src", "unbuildable"),
            _edge("src", "as_int"),
            _edge("unbuildable", "reads_unbuildable"),
            _edge("as_int", "reads_as_int"),
            _edge("as_int", "also_reads_as_int"),
            _edge("src", "independent"),
        ],
    )
    checked = ("reads_unbuildable", "reads_as_int", "also_reads_as_int", "independent")

    walked = walk_graph(
        graph,
        _build_node_fn,
        policy=CollectPolicy.measuring(checked=checked, row_bound=2, queries=_RowCounts()),
    )

    assert walked.frames == {}
    assert {
        node: failure.at_or_upstream for node, failure in walked.attributed_failures.items()
    } == {
        "unbuildable": False,
        "as_int": True,
    }
    inherited = {
        node: (measurement.status, measurement.failure and measurement.failure.node_id)
        for node, measurement in walked.measurements.items()
    }
    assert inherited == {
        "reads_unbuildable": ("upstream_failed", "unbuildable"),
        "reads_as_int": ("upstream_failed", "as_int"),
        "also_reads_as_int": ("upstream_failed", "as_int"),
        "independent": ("measured", None),
    }
    independent = walked.measurements["independent"]
    # Each measured frame is cut to the row bound.
    assert independent.inputs[0] == ("src", {"rows": 2, "x": 0})
    assert independent.outputs == ((None, {"rows": 2, "x": 0, "y": 0}),)


@pytest.mark.parametrize("at", ["node", "producer"])
@pytest.mark.parametrize(
    "refused",
    [MemoryError("bad allocation"), pa.ArrowMemoryError("malloc of size 64 failed")],
    ids=["native", "arrow"],
)
@pytest.mark.parametrize("wrapped", [False, True])
def test_a_measuring_walk_ends_where_memory_is_refused(
    refused: Exception, wrapped: bool, at: str
) -> None:
    """It is the run's failure, not one of the node measured or of the one it reads."""

    def fails(frame: pl.DataFrame) -> pl.DataFrame:
        raise _wrapping(refused) if wrapped else refused

    def build(node: GraphNode, **_kwargs: Any) -> tuple[str, Callable[..., Any], bool]:
        if node.id == "src":
            return node.id, lambda: pl.LazyFrame({"x": [1]}), True
        failing = node.id == ("child" if at == "node" else "between")
        return node.id, lambda frame: frame.map_batches(fails) if failing else frame, False

    graph, _build = _asked([("src", "between"), ("between", "child")], [], "src")
    with pytest.raises(MemoryError):
        walk_graph(
            graph,
            build,
            policy=CollectPolicy.measuring(checked=("child",), row_bound=2, queries=_RowCounts()),
        )


def test_a_measuring_policy_carries_queries_and_a_row_bound() -> None:
    with pytest.raises(ValueError, match="carries queries"):
        CollectPolicy(purpose=WalkPurpose.MEASURE, row_limit=10)
    with pytest.raises(ValueError, match="carries queries"):
        CollectPolicy(purpose=WalkPurpose.DISPLAY, queries=_RowCounts())
    with pytest.raises(ValueError, match="row bound"):
        CollectPolicy(purpose=WalkPurpose.MEASURE, queries=_RowCounts())


def _diamond_walk(shared_code: str, *, row_limit: int | None) -> tuple[WalkResult, list[int]]:
    """A source two branches read through *shared*, collected once where they meet.

    The source counts its computations; *shared*'s declared code is what the walker
    classifies, while its builder only adds a column.
    """
    reads: list[int] = []

    def counted(frame: pl.DataFrame) -> pl.DataFrame:
        reads.append(frame.height)
        return frame

    def node(node_id: str, node_type: NodeType = NodeType.POLARS, **config: object) -> GraphNode:
        return GraphNode(
            id=node_id, data=NodeData(label=node_id, nodeType=node_type, config=dict(config))
        )

    def build(built: GraphNode, **_kwargs: object) -> tuple[str, object, bool]:
        steps = {
            "src": lambda: pl.LazyFrame({"x": list(range(100))}).map_batches(counted),
            "shared": lambda f: f.with_columns(y=pl.col("x") * 2),
            "low": lambda f: f.filter(pl.col("y") < 50),
            "high": lambda f: f.filter(pl.col("y") >= 50).select(pl.col("x").alias("x_high")),
            "both": lambda low, high: pl.concat([low.select("x"), high.select(x="x_high")]),
        }
        return built.id, steps[built.id], built.id == "src"

    graph = PipelineGraph(
        nodes=[
            node("src", NodeType.DATA_INPUT),
            node("shared", code=shared_code),
            *(node(n) for n in ("low", "high", "both")),
        ],
        edges=[
            GraphEdge(id="1", source="src", target="shared"),
            GraphEdge(id="2", source="shared", target="low"),
            GraphEdge(id="3", source="shared", target="high"),
            GraphEdge(id="4", source="low", target="both"),
            GraphEdge(id="5", source="high", target="both"),
        ],
    )
    result = walk_graph(
        graph,
        build,
        policy=CollectPolicy.display(collect=["both"], row_limit=row_limit, record_failures=True),
    )
    assert result.errors == {}
    return result, reads


@pytest.mark.parametrize(
    "shared_code",
    [
        "df = src.group_by('x').agg(pl.len())",
        "df = src.unique()",
        "df = src.map_batches(score)",
    ],
)
def test_a_limited_preview_shares_a_frame_its_row_limit_cannot_reach(shared_code: str) -> None:
    """The branches meet in the collected node and the shared frame's code holds an
    operation the limit cannot pass: one cache, one computation."""
    result, reads = _diamond_walk(shared_code, row_limit=10)

    assert reads == [100]
    assert "CACHE" in result.frames["low"].explain(optimized=False)


@pytest.mark.parametrize(
    "shared_code",
    [
        "df = src.with_columns(y=pl.col('x') * 2)",
        "df = src.sort('x')",
        "df = src.join(other, on='x', how='left')",
        "df = helper(src)",
    ],
)
def test_a_limited_preview_recomputes_a_frame_its_row_limit_reaches(shared_code: str) -> None:
    """A row-local frame, a sort (a top-k under the limit), a join (its probe side
    streams) or code the analyser cannot classify is computed once per path, with no
    cache to stop the limit reaching the source."""
    result, reads = _diamond_walk(shared_code, row_limit=10)

    assert len(reads) == 2
    assert "CACHE" not in result.frames["low"].explain(optimized=False)


def test_a_preview_without_a_row_limit_shares_every_frame_its_branches_meet_below() -> None:
    result, reads = _diamond_walk("df = src.with_columns(y=pl.col('x') * 2)", row_limit=None)

    assert reads == [100]
    assert "CACHE" in result.frames["low"].explain(optimized=False)


def _shared_by(graph: PipelineGraph, collect: str, *, row_limit: int | None = 10) -> set[str]:
    """The frames a display walk of *graph* collected at *collect* decides to share."""
    walk = _Walk(
        WalkRequest(
            graph=graph, build_node_fn=_builder(pl.LazyFrame({"x": [1]})), target_node_id=collect
        ),
        CollectPolicy.display(collect=[collect], row_limit=row_limit),
    )
    return {source for source, _port in walk._frames_to_share()}


def _read_twice_by(reader: NodeType) -> PipelineGraph:
    """A grouped frame two *reader* nodes read, whose branches meet in one collection."""
    return PipelineGraph(
        nodes=[
            _node("src", NodeType.DATA_INPUT),
            _node("grouped", NodeType.POLARS, code="df = src.group_by('x').agg(pl.len())"),
            _node("left", reader),
            _node("right", reader),
            _node("both", NodeType.POLARS, code="df = pl.concat([left, right])"),
        ],
        edges=[
            _edge("src", "grouped"),
            _edge("grouped", "left"),
            _edge("grouped", "right"),
            _edge("left", "both"),
            _edge("right", "both"),
        ],
    )


@pytest.mark.parametrize("reader", [NodeType.MODEL_SCORE, NodeType.OUTPUT])
def test_a_frame_read_through_a_python_scan_is_not_shared(reader: NodeType) -> None:
    """A Python scan collects its input in a query of its own, so two of them meeting
    below a frame never compute it in one query: a cache would hold a copy for each."""
    assert _shared_by(_read_twice_by(reader), "both") == set()


def test_a_frame_two_rating_steps_read_is_shared_where_they_meet() -> None:
    """A Rating Step reports no miss, so its lookup is a plain left join in the query that
    reads it: two meeting below a frame the limit cannot reach compute it once."""
    assert _shared_by(_read_twice_by(NodeType.RATING_STEP), "both") == {"grouped"}


def _joined_graph(*, grouped_side: str, how: str = "left") -> PipelineGraph:
    """An Edge Join of quotes and a grouped input, read by two branches that meet."""
    other_side = "join" if grouped_side == "base" else "base"
    return PipelineGraph(
        nodes=[
            _node("quotes", NodeType.DATA_INPUT),
            _node("lookup", NodeType.DATA_INPUT),
            _node("grouped", NodeType.POLARS, code="df = lookup.group_by('k').agg(pl.len())"),
            _node("joined", NodeType.EDGE_JOIN, how=how, on=["k"]),
            _node("a", NodeType.POLARS, code="df = joined.select('k')"),
            _node("b", NodeType.POLARS, code="df = joined.select(k2='k')"),
            _node("both", NodeType.POLARS, code="df = pl.concat([a, b], how='diagonal')"),
        ],
        edges=[
            _edge("lookup", "grouped"),
            _edge("grouped", "joined", target_handle=grouped_side),
            _edge("quotes", "joined", target_handle=other_side),
            _edge("joined", "a"),
            _edge("joined", "b"),
            _edge("a", "both"),
            _edge("b", "both"),
        ],
    )


@pytest.mark.parametrize(
    ("grouped_side", "how"),
    [("join", "left"), ("join", "semi"), ("base", "right"), ("base", "inner"), ("join", "full")],
)
def test_a_blocker_off_a_joins_probe_side_does_not_share_the_join(
    grouped_side: str, how: str
) -> None:
    """The limit still reaches the side whose rows the join keeps (a right join keeps
    its join input's), which a cache would read whole; of an inner or full join no
    side is proven."""
    assert _shared_by(_joined_graph(grouped_side=grouped_side, how=how), "both") == set()


@pytest.mark.parametrize(("grouped_side", "how"), [("base", "left"), ("join", "right")])
def test_a_blocker_on_a_joins_probe_side_shares_the_join(grouped_side: str, how: str) -> None:
    assert _shared_by(_joined_graph(grouped_side=grouped_side, how=how), "both") == {"joined"}


def test_code_joining_its_one_input_as_a_lookup_does_not_inherit_its_blocker() -> None:
    """The node's single input may be the join's lookup side, read whole either way."""
    graph = PipelineGraph(
        nodes=[
            _node("src", NodeType.DATA_INPUT),
            _node("grouped", NodeType.POLARS, code="df = src.group_by('k').agg(pl.len())"),
            _node(
                "joined",
                NodeType.POLARS,
                code="df = pl.scan_parquet('quotes.parquet').join(grouped, on='k', how='left')",
            ),
            _node("a", NodeType.POLARS, code="df = joined.select('k')"),
            _node("b", NodeType.POLARS, code="df = joined.select(k2='k')"),
            _node("both", NodeType.POLARS, code="df = pl.concat([a, b], how='diagonal')"),
        ],
        edges=[
            _edge("src", "grouped"),
            _edge("grouped", "joined"),
            _edge("joined", "a"),
            _edge("joined", "b"),
            _edge("a", "both"),
            _edge("b", "both"),
        ],
    )

    assert _shared_by(graph, "both") == set()


_COUNTING_PREAMBLE = """
SEEN = []

def score(frame):
    SEEN.append(frame.height)
    return frame

def doubled(values):
    SEEN.append(len(values))
    return values * 2
"""


def _real_diamond(
    scratch: Path, shared_code: str, *, column: str = "x"
) -> tuple[WalkResult, list[int]]:
    """The executor's own builders run every node's declared code; SEEN counts the rows a
    Python function in *shared* is handed. Both branches read *column* of *shared*."""
    graph = PipelineGraph(
        nodes=[
            _source(scratch, "src", pl.DataFrame({"x": list(range(1_000))})),
            _node("shared", NodeType.POLARS, code=shared_code),
            _node("low", NodeType.POLARS, code=f"df = shared.select(v=pl.col('{column}'))"),
            _node(
                "high", NodeType.POLARS, code=f"df = shared.select(v=pl.col('{column}') + 1_000)"
            ),
            _node("both", NodeType.POLARS, code="df = pl.concat([low, high])"),
        ],
        edges=[
            _edge("src", "shared"),
            _edge("shared", "low"),
            _edge("shared", "high"),
            _edge("low", "both"),
            _edge("high", "both"),
        ],
        preamble=_COUNTING_PREAMBLE,
    )
    namespace = _compile_preamble(_COUNTING_PREAMBLE)
    namespace["SEEN"].clear()
    result = walk_graph(
        graph,
        _build_node_fn,
        policy=CollectPolicy.display(collect=["both"], row_limit=10, record_failures=True),
        target_node_id="both",
        preamble_ns=namespace,
    )
    assert result.errors == {}
    return result, list(namespace["SEEN"])


def test_a_limited_preview_computes_a_python_step_it_shares_once(haute_scratch: Path) -> None:
    result, seen = _real_diamond(haute_scratch, "df = src.map_batches(score)")

    assert sum(seen) == 1_000
    assert result.collected["both"].height == 10


def test_a_limited_preview_lets_its_limit_reach_an_elementwise_step(haute_scratch: Path) -> None:
    result, seen = _real_diamond(
        haute_scratch,
        "df = src.with_columns(y=pl.col('x').map_batches(doubled, return_dtype=pl.Int64, "
        "is_elementwise=True))",
        column="y",
    )

    # The function ran, on fewer rows than the source holds, and its values are shown.
    assert 0 < sum(seen) < 1_000
    assert "CACHE" not in result.frames["low"].explain(optimized=False)
    assert result.collected["both"]["v"].to_list() == [2 * x for x in range(10)]


def test_a_preview_collect_runs_without_polars_subplan_sharing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The walker decides what is shared, so a simple diamond of plain columns reaches
    the collect with no cache Polars would add, and its limit reaches the source."""
    import haute._graph_walker as walker_module

    handed: list[pl.QueryOptFlags | None] = []
    real_collect = walker_module.streaming_collect

    def recording(frame: pl.LazyFrame, **kwargs: Any) -> pl.DataFrame:
        handed.append(kwargs.get("optimizations"))
        return real_collect(frame, **kwargs)

    monkeypatch.setattr(walker_module, "streaming_collect", recording)
    result, reads = _diamond_walk("df = src.with_columns(y=pl.col('x') * 2)", row_limit=10)

    assert handed and all(flags is not None for flags in handed)
    plan = result.frames["both"].head(10).explain(optimizations=handed[-1])
    assert "CACHE" not in plan
