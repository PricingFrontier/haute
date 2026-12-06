"""Trace through a multi-frame (≥2-table) apiInput.

Multi-frame sources store ``dict[label, DataFrame]`` in ``eager_outputs``,
but the trace correlation assumed bare DataFrames and crashed with
``AttributeError: 'dict' object has no attribute 'columns'`` — surfaced to
the user as an opaque 500. The edge's ``sourceHandle`` names the frame each
child consumes (per ``_pick_source_frame``); the correlation walk must use
the same selection.

The selection is per-EDGE, not per (source, target) pair: a multi-frame
source can feed the SAME child through several edges, each consuming a
distinct frame (the canonical four-port apiInput → OUTPUT topology, or a
join of two data-levels straight off the input). Collapsing the edges to
one frame per pair correlates the source step against whichever frame's
edge happened to come last — silent-wrong lineage.
"""

from __future__ import annotations

import copy
import gc
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import polars as pl
import pytest
from fastapi.testclient import TestClient

from haute._input_providers import _cache_root
from haute._project_context import current_project
from haute._trace_correlation import _correlate_rows_posthoc
from haute._types import NodeType
from haute.executor import _preview_cache
from haute.trace import execute_trace
from tests._preview_targets import node_target
from tests._project import project_app, use_project
from tests.conftest import build_test_api_input_snapshots, head_frame_resolver, make_graph
from tests.test_output_nested_roundtrip import _FIXTURE, _api_input_config, _output_mapping


def _multi_frame_graph(api_config: dict[str, Any], code: str) -> dict[str, Any]:
    """A multi-frame apiInput feeding a transform via the ``policies`` frame."""
    return {
        "nodes": [
            {
                "id": "api",
                "data": {"label": "api", "nodeType": "apiInput", "config": api_config},
            },
            {
                "id": "t",
                "data": {"label": "t", "nodeType": "polars", "config": {"code": code}},
            },
        ],
        "edges": [
            {"id": "e1", "source": "api", "target": "t", "sourceHandle": "policies"},
        ],
    }


@pytest.fixture()
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Isolated tmp project with the nested data-model fixture + built cache."""
    use_project(tmp_path)
    original = current_project().root
    use_project(tmp_path)
    _preview_cache.clear()

    data_path = tmp_path / "data" / "data_model_example.json"
    data_path.parent.mkdir(parents=True, exist_ok=True)
    data_path.write_text(_FIXTURE.read_text())
    build_test_api_input_snapshots(data_path, _api_input_config(data_path))
    yield data_path
    use_project(original)
    _preview_cache.clear()


def test_edge_join_with_multi_frame_base_correlates_join_parent() -> None:
    node_map = {
        "base": SimpleNamespace(
            id="base",
            data=SimpleNamespace(nodeType=NodeType.API_INPUT, config={}),
        ),
        "join": SimpleNamespace(
            id="join",
            data=SimpleNamespace(nodeType=NodeType.POLARS, config={}),
        ),
        "edge": SimpleNamespace(
            id="edge",
            data=SimpleNamespace(
                nodeType=NodeType.EDGE_JOIN,
                config={
                    "how": "left",
                    "maintain_order": "left_right",
                    "on": ["policy_id"],
                    "suffix": "_right",
                },
            ),
        ),
    }
    eager_outputs = {
        "base": {
            "policies": pl.DataFrame({"policy_id": ["P1"], "territory": ["north"]}),
            "drivers": pl.DataFrame({"driver_id": ["D1"], "age": [42]}),
        },
        "join": pl.DataFrame({"policy_id": ["P1"], "territory": ["joined"], "rate": [1.2]}),
        "edge": pl.DataFrame(
            {
                "policy_id": ["P1"],
                "territory": ["north"],
                "territory_right": ["joined"],
                "rate": [1.2],
            }
        ),
    }

    edge_metadata: dict[tuple[str, str], list[tuple[str | None, str | None]]] = {
        ("base", "edge"): [("policies", "base")],
        ("join", "edge"): [(None, "join")],
    }
    rows = _correlate_rows_posthoc(
        eager_outputs,
        order=["base", "join", "edge"],
        parents_of={"edge": ["base", "join"]},
        target_node_id="edge",
        row_index=0,
        node_map=node_map,
        row_scope=head_frame_resolver(
            eager_outputs, {"edge": ["base", "join"]}, "edge", node_map, edge_metadata
        ),
        traced_column="rate",
    )

    assert rows["base"] == {"policy_id": "P1", "territory": "north"}
    assert rows["join"] == {
        "policy_id": "P1",
        "territory": "joined",
        "rate": 1.2,
    }


def test_edge_join_same_multi_frame_source_uses_physical_port_roles() -> None:
    """A single API source may feed both Edge Join ports through distinct frames."""
    node_map = {
        "api": SimpleNamespace(
            id="api",
            data=SimpleNamespace(nodeType=NodeType.API_INPUT, config={}),
        ),
        "edge": SimpleNamespace(
            id="edge",
            data=SimpleNamespace(
                nodeType=NodeType.EDGE_JOIN,
                config={
                    "how": "inner",
                    "maintain_order": "left_right",
                    "on": ["policy_id"],
                    "suffix": "_right",
                },
            ),
        ),
    }
    frames: dict[str, Any] = {
        "api": {
            "policies": pl.DataFrame({"policy_id": ["P1"], "premium": [100]}),
            "rates": pl.DataFrame({"policy_id": ["P1"], "premium": [999], "rate": [1.2]}),
        },
        "edge": pl.DataFrame(
            {"policy_id": ["P1"], "premium": [100], "premium_right": [999], "rate": [1.2]}
        ),
    }
    edge_metadata: dict[tuple[str, str], list[tuple[str | None, str | None]]] = {
        ("api", "edge"): [("policies", "base"), ("rates", "join")]
    }
    rows = _correlate_rows_posthoc(
        frames,
        order=["api", "edge"],
        parents_of={"edge": ["api"]},
        target_node_id="edge",
        row_index=0,
        node_map=node_map,
        row_scope=head_frame_resolver(frames, {"edge": ["api"]}, "edge", node_map, edge_metadata),
        traced_column="rate",
    )

    assert rows["api"] == {"policy_id": "P1", "premium": 999, "rate": 1.2}


@pytest.mark.parametrize("edge_order", [("policies", "rates"), ("rates", "policies")])
def test_row_scope_names_each_port_of_one_source_by_its_own_frame(
    edge_order: tuple[str, str],
) -> None:
    """Two ports of one source feed one program under different input names.

    Keying the input name by node pair gave both ports the name of whichever edge
    came last, so the ``rates`` port could be treated as the root input and
    matched on the policies ``x``.
    """
    from haute._trace_correlation import RowScopeResolver
    from haute._types import GraphEdge, GraphNode, NodeData
    from haute.trace import _trace_lineage_alignments

    code = "df = policies.join(rates, how='cross', maintain_order='left_right')"
    node_map = {
        "api": GraphNode(
            id="api", data=NodeData(label="api", nodeType=NodeType.API_INPUT, config={})
        ),
        "priced": GraphNode(
            id="priced",
            data=NodeData(label="priced", nodeType=NodeType.POLARS, config={"code": code}),
        ),
    }
    edges = [
        GraphEdge(id=f"e_{handle}", source="api", target="priced", sourceHandle=handle)
        for handle in edge_order
    ]
    alignments, input_names, child_input_names, _aliases = _trace_lineage_alignments(
        SimpleNamespace(relevant_edges=edges, node_map=node_map, submodels=None)
    )
    policies = pl.LazyFrame({"x": [1]})
    rates = pl.LazyFrame({"x": [2, 1], "premium": [7, 7]})
    priced = policies.join(rates, how="cross", maintain_order="left_right")
    plans = {"api": {"policies": policies, "rates": rates}, "priced": priced}
    edge_metadata = {("api", "priced"): [(handle, None) for handle in edge_order]}
    frames: dict[str, Any] = {"priced": priced.head(2).collect()}
    resolver = RowScopeResolver(
        node_map=node_map,
        prefixes={"priced": 2},
        alignments=alignments,
        edge_metadata=edge_metadata,
        input_names=input_names,
        child_input_names=child_input_names,
        plans=lambda: plans,
        frames=frames,
        head_resolved={"priced"},
    )

    rows = _correlate_rows_posthoc(
        frames,
        order=["api", "priced"],
        parents_of={"priced": ["api"]},
        target_node_id="priced",
        row_index=0,
        node_map=node_map,
        traced_column="premium",
        row_scope=resolver,
    )

    assert frames["priced"].row(0, named=True) == {"x": 1, "x_right": 2, "premium": 7}
    assert rows["api"] == {"x": 1}


def test_trace_through_multi_frame_source_succeeds(project: Path) -> None:
    """Tracing a node downstream of a multi-frame apiInput must correlate
    through the frame the edge's sourceHandle names — not crash."""
    graph = make_graph(
        _multi_frame_graph(
            _api_input_config(project),
            "df = policies.with_columns(pid2=pl.col('policy_id') * 2)",
        )
    )

    result = execute_trace(graph, row_index=0, target_node_id="t", column="pid2")

    steps = {s.node_id: s for s in result.steps}
    assert "t" in steps and "api" in steps
    t_row = steps["t"].output_values
    api_row = steps["api"].output_values
    # The api step's row comes from the policies frame and matches the
    # traced child row on the shared key.
    assert api_row.get("policy_id") == t_row.get("policy_id")
    assert t_row.get("pid2") == t_row.get("policy_id") * 2


def test_trace_target_on_multi_frame_source_is_clear_error(project: Path) -> None:
    """Tracing the bundle node itself cannot pick a frame — must be a clear
    ValueError, not an AttributeError crash."""
    graph = make_graph(
        _multi_frame_graph(
            _api_input_config(project),
            "df = policies.with_columns(pid2=pl.col('policy_id') * 2)",
        )
    )

    with pytest.raises(ValueError, match="multiple frames"):
        execute_trace(graph, row_index=0, target_node_id="api", column="policy_id")


def test_trace_route_multi_frame_not_opaque_500(project: Path) -> None:
    """The trace route must not map a multi-frame trace to an opaque 500."""
    app = project_app()

    client = TestClient(app)
    graph = _multi_frame_graph(
        _api_input_config(project),
        "df = policies.with_columns(pid2=pl.col('policy_id') * 2)",
    )

    resp = client.post(
        "/api/pipeline/trace",
        json={
            "seed_plan": [],
            "graph": graph,
            "row_index": 0,
            "target": node_target("t"),
            "column": "pid2",
        },
    )
    assert resp.status_code == 200, resp.text

    # Bundle-node target: a clear 4xx naming the problem, not a 500.
    resp = client.post(
        "/api/pipeline/trace",
        json={
            "seed_plan": [],
            "graph": graph,
            "row_index": 0,
            "target": node_target("api"),
            "column": "policy_id",
        },
    )
    assert resp.status_code == 400
    assert "frame" in resp.json()["detail"]


def _held_input_leases() -> list[str]:
    """The snapshot generations some reader in this process still leases."""
    root = Path(_cache_root())
    return sorted(str(marker.parent.relative_to(root)) for marker in root.rglob(".lease-*"))


@pytest.fixture()
def no_collection() -> Iterator[None]:
    """No cyclic garbage collection, so a lease the collector would free stays held."""
    gc.disable()
    try:
        yield
    finally:
        gc.enable()


def test_a_trace_releases_the_inputs_it_read_when_it_answers(
    project: Path, no_collection: None
) -> None:
    """A trace's walk is no stage of its execution, but what it reads is the execution's:
    each input's snapshot lease is released when the trace answers, whether it traced the
    row or refused, not when the garbage collector next runs."""
    client = TestClient(project_app())
    graph = _multi_frame_graph(
        _api_input_config(project),
        "df = policies.with_columns(pid2=pl.col('policy_id') * 2)",
    )

    def trace(target: str, column: str) -> int:
        return client.post(
            "/api/pipeline/trace",
            json={
                "seed_plan": [],
                "graph": graph,
                "row_index": 0,
                "target": node_target(target),
                "column": column,
            },
        ).status_code

    assert trace("t", "pid2") == 200
    assert _held_input_leases() == []
    assert trace("api", "policy_id") == 400
    assert _held_input_leases() == []


def test_a_trace_that_raises_holds_no_input_once_it_has_raised(
    project: Path, no_collection: None
) -> None:
    """The traceback a caller keeps holds the trace's frames, and with them its plans; the
    leases are the trace's execution's, released as it ends."""
    graph = make_graph(
        _multi_frame_graph(
            _api_input_config(project),
            "df = policies.with_columns(pid2=pl.col('policy_id') * 2)",
        )
    )

    with pytest.raises(ValueError, match="multiple frames") as refused:
        execute_trace(graph, row_index=0, target_node_id="api", column="policy_id")

    assert refused.value.__traceback__ is not None
    assert _held_input_leases() == []


# ---------------------------------------------------------------------------
# Per-edge frame selection: one source feeding one child via SEVERAL edges
# ---------------------------------------------------------------------------

_PORTS = ["policies", "drivers", "licenses", "vehicles"]


def _multi_edge_output_graph(api_config: dict[str, Any]) -> dict[str, Any]:
    """The canonical four-port apiInput → OUTPUT topology: four edges between
    the SAME (source, target) pair, each with a distinct ``sourceHandle``."""
    return {
        "nodes": [
            {
                "id": "api",
                "data": {
                    "label": "api",
                    "nodeType": NodeType.API_INPUT.value,
                    "config": api_config,
                },
            },
            {
                "id": "out",
                "data": {
                    "label": "out",
                    "nodeType": NodeType.OUTPUT.value,
                    "config": {"output_mapping": _output_mapping()},
                },
            },
        ],
        "edges": [
            {"id": f"e_{p}", "source": "api", "target": "out", "sourceHandle": p} for p in _PORTS
        ],
    }


def _same_source_join_graph(api_config: dict[str, Any]) -> dict[str, Any]:
    """One apiInput feeding a single polars node through TWO edges (drivers +
    vehicles) — a join of two data-levels straight off the input.

    Each edge's frame label is also its executable argument name, so the code
    joins ``drivers`` with ``vehicles`` on their shared ancestor key.
    """
    return {
        "nodes": [
            {
                "id": "api",
                "data": {
                    "label": "api",
                    "nodeType": NodeType.API_INPUT.value,
                    "config": api_config,
                },
            },
            {
                "id": "j",
                "data": {
                    "label": "j",
                    "nodeType": "polars",
                    "config": {"code": "df = drivers.join(vehicles, on='policy_id')"},
                },
            },
        ],
        "edges": [
            {"id": "e_d", "source": "api", "target": "j", "sourceHandle": "drivers"},
            {"id": "e_v", "source": "api", "target": "j", "sourceHandle": "vehicles"},
        ],
    }


def _aggregated_join_side_graph(api_config: dict[str, Any]) -> dict[str, Any]:
    """The policies frame is a join's base; the drivers frame, counted per policy, its join side."""
    return {
        "nodes": [
            {
                "id": "api",
                "data": {
                    "label": "api",
                    "nodeType": NodeType.API_INPUT.value,
                    "config": api_config,
                },
            },
            {
                "id": "counts",
                "data": {
                    "label": "counts",
                    "nodeType": "polars",
                    "config": {
                        "code": "df = drivers.group_by('policy_id').agg(pl.len().alias('drivers'))"
                    },
                },
            },
            {
                "id": "joined",
                "data": {
                    "label": "joined",
                    "nodeType": NodeType.EDGE_JOIN.value,
                    "config": {
                        "how": "left",
                        "maintain_order": "left_right",
                        "on": ["policy_id"],
                        "suffix": "_right",
                    },
                },
            },
        ],
        "edges": [
            {"id": "e_d", "source": "api", "target": "counts", "sourceHandle": "drivers"},
            {
                "id": "e_p",
                "source": "api",
                "target": "joined",
                "sourceHandle": "policies",
                "targetHandle": "base",
            },
            {"id": "e_c", "source": "counts", "target": "joined", "targetHandle": "join"},
        ],
    }


@pytest.mark.parametrize("policy_id", [1001, 1002], ids=["two_drivers", "one_driver"])
def test_a_source_row_is_given_only_to_the_child_reading_its_frame(
    project: Path, policy_id: int
) -> None:
    """The source's row is the policies row the join's base proves, whichever order
    the children are listed in; ``counts`` reads the drivers frame, so that row is
    not its input."""
    graph = make_graph(_aggregated_join_side_graph(_api_input_config(project)))

    result = execute_trace(
        graph, row_index=0, target_node_id="joined", row_values={"policy_id": policy_id}
    )

    steps = {step.node_id: step for step in result.steps}
    assert result.omissions == []
    assert steps["api"].output_values == {"policy_id": policy_id}
    assert steps["joined"].input_values["api.policy_id"] == policy_id
    assert steps["counts"].input_values == {}


def test_trace_multi_edge_output_correlates_source_to_root_frame(project: Path) -> None:
    """Four edges api→out: the source step must correlate against the frame
    that actually identifies the traced row (the root ``policies`` frame),
    not whichever edge's sourceHandle happened to come last in the edge list.
    """
    graph = make_graph(_multi_edge_output_graph(_api_input_config(project)))

    result = execute_trace(graph, row_index=0, target_node_id="out", column="policy_id")

    steps = {s.node_id: s for s in result.steps}
    assert "api" in steps, f"api step missing — source frame unresolved: {result.steps}"
    out_row = steps["out"].output_values
    api_row = steps["api"].output_values
    # The policies frame carries exactly one column; its row for this
    # document is the correct lineage row.
    assert api_row == {"policy_id": out_row["policy_id"]}


def test_trace_same_source_join_resolves_frame_per_traced_column(project: Path) -> None:
    """Two edges api→j consuming distinct frames: tracing a drivers-frame
    column must correlate the source step to the drivers row that fed the
    child row; tracing a vehicles-frame column to the vehicles row."""
    graph = make_graph(_same_source_join_graph(_api_input_config(project)))

    result_d = execute_trace(graph, row_index=0, target_node_id="j", column="age_band")
    steps_d = {s.node_id: s for s in result_d.steps}
    assert "api" in steps_d, f"api step missing when tracing age_band: {result_d.steps}"
    j_row = steps_d["j"].output_values
    api_row = steps_d["api"].output_values
    assert set(api_row) == {"policy_id", "driver_id", "main", "age_band"}
    assert api_row["policy_id"] == j_row["policy_id"]
    assert api_row["driver_id"] == j_row["driver_id"]
    assert api_row["age_band"] == j_row["age_band"]

    result_v = execute_trace(graph, row_index=0, target_node_id="j", column="engine_size")
    steps_v = {s.node_id: s for s in result_v.steps}
    assert "api" in steps_v, f"api step missing when tracing engine_size: {result_v.steps}"
    j_row_v = steps_v["j"].output_values
    api_row_v = steps_v["api"].output_values
    assert set(api_row_v) == {"policy_id", "vehicle_id", "engine_size", "class_of_use"}
    assert api_row_v["policy_id"] == j_row_v["policy_id"]
    assert api_row_v["vehicle_id"] == j_row_v["vehicle_id"]
    assert api_row_v["engine_size"] == j_row_v["engine_size"]


# ---------------------------------------------------------------------------
# Enrichment: bundle-aware row counts and per-edge dtype scoping
# ---------------------------------------------------------------------------


def test_banding_factor_dtypes_scoped_to_consumed_frame(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A banding node fed by ONE frame of a multi-frame source must resolve
    factor dtypes from that frame only — not a dict-iteration-order merge of
    every emitted frame, where a column name recurring across frames with a
    different dtype wins by table order and drives the Float32-faithful
    interval re-match in the wrong numeric domain."""
    # Rebuild the cache with the drivers frame's copy of the ancestor key
    # declared float — the policies frame keeps it int, and policies comes
    # FIRST in table (and so dict-iteration) order.
    config = copy.deepcopy(_api_input_config(project))
    drivers_table = next(t for t in config["tables"] if t["label"] == "drivers")
    next(c for c in drivers_table["columns"] if c["name"] == "policy_id")["type"] = "float"
    build_test_api_input_snapshots(project, config)
    _preview_cache.clear()

    graph = make_graph(
        {
            "nodes": [
                {
                    "id": "api",
                    "data": {
                        "label": "api",
                        "nodeType": NodeType.API_INPUT.value,
                        "config": config,
                    },
                },
                {
                    "id": "band",
                    "data": {"label": "band", "nodeType": "banding", "config": {"factors": []}},
                },
            ],
            "edges": [
                {"id": "e1", "source": "api", "target": "band", "sourceHandle": "drivers"},
            ],
        }
    )

    captured: dict[str, Any] = {}

    def _spy_enrich_banding(*args: Any, **kwargs: Any) -> None:
        captured["factor_input_dtypes"] = kwargs.get("factor_input_dtypes")
        return None

    import haute._trace_enrichment as trace_enrichment

    monkeypatch.setattr(trace_enrichment, "enrich_banding", _spy_enrich_banding)

    execute_trace(graph, row_index=0, target_node_id="band")

    dtypes = captured["factor_input_dtypes"]
    assert dtypes is not None
    # Scoped to the drivers frame the edge consumes — no columns leaked in
    # from the other three frames.
    assert set(dtypes) == {"policy_id", "driver_id", "main", "age_band"}
    # And the shared ancestor key resolves in the CONSUMED frame's dtype.
    assert dtypes["policy_id"] == pl.Float64


def test_rating_factor_dtypes_scoped_to_consumed_frame(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rating enrichment uses the same consumed-frame dtype scoping."""
    config = copy.deepcopy(_api_input_config(project))
    drivers_table = next(t for t in config["tables"] if t["label"] == "drivers")
    next(c for c in drivers_table["columns"] if c["name"] == "policy_id")["type"] = "float"
    build_test_api_input_snapshots(project, config)
    _preview_cache.clear()

    graph = make_graph(
        {
            "nodes": [
                {
                    "id": "api",
                    "data": {
                        "label": "api",
                        "nodeType": NodeType.API_INPUT.value,
                        "config": config,
                    },
                },
                {
                    "id": "rating",
                    "data": {
                        "label": "rating",
                        "nodeType": NodeType.RATING_STEP.value,
                        "config": {"tables": []},
                    },
                },
            ],
            "edges": [
                {
                    "id": "e1",
                    "source": "api",
                    "target": "rating",
                    "sourceHandle": "drivers",
                },
            ],
        }
    )

    captured: dict[str, Any] = {}

    def _spy_enrich_rating_step(*args: Any, **kwargs: Any) -> None:
        captured["factor_input_dtypes"] = kwargs.get("factor_input_dtypes")
        return None

    import haute._trace_enrichment as trace_enrichment

    monkeypatch.setattr(trace_enrichment, "enrich_rating_step", _spy_enrich_rating_step)

    execute_trace(graph, row_index=0, target_node_id="rating")

    dtypes = captured["factor_input_dtypes"]
    assert dtypes is not None
    assert set(dtypes) == {"policy_id", "driver_id", "main", "age_band"}
    assert dtypes["policy_id"] == pl.Float64
