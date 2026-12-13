"""Tests for haute.pipeline - Pipeline and Node classes."""

from __future__ import annotations

import inspect

import polars as pl
import pytest

from haute._model_scorer import _scenario_ctx
from haute._node_specs import NO_REQUEST_INPUT
from haute._topo import CycleError
from haute._types import NodeType
from haute.errors import ExecutionError
from haute.pipeline import Node, NodeRegistry, Pipeline, Submodel

# ---------------------------------------------------------------------------
# Node
# ---------------------------------------------------------------------------


class TestNode:
    def test_source_node_call(self):
        def src() -> pl.DataFrame:
            return pl.DataFrame({"x": [1]})

        n = Node(name="src", description="", fn=src, is_source=True)
        assert n.n_inputs == 0
        df = n()
        assert df["x"].to_list() == [1]

    def test_transform_node_call(self):
        def t(df: pl.DataFrame) -> pl.DataFrame:
            return df.with_columns(y=pl.col("x") + 1)

        n = Node(name="t", description="", fn=t, is_source=False)
        assert n.n_inputs == 1
        df = n(pl.DataFrame({"x": [10]}))
        assert df["y"].to_list() == [11]

    def test_multi_input_node(self):
        def join(a: pl.DataFrame, b: pl.DataFrame) -> pl.DataFrame:
            return pl.concat([a, b], how="horizontal")

        n = Node(name="join", description="", fn=join, is_source=False)
        assert n.n_inputs == 2
        df = n(pl.DataFrame({"x": [1]}), pl.DataFrame({"y": [2]}))
        assert set(df.columns) == {"x", "y"}

    def test_keyword_only_defaults_do_not_require_edges(self):
        def t(df: pl.DataFrame, *, factor: int = 2) -> pl.DataFrame:
            return df.with_columns(y=pl.col("x") * factor)

        n = Node(name="t", description="", fn=t, is_source=False)
        assert n.n_inputs == 1
        df = n(pl.DataFrame({"x": [10]}))
        assert df["y"].to_list() == [20]

    def test_optional_positional_inputs_can_use_defaults(self):
        def t(df: pl.DataFrame, factor: int = 2) -> pl.DataFrame:
            return df.with_columns(y=pl.col("x") * factor)

        n = Node(name="t", description="", fn=t, is_source=False)
        assert n.n_inputs == 1
        df = n(pl.DataFrame({"x": [10]}))
        assert df["y"].to_list() == [20]

    def test_transform_no_input_raises(self):
        n = Node(name="t", description="", fn=lambda df: df, is_source=False)
        with pytest.raises(ValueError, match="expects.*input.*received none"):
            n()


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------


class TestPipeline:
    def _simple_pipeline(self) -> Pipeline:
        p = Pipeline("test", description="test pipeline")

        @p.data_input
        def source() -> pl.DataFrame:
            return pl.DataFrame({"x": [1, 2, 3]})

        @p.polars
        def transform(source: pl.DataFrame) -> pl.DataFrame:
            return source.with_columns(y=pl.col("x") * 2)

        p.connect("source", "transform")
        return p

    def test_run(self):
        p = self._simple_pipeline()
        result = p.run(source="batch")
        assert "y" in result.columns
        assert result["y"].to_list() == [2, 4, 6]

    def test_score(self):
        p = Pipeline("scored")

        @p.api_input
        def quote_input() -> pl.DataFrame:
            return pl.DataFrame({"x": [1, 2, 3]})

        @p.polars
        def transform(quote_input: pl.DataFrame) -> pl.DataFrame:
            return quote_input.with_columns(y=pl.col("x") * 2)

        p.connect("quote_input", "transform")
        result = p.score(pl.DataFrame({"x": [10, 20]}))
        assert result["y"].to_list() == [20, 40]

    def test_nodes_property(self):
        p = self._simple_pipeline()
        assert len(p.nodes) == 2
        assert p.nodes[0].name == "source"

    def test_edges_property(self):
        p = self._simple_pipeline()
        assert p.edges == [("source", "transform")]

    def test_connect_source_port_appears_as_source_handle(self):
        p = Pipeline("ports")

        @p.data_input
        def source() -> pl.DataFrame:
            return pl.DataFrame({"x": [1]})

        @p.polars
        def transform(source: pl.DataFrame) -> pl.DataFrame:
            return source

        p.connect("source", "transform", source_port="policies")
        g = p.to_graph()
        assert len(g["edges"]) == 1
        assert g["edges"][0]["sourceHandle"] == "policies"

    def test_connect_without_source_port_uses_null_source_handle(self):
        p = self._simple_pipeline()
        g = p.to_graph()
        assert g["edges"][0]["sourceHandle"] is None

    def test_connect_target_port_appears_as_target_handle(self):
        p = self._simple_pipeline()
        p.connect("source", "transform", target_port="base")
        g = p.to_graph()
        assert g["edges"][-1]["targetHandle"] == "base"

    def test_connect_source_port_makes_same_pair_edge_ids_distinct(self):
        p = self._simple_pipeline()
        p.connect("source", "transform", source_port="policies")
        p.connect("source", "transform", source_port="drivers")
        g = p.to_graph()
        edge_ids = [edge["id"] for edge in g["edges"]]
        assert len(edge_ids) == len(set(edge_ids))

    def test_connect_target_port_makes_same_pair_edge_ids_distinct(self):
        p = self._simple_pipeline()
        p.connect("source", "transform", target_port="base")
        p.connect("source", "transform", target_port="join")
        g = p.to_graph()
        edge_ids = [edge["id"] for edge in g["edges"]]
        assert len(edge_ids) == len(set(edge_ids))

    def test_connect_empty_source_port_raises(self):
        p = self._simple_pipeline()
        with pytest.raises(ValueError, match="source_port must be a non-empty string"):
            p.connect("source", "transform", source_port="")

    def test_connect_non_string_source_port_raises(self):
        p = self._simple_pipeline()
        with pytest.raises(TypeError, match="source_port must be a non-empty string"):
            p.connect("source", "transform", source_port=123)  # type: ignore[arg-type]

    def test_connect_empty_target_port_raises(self):
        p = self._simple_pipeline()
        with pytest.raises(ValueError, match="target_port must be a non-empty string"):
            p.connect("source", "transform", target_port="")

    def test_connect_non_string_target_port_raises(self):
        p = self._simple_pipeline()
        with pytest.raises(TypeError, match="target_port must be a non-empty string"):
            p.connect("source", "transform", target_port=123)  # type: ignore[arg-type]

    def test_connect_chaining(self):
        p = Pipeline("chain")

        @p.data_input
        def a() -> pl.DataFrame:
            return pl.DataFrame({"x": [1]})

        @p.polars
        def b(a: pl.DataFrame) -> pl.DataFrame:
            return a

        @p.polars
        def c(b: pl.DataFrame) -> pl.DataFrame:
            return b

        p.connect("a", "b").connect("b", "c")
        assert len(p.edges) == 2

    def test_node_decorator_with_config(self):
        p = Pipeline("cfg")

        @p.data_input(path="data.parquet")
        def read_data() -> pl.DataFrame:
            return pl.DataFrame({"x": [1]})

        assert p.nodes[0].config == {"path": "data.parquet", "_node_type": NodeType.DATA_INPUT}
        assert p.nodes[0].is_source is True

    def test_explore_decorator_registers_analysis_sink_node(self):
        p = Pipeline("explore")

        @p.explore
        def inspect(df: pl.DataFrame) -> pl.DataFrame:
            return df

        assert p.nodes[0].config == {"_node_type": NodeType.EXPLORE}
        assert p.nodes[0].is_source is False

    def test_empty_pipeline_raises(self):
        p = Pipeline("empty")
        with pytest.raises(ValueError, match="no nodes"):
            p.run(source="batch")

    def test_topo_order_delegates_to_graph_utils(self):
        p = Pipeline("topo")

        @p.data_input
        def a() -> pl.DataFrame:
            return pl.DataFrame({"x": [1]})

        @p.polars
        def b(a: pl.DataFrame) -> pl.DataFrame:
            return a

        p.connect("a", "b")
        order = p._topo_order()
        assert [n.name for n in order] == ["a", "b"]

    def test_no_edges_falls_back_to_registration_order(self):
        p = Pipeline("no_edges")

        @p.data_input
        def first() -> pl.DataFrame:
            return pl.DataFrame({"x": [1]})

        @p.polars
        def second(df: pl.DataFrame) -> pl.DataFrame:
            return df

        order = p._topo_order()
        assert [n.name for n in order] == ["first", "second"]

    def test_topo_order_cycle_raises(self):
        """Cycle detection should raise CycleError."""
        p = Pipeline("cycle")

        @p.data_input
        def a() -> pl.DataFrame:
            return pl.DataFrame({"x": [1]})

        @p.polars
        def b(a: pl.DataFrame) -> pl.DataFrame:
            return a

        p.connect("a", "b").connect("b", "a")
        with pytest.raises(CycleError, match="Cycle detected"):
            p._topo_order()

    def test_run_no_edges_raises(self):
        """Without explicit edges, run() raises rather than silently chaining."""
        p = Pipeline("implicit")

        @p.data_input
        def source() -> pl.DataFrame:
            return pl.DataFrame({"x": [1, 2]})

        @p.polars
        def transform(df: pl.DataFrame) -> pl.DataFrame:
            return df.with_columns(y=pl.col("x") * 3)

        # No connect() calls — must raise, not silently use wrong data
        with pytest.raises(ExecutionError, match="parameter 'df' names no input"):
            p.run(source="batch")

    def test_score_no_edges_raises(self):
        """score() without edges raises rather than silently chaining."""
        p = Pipeline("score_implicit")

        @p.data_input
        def source() -> pl.DataFrame:
            return pl.DataFrame({"x": [0]})

        @p.polars
        def transform(df: pl.DataFrame) -> pl.DataFrame:
            return df.with_columns(y=pl.col("x") + 100)

        custom = pl.DataFrame({"x": [5]})
        with pytest.raises(ExecutionError, match="parameter 'df' names no input"):
            p.score(custom)

    def test_to_graph_with_explicit_edges(self):
        p = self._simple_pipeline()
        g = p.to_graph()
        assert len(g["nodes"]) == 2
        assert len(g["edges"]) == 1
        assert g["edges"][0]["source"] == "source"
        assert g["edges"][0]["target"] == "transform"
        # Verify node types
        node_map = {n["id"]: n for n in g["nodes"]}
        assert node_map["source"]["data"]["nodeType"] == "dataInput"
        assert node_map["transform"]["data"]["nodeType"] == "polars"

    def test_to_graph_does_not_invent_edges(self):
        """Without explicit edges, to_graph() reports exactly zero edges.

        Regression for the registration-order chain invention: the canvas
        showed a fabricated a→b→c flow that run() itself would refuse to
        execute (unwired transforms fail loudly), so visualization and
        execution disagreed.
        """
        p = Pipeline("chain")

        @p.data_input
        def a() -> pl.DataFrame:
            return pl.DataFrame()

        @p.polars
        def b(df: pl.DataFrame) -> pl.DataFrame:
            return df

        @p.polars
        def c(df: pl.DataFrame) -> pl.DataFrame:
            return df

        g = p.to_graph()
        assert g["edges"] == []

    def test_run_sets_scenario_ctx_to_its_source(self):
        """Pipeline.run(source=...) sets _scenario_ctx to that source during execution."""
        captured: list[str] = []
        p = Pipeline("ctx_batch")

        @p.data_input
        def source() -> pl.DataFrame:
            captured.append(_scenario_ctx.get())
            return pl.DataFrame({"x": [1]})

        @p.polars
        def transform(source: pl.DataFrame) -> pl.DataFrame:
            captured.append(_scenario_ctx.get())
            return source

        p.connect("source", "transform")
        p.run(source="batch")
        assert captured == ["batch", "batch"]
        # Context must be reset after run() completes
        assert _scenario_ctx.get() == "batch"  # default

    def test_score_sets_scenario_ctx_to_live(self):
        """Pipeline.score() must set _scenario_ctx to 'live' during execution.

        Note: score() seeds the Quote Input directly with the input df —
        its function is NOT called — so we capture from transforms only.
        """
        captured: list[str] = []
        p = Pipeline("ctx_live")

        @p.api_input
        def quote_input() -> pl.DataFrame:
            return pl.DataFrame({"x": [1]})

        @p.polars
        def transform(quote_input: pl.DataFrame) -> pl.DataFrame:
            captured.append(_scenario_ctx.get())
            return quote_input

        p.connect("quote_input", "transform")
        p.score(pl.DataFrame({"x": [5]}))
        assert captured == ["live"]
        # Context must be reset after score() completes
        assert _scenario_ctx.get() == "batch"  # default

    def test_scenario_ctx_reset_on_error(self):
        """_scenario_ctx must be reset even if a node raises."""
        p = Pipeline("ctx_err")

        @p.data_input
        def source() -> pl.DataFrame:
            return pl.DataFrame({"x": [1]})

        @p.polars
        def boom(source: pl.DataFrame) -> pl.DataFrame:
            raise RuntimeError("kaboom")

        p.connect("source", "boom")
        with pytest.raises(RuntimeError, match="kaboom"):
            p.run(source="batch")
        assert _scenario_ctx.get() == "batch"  # reset despite error

    def test_run_raises_a_typed_rating_error_from_a_lazy_output(self):
        from haute._rating import _combine_rating_columns
        from haute.errors import RatingExtremaUndefinedError

        p = Pipeline("rating_extrema")

        @p.data_input
        def source() -> pl.DataFrame:
            return pl.DataFrame({"a": [1.0, None], "b": [2.0, None]})

        @p.polars
        def rated(source: pl.DataFrame) -> pl.LazyFrame:
            # Row 2 has no value to take the minimum of: the guard raises while collecting.
            return _combine_rating_columns(source.lazy(), ["a", "b"], "min", "lowest")

        p.connect("source", "rated")
        with pytest.raises(RatingExtremaUndefinedError):
            p.run(source="batch")
        assert _scenario_ctx.get() == "batch"

    @pytest.mark.parametrize(("method", "expected"), [("run", "batch"), ("score", "live")])
    def test_lazy_output_is_collected_inside_the_scenario_context(self, method, expected):
        p = Pipeline(f"lazy_{method}")

        @p.api_input
        def quote_input() -> pl.DataFrame:
            return pl.DataFrame({"x": [1]})

        @p.polars
        def tagged(quote_input: pl.DataFrame) -> pl.LazyFrame:
            return quote_input.lazy().map_batches(
                lambda frame: frame.with_columns(pl.lit(_scenario_ctx.get()).alias("ctx")),
                schema={"x": pl.Int64, "ctx": pl.String},
            )

        p.connect("quote_input", "tagged")
        runner = getattr(p, method)
        result = runner(source="batch") if method == "run" else runner(pl.DataFrame({"x": [1]}))

        assert isinstance(result, pl.DataFrame)
        assert result["ctx"].to_list() == [expected]

    def test_to_graph_positions_spaced(self):
        """Nodes should be positioned with x_spacing."""
        p = Pipeline("pos")

        @p.data_input
        def a() -> pl.DataFrame:
            return pl.DataFrame()

        @p.polars
        def b(df: pl.DataFrame) -> pl.DataFrame:
            return df

        g = p.to_graph()
        assert g["nodes"][0]["position"]["x"] == 0
        assert g["nodes"][1]["position"]["x"] > g["nodes"][0]["position"]["x"]


# ---------------------------------------------------------------------------
# Standalone port-aware execution
# ---------------------------------------------------------------------------


class TestPipelinePortAwareExecution:
    @staticmethod
    def _one_port_score_pipeline() -> Pipeline:
        p = Pipeline("one_port_score")

        @p.api_input
        def quote_input() -> dict[str, pl.DataFrame]:
            raise AssertionError("score() must seed the apiInput source")

        @p.polars
        def consume(quotes: pl.DataFrame) -> pl.DataFrame:
            return quotes

        p.connect("quote_input", "consume", source_port="quotes")
        return p

    @staticmethod
    def _two_port_score_pipeline() -> Pipeline:
        p = Pipeline("two_port_score")

        @p.api_input
        def quote_input() -> dict[str, pl.DataFrame]:
            raise AssertionError("score() must seed the apiInput source")

        @p.polars
        def combine(quotes: pl.DataFrame, drivers: pl.DataFrame) -> pl.DataFrame:
            # Each port's own frame, lazy, as every way of running gives a node its inputs.
            if not isinstance(quotes, pl.LazyFrame) or not isinstance(drivers, pl.LazyFrame):
                return pl.DataFrame({"quote_id": [-1], "driver_id": [-1]})
            return pl.concat([quotes, drivers], how="horizontal")

        p.connect("quote_input", "combine", source_port="quotes")
        p.connect("quote_input", "combine", source_port="drivers")
        return p

    def test_run_selects_the_frame_from_a_one_frame_api_input_dict(self):
        p = Pipeline("one_frame_run")
        expected = pl.DataFrame({"quote_id": [17]})

        @p.api_input
        def quote_input() -> dict[str, pl.DataFrame]:
            return {"quotes": expected}

        @p.polars
        def consume(quotes: pl.DataFrame) -> pl.DataFrame:
            return quotes

        p.connect("quote_input", "consume", source_port="quotes")

        result = p.run(source="batch")
        assert isinstance(result, pl.DataFrame)
        assert result.to_dict(as_series=False) == {"quote_id": [17]}

    def test_run_selects_each_named_frame_from_a_many_frame_api_input_dict(self):
        p = Pipeline("many_frame_run")

        @p.api_input
        def quote_input() -> dict[str, pl.DataFrame]:
            return {
                "quotes": pl.DataFrame({"quote_id": [17]}),
                "drivers": pl.DataFrame({"driver_id": [31]}),
            }

        @p.polars
        def combine(quotes: pl.DataFrame, drivers: pl.DataFrame) -> pl.DataFrame:
            # Each port's own frame, lazy, as every way of running gives a node its inputs.
            if not isinstance(quotes, pl.LazyFrame) or not isinstance(drivers, pl.LazyFrame):
                return pl.DataFrame({"quote_id": [-1], "driver_id": [-1]})
            return pl.concat([quotes, drivers], how="horizontal")

        p.connect("quote_input", "combine", source_port="quotes")
        p.connect("quote_input", "combine", source_port="drivers")

        assert p.run(source="batch").to_dict(as_series=False) == {
            "quote_id": [17],
            "driver_id": [31],
        }

    def test_score_accepts_a_bare_frame_for_a_source_only_pipeline(self):
        p = Pipeline("source_only_score")

        @p.api_input
        def quote_input() -> pl.DataFrame:
            raise AssertionError("score() must seed the apiInput source")

        seed = pl.DataFrame({"quote_id": [17]})
        assert p.score(seed).to_dict(as_series=False) == {"quote_id": [17]}

    def test_score_accepts_a_bare_frame_for_exactly_one_connected_port(self):
        p = self._one_port_score_pipeline()
        seed = pl.DataFrame({"quote_id": [17]})

        assert p.score(seed).to_dict(as_series=False) == {"quote_id": [17]}

    def test_score_treats_an_unnamed_edge_as_the_whole_output_channel(self):
        p = Pipeline("unnamed_port_score")

        @p.api_input
        def quote_input() -> pl.DataFrame:
            raise AssertionError("score() must seed the apiInput source")

        @p.polars
        def consume(quote_input: pl.DataFrame) -> pl.DataFrame:
            return quote_input

        p.connect("quote_input", "consume")
        seed = pl.DataFrame({"quote_id": [17]})

        assert p.score(seed).to_dict(as_series=False) == {"quote_id": [17]}
        with pytest.raises(ExecutionError, match="no connected ports"):
            p.score({"quotes": seed})

    def test_score_rejects_a_bare_frame_for_multiple_connected_ports(self):
        p = self._two_port_score_pipeline()

        with pytest.raises(ExecutionError) as exc_info:
            p.score(pl.DataFrame({"quote_id": [17], "driver_id": [31]}))

        message = str(exc_info.value)
        assert "quotes" in message
        assert "drivers" in message

    def test_score_accepts_an_exact_one_key_dict_for_one_connected_port(self):
        p = self._one_port_score_pipeline()

        result = p.score({"quotes": pl.DataFrame({"quote_id": [17]})})

        assert isinstance(result, pl.DataFrame)
        assert result.to_dict(as_series=False) == {"quote_id": [17]}

    def test_score_accepts_an_exact_dict_for_multiple_connected_ports(self):
        p = self._two_port_score_pipeline()

        result = p.score(
            {
                "quotes": pl.DataFrame({"quote_id": [17]}),
                "drivers": pl.DataFrame({"driver_id": [31]}),
            }
        )

        assert result.to_dict(as_series=False) == {
            "quote_id": [17],
            "driver_id": [31],
        }

    def test_score_reports_missing_and_unknown_ports_from_the_same_dict(self):
        p = self._two_port_score_pipeline()

        with pytest.raises(ExecutionError) as exc_info:
            p.score(
                {
                    "quotes": pl.DataFrame({"quote_id": [17]}),
                    "rogue": pl.DataFrame({"other_id": [99]}),
                }
            )

        message = str(exc_info.value)
        assert "missing" in message.lower()
        assert "drivers" in message
        assert "unknown" in message.lower()
        assert "rogue" in message

    def test_score_rejects_a_dict_with_an_unknown_extra_port(self):
        p = self._one_port_score_pipeline()

        with pytest.raises(ExecutionError) as exc_info:
            p.score(
                {
                    "quotes": pl.DataFrame({"quote_id": [17]}),
                    "drivers": pl.DataFrame({"driver_id": [31]}),
                }
            )

        message = str(exc_info.value)
        assert "unknown" in message.lower()
        assert "drivers" in message

    @pytest.mark.parametrize(
        "seed, unknown_port",
        [
            ({}, None),
            ({"quotes": pl.DataFrame({"quote_id": [17]})}, "quotes"),
        ],
        ids=["empty-dict", "non-empty-dict"],
    )
    def test_score_rejects_any_dict_for_a_source_with_zero_connected_ports(
        self,
        seed: dict[str, pl.DataFrame],
        unknown_port: str | None,
    ):
        p = Pipeline("source_only_dict_score")

        @p.api_input
        def quote_input() -> pl.DataFrame:
            raise AssertionError("score() must seed the apiInput source")

        with pytest.raises(ExecutionError) as exc_info:
            p.score(seed)

        message = str(exc_info.value)
        assert "port" in message.lower()
        if unknown_port is not None:
            assert unknown_port in message


# ---------------------------------------------------------------------------
# Node edge cases
# ---------------------------------------------------------------------------


class TestNodeProperties:
    def test_no_keyword_marks_a_node_as_the_live_input(self):
        """A node is the live input by its type alone: `api_input=True` on another type
        marks nothing."""
        n = Node(
            name="inp",
            description="",
            fn=lambda: None,
            is_source=True,
            config={"_node_type": NodeType.DATA_INPUT, "api_input": True},
        )
        assert n.is_deploy_input is False

    def test_is_deploy_input_false_by_default(self):
        n = Node(name="inp", description="", fn=lambda: None, is_source=True)
        assert n.is_deploy_input is False

    def test_is_live_switch_true(self):
        n = Node(
            name="sw",
            description="",
            fn=lambda: None,
            is_source=False,
            config={"live_switch": True},
        )
        assert n.is_live_switch is True

    def test_is_live_switch_false_by_default(self):
        n = Node(name="sw", description="", fn=lambda: None, is_source=False)
        assert n.is_live_switch is False

    def test_multi_input_node_insufficient_dataframes_raises(self):
        def join(a: pl.DataFrame, b: pl.DataFrame) -> pl.DataFrame:
            return pl.concat([a, b], how="horizontal")

        n = Node(name="join", description="", fn=join, is_source=False)
        with pytest.raises(Exception):  # noqa: PT011 - intentionally broad: testing arity mismatch raises, not specific type
            n(pl.DataFrame({"x": [1]}))


# ---------------------------------------------------------------------------
# NodeRegistry decorator aliases
# ---------------------------------------------------------------------------


class TestDecoratorAliases:
    def test_api_input(self):
        reg = NodeRegistry("test")

        @reg.api_input
        def quote_input() -> pl.DataFrame:
            return pl.DataFrame()

        assert reg.nodes[0].config["_node_type"] == NodeType.API_INPUT

    def test_banding(self):
        reg = NodeRegistry("test")

        @reg.banding
        def band(df: pl.DataFrame) -> pl.DataFrame:
            return df

        assert reg.nodes[0].config["_node_type"] == NodeType.BANDING

    def test_rating_step(self):
        reg = NodeRegistry("test")

        @reg.rating_step
        def rate(df: pl.DataFrame) -> pl.DataFrame:
            return df

        assert reg.nodes[0].config["_node_type"] == NodeType.RATING_STEP

    def test_data_input(self):
        reg = NodeRegistry("test")

        @reg.data_input
        def source() -> pl.DataFrame:
            return pl.DataFrame()

        assert reg.nodes[0].config["_node_type"] == NodeType.DATA_INPUT

    def test_data_output(self):
        reg = NodeRegistry("test")

        @reg.data_output
        def output(df: pl.DataFrame) -> pl.DataFrame:
            return df

        assert reg.nodes[0].config["_node_type"] == NodeType.DATA_OUTPUT

    def test_external_file(self):
        reg = NodeRegistry("test")

        @reg.external_file
        def ext() -> pl.DataFrame:
            return pl.DataFrame()

        assert reg.nodes[0].config["_node_type"] == NodeType.EXTERNAL_FILE

    def test_live_switch(self):
        reg = NodeRegistry("test")

        @reg.live_switch
        def sw(df: pl.DataFrame) -> pl.DataFrame:
            return df

        assert reg.nodes[0].config["_node_type"] == NodeType.LIVE_SWITCH

    def test_model_score(self):
        reg = NodeRegistry("test")

        @reg.model_score
        def score(df: pl.DataFrame) -> pl.DataFrame:
            return df

        assert reg.nodes[0].config["_node_type"] == NodeType.MODEL_SCORE

    def test_constant(self):
        reg = NodeRegistry("test")

        @reg.constant
        def c() -> pl.DataFrame:
            return pl.DataFrame()

        assert reg.nodes[0].config["_node_type"] == NodeType.CONSTANT

    def test_scenario_expander(self):
        reg = NodeRegistry("test")

        @reg.scenario_expander
        def expand(df: pl.DataFrame) -> pl.DataFrame:
            return df

        assert reg.nodes[0].config["_node_type"] == NodeType.SCENARIO_EXPANDER

    def test_modelling(self):
        reg = NodeRegistry("test")

        @reg.modelling
        def train(df: pl.DataFrame) -> pl.DataFrame:
            return df

        assert reg.nodes[0].config["_node_type"] == NodeType.MODELLING

    def test_optimiser(self):
        reg = NodeRegistry("test")

        @reg.optimiser
        def opt(df: pl.DataFrame) -> pl.DataFrame:
            return df

        assert reg.nodes[0].config["_node_type"] == NodeType.OPTIMISER

    def test_optimiser_apply(self):
        reg = NodeRegistry("test")

        @reg.optimiser_apply
        def opt_apply(df: pl.DataFrame) -> pl.DataFrame:
            return df

        assert reg.nodes[0].config["_node_type"] == NodeType.OPTIMISER_APPLY


# ---------------------------------------------------------------------------
# Pipeline edge cases
# ---------------------------------------------------------------------------


class TestPipelineEdgeCases:
    def test_disconnected_graph_raises(self):
        p = Pipeline("disc")

        @p.data_input
        def a() -> pl.DataFrame:
            return pl.DataFrame({"x": [1]})

        @p.polars
        def b(a: pl.DataFrame) -> pl.DataFrame:
            return a

        @p.polars
        def c(df: pl.DataFrame) -> pl.DataFrame:
            return df

        p.connect("a", "b")
        with pytest.raises(ExecutionError, match="parameter 'df' names no input"):
            p.run(source="batch")

    def test_self_loop_detected(self):
        p = Pipeline("loop")

        @p.data_input
        def a() -> pl.DataFrame:
            return pl.DataFrame({"x": [1]})

        @p.polars
        def b(df: pl.DataFrame) -> pl.DataFrame:
            return df

        p.connect("a", "b").connect("b", "b")
        with pytest.raises(CycleError):
            p._topo_order()

    def test_diamond_dependency(self):
        p = Pipeline("diamond")

        @p.data_input
        def a() -> pl.DataFrame:
            return pl.DataFrame({"x": [1]})

        @p.polars
        def b(a: pl.DataFrame) -> pl.DataFrame:
            return a.with_columns(b=pl.col("x") + 10)

        @p.polars
        def c(a: pl.DataFrame) -> pl.DataFrame:
            return a.with_columns(c=pl.col("x") + 100)

        @p.polars
        def d(b: pl.DataFrame, c: pl.DataFrame) -> pl.DataFrame:
            return pl.concat([b, c.select("c")], how="horizontal")

        p.connect("a", "b").connect("a", "c").connect("b", "d").connect("c", "d")
        result = p.run(source="batch")
        assert result["b"].to_list() == [11]
        assert result["c"].to_list() == [101]

    def test_score_with_api_input_seeds_only_marked(self):
        p = Pipeline("seed_api")

        @p.api_input
        def quote_input() -> pl.DataFrame:
            return pl.DataFrame({"x": [999]})

        @p.data_input
        def static_src() -> pl.DataFrame:
            return pl.DataFrame({"y": [77]})

        @p.polars
        def combine(quote_input: pl.DataFrame, static_src: pl.DataFrame) -> pl.DataFrame:
            return pl.concat([quote_input, static_src], how="horizontal")

        p.connect("quote_input", "combine").connect("static_src", "combine")
        input_df = pl.DataFrame({"x": [42]})
        result = p.score(input_df)
        assert result["x"].to_list() == [42]
        assert result["y"].to_list() == [77]

    def test_to_graph_single_node(self):
        p = Pipeline("single")

        @p.data_input
        def only() -> pl.DataFrame:
            return pl.DataFrame()

        g = p.to_graph()
        assert len(g["nodes"]) == 1
        assert len(g["edges"]) == 0
        assert g["nodes"][0]["id"] == "only"

    def test_to_graph_uses_static_builder_label(self):
        p = Pipeline("title")

        @p.data_input
        def my_data_source() -> pl.DataFrame:
            return pl.DataFrame()

        g = p.to_graph()
        assert g["nodes"][0]["data"]["label"] == "my_data_source"

    def test_to_graph_underscore_config_keys_filtered(self):
        p = Pipeline("filter")

        @p.data_input(path="data.parquet")
        def src() -> pl.DataFrame:
            return pl.DataFrame()

        g = p.to_graph()
        config = g["nodes"][0]["data"]["config"]
        assert "path" in config
        assert "_node_type" not in config

    def test_score_mixed_sources(self):
        p = Pipeline("mixed")

        @p.api_input
        def quote_input() -> pl.DataFrame:
            return pl.DataFrame({"x": [999]})

        @p.data_input
        def static() -> pl.DataFrame:
            return pl.DataFrame({"y": [55]})

        @p.polars
        def combine(quote_input: pl.DataFrame, static: pl.DataFrame) -> pl.DataFrame:
            return pl.concat([quote_input, static], how="horizontal")

        p.connect("quote_input", "combine").connect("static", "combine")
        input_df = pl.DataFrame({"x": [10]})
        result = p.score(input_df)
        assert result["x"].to_list() == [10]
        assert result["y"].to_list() == [55]

    def test_empty_pipeline_run_raises(self):
        p = Pipeline("empty")
        with pytest.raises(ValueError, match="no nodes"):
            p.run(source="batch")

    def test_empty_pipeline_score_raises(self):
        p = Pipeline("empty", global_constants="config/global_constants.json")
        with pytest.raises(ValueError, match="Pipeline has no nodes"):
            p.score(pl.DataFrame({"x": [1]}))

    def test_no_edges_multiple_nodes_raises(self):
        p = Pipeline("no_edges")

        @p.data_input
        def src() -> pl.DataFrame:
            return pl.DataFrame({"x": [1]})

        @p.polars
        def unconnected(df: pl.DataFrame) -> pl.DataFrame:
            return df

        with pytest.raises(ExecutionError, match="parameter 'df' names no input"):
            p.run(source="batch")

    def test_to_graph_config_filters_internal_keys(self):
        p = Pipeline("cfg_filter")

        @p.polars(path="/data", _internal="hidden")
        def step(df: pl.DataFrame) -> pl.DataFrame:
            return df

        g = p.to_graph()
        config = g["nodes"][0]["data"]["config"]
        assert "path" in config
        assert config["path"] == "/data"
        assert "_internal" not in config


# ---------------------------------------------------------------------------
# Submodel
# ---------------------------------------------------------------------------


class TestSubmodel:
    def test_basic_creation(self):
        s = Submodel(
            "scoring",
            description="score sub",
            definition_id="definition_scoring",
            input_ports=[
                {
                    "name": "quotes",
                    "targets": [{"node_id": "transform"}],
                }
            ],
            output_ports=[],
        )
        assert s.name == "scoring"
        assert s.description == "score sub"
        assert s.definition_id == "definition_scoring"
        assert s.input_ports[0].name == "quotes"
        assert s.output_ports == []
        assert s.nodes == []
        assert s.edges == []

    def test_submodel_ports_are_defensive_copies(self):
        s = Submodel(
            "scoring",
            definition_id="definition_scoring",
            input_ports=[],
            output_ports=[
                {
                    "name": "score",
                    "source": {"node_id": "score_node"},
                }
            ],
        )
        returned = s.output_ports
        returned.clear()
        assert [port.name for port in s.output_ports] == ["score"]

    def test_submodel_chaining_records_canonical_occurrences(self):
        p = Pipeline("main")
        a, b = _definition("a"), _definition("b")
        result = p.submodel(a, "a").submodel(b, "b", instance_of=None)
        assert result is p
        assert [
            (item.definition, item.name, item.instance_of) for item in p.submodel_registrations
        ] == [(a, "a", None), (b, "b", None)]

    def test_a_file_path_is_refused_naming_the_import_form(self):
        """Registering by file path was removed: the definition is imported instead."""
        with pytest.raises(TypeError, match=r"by its file path, which was removed"):
            Pipeline("main").submodel("modules/scoring.py", "scoring")  # type: ignore[arg-type]

    def test_the_definition_is_positional(self):
        """One spelling, as codegen writes it and the parser reads it."""
        with pytest.raises(TypeError, match="positional-only"):
            Pipeline("main").submodel(definition=_definition("scoring"), name="scoring")  # type: ignore[call-arg]

    def test_a_module_is_refused_naming_its_definition(self):
        """The registration takes the module's ``submodel``, not the module."""
        import types

        with pytest.raises(TypeError, match=r"`<module>\.submodel`, not module"):
            Pipeline("main").submodel(types.ModuleType("scoring"), "scoring")  # type: ignore[arg-type]

    def test_reusable_alias_cannot_shadow_node_registered_first(self):
        p = Pipeline("main")

        @p.polars
        def scoring(df):
            return df

        with pytest.raises(ValueError, match="conflicts with a registered node name"):
            p.submodel(_definition("scoring"), "scoring")

    def test_node_cannot_shadow_reusable_alias_registered_first(self):
        p = Pipeline("main")
        p.submodel(_definition("scoring"), "scoring")

        with pytest.raises(ValueError, match="conflicts with a registered submodel identity"):

            @p.polars
            def scoring(df):
                return df


# ---------------------------------------------------------------------------
# Declared-output resolution (F510)
# ---------------------------------------------------------------------------


class TestOutputResolution:
    def test_run_returns_declared_output_not_last_topo_node(self):
        """run() must return the @pipeline.output node, not whatever sorts last."""
        p = Pipeline("declared_out")

        @p.data_input
        def src() -> pl.DataFrame:
            return pl.DataFrame({"x": [1]})

        @p.output
        def quote_response(src: pl.DataFrame) -> pl.DataFrame:
            return src.with_columns(kept=pl.lit("output"))

        @p.data_output
        def audit(quote_response: pl.DataFrame) -> pl.DataFrame:
            return quote_response.with_columns(sink=pl.lit("side_effect"))

        # 'audit' is wired after 'quote_response' so it sorts last in topo order, but
        # 'quote_response' is the declared output that must be returned.
        p.connect("src", "quote_response").connect("quote_response", "audit")
        out = p.run(source="batch")
        assert "kept" in out.columns
        assert "sink" not in out.columns

    def test_run_fan_out_multiple_leaves_raises(self):
        """A fan-out with several terminal nodes must fail loud, not guess."""
        p = Pipeline("fan_out")

        @p.data_input
        def src() -> pl.DataFrame:
            return pl.DataFrame({"x": [1]})

        @p.polars
        def left(src: pl.DataFrame) -> pl.DataFrame:
            return src

        @p.polars
        def right(src: pl.DataFrame) -> pl.DataFrame:
            return src

        p.connect("src", "left").connect("src", "right")
        with pytest.raises(ExecutionError, match="multiple terminal nodes"):
            p.run(source="batch")

    def test_run_multiple_output_nodes_raises(self):
        p = Pipeline("two_outputs")

        @p.data_input
        def src() -> pl.DataFrame:
            return pl.DataFrame({"x": [1]})

        # A pipeline holds one Quote Response (READ-46); a Workbench Output is a response
        # node too.
        @p.output
        def quote_response(src: pl.DataFrame) -> pl.DataFrame:
            return src

        @p.workbench_output
        def workbench_output(src: pl.DataFrame) -> pl.DataFrame:
            return src

        p.connect("src", "quote_response").connect("src", "workbench_output")
        with pytest.raises(ExecutionError, match="multiple response nodes"):
            p.run(source="batch")

    def test_score_returns_declared_output(self):
        p = Pipeline("score_out")

        @p.api_input
        def quote_input() -> pl.DataFrame:
            return pl.DataFrame({"x": [1]})

        @p.output
        def quote_response(quote_input: pl.DataFrame) -> pl.DataFrame:
            return quote_input.with_columns(kept=pl.lit("output"))

        @p.data_output
        def audit(quote_response: pl.DataFrame) -> pl.DataFrame:
            return quote_response.with_columns(sink=pl.lit("side_effect"))

        p.connect("quote_input", "quote_response").connect("quote_response", "audit")
        out = p.score(pl.DataFrame({"x": [7]}))
        assert "kept" in out.columns
        assert "sink" not in out.columns


# ---------------------------------------------------------------------------
# Arity validation (F511, F512)
# ---------------------------------------------------------------------------


class TestNodeArityValidation:
    def test_signature_is_inspected_once_at_node_construction(self, monkeypatch) -> None:
        calls = 0
        real_signature = inspect.signature

        def counting_signature(fn):
            nonlocal calls
            calls += 1
            return real_signature(fn)

        monkeypatch.setattr("haute.pipeline.inspect.signature", counting_signature)

        node = Node(name="cached", description="", fn=lambda df: df, is_source=False)
        assert node.n_inputs == 1
        assert node.input_arity.describe() == "1"
        node(pl.DataFrame({"x": [1]}))
        assert calls == 1

    def test_positional_only_and_defaulted_inputs_define_bounded_arity(self) -> None:
        def transform(
            required: pl.DataFrame,
            optional: pl.DataFrame | None = None,
            /,
            *,
            label: str = "ignored",
        ) -> pl.DataFrame:
            _ = label
            return required if optional is None else required.vstack(optional)

        node = Node(name="positional", description="", fn=transform, is_source=False)

        assert node.input_arity.min_inputs == 1
        assert node.input_arity.max_inputs == 2
        assert node.input_arity.accepts(1)
        assert node.input_arity.accepts(2)
        assert not node.input_arity.accepts(3)

    def test_varargs_are_the_supported_unbounded_input_form(self) -> None:
        def combine(first: pl.DataFrame, *rest: pl.DataFrame) -> pl.DataFrame:
            return pl.concat((first, *rest), how="vertical")

        node = Node(name="variadic", description="", fn=combine, is_source=False)

        assert node.input_arity.min_inputs == 1
        assert node.input_arity.max_inputs is None
        result = node(pl.DataFrame({"x": [1]}), pl.DataFrame({"x": [2]}))
        assert result["x"].to_list() == [1, 2]

    def test_single_param_node_fed_two_edges_raises(self):
        """A one-input node wired to two sources must not silently drop one."""
        p = Pipeline("over_wired")

        @p.data_input
        def a() -> pl.DataFrame:
            return pl.DataFrame({"x": [1]})

        @p.data_input
        def b() -> pl.DataFrame:
            return pl.DataFrame({"x": [2]})

        @p.polars
        def one_input(a: pl.DataFrame) -> pl.DataFrame:
            return a

        p.connect("a", "one_input").connect("b", "one_input")
        with pytest.raises(ExecutionError, match="input 'b' is connected but no parameter"):
            p.run(source="batch")

    def test_multi_param_node_under_wired_raises_haute_error(self):
        """Under-wiring must raise an actionable HauteError, not a raw TypeError."""
        p = Pipeline("under_wired")

        @p.data_input
        def a() -> pl.DataFrame:
            return pl.DataFrame({"x": [1]})

        @p.polars
        def needs_two(a: pl.DataFrame, b: pl.DataFrame) -> pl.DataFrame:
            return pl.concat([a, b], how="horizontal")

        p.connect("a", "needs_two")
        with pytest.raises(ExecutionError, match="parameter 'b' names no input"):
            p.run(source="batch")

    def test_node_call_extra_dfs_raises(self):
        def one(df: pl.DataFrame) -> pl.DataFrame:
            return df

        n = Node(name="one", description="", fn=one, is_source=False)
        with pytest.raises(ExecutionError, match="accepts 1 input.*2 edge"):
            n(pl.DataFrame({"x": [1]}), pl.DataFrame({"x": [2]}))


# ---------------------------------------------------------------------------
# score() gives its frame to a request input and to nothing else
# ---------------------------------------------------------------------------

#: Deploy's sentence for a pipeline no request input leads a request through, held here in
#: words so a change to it is seen (``tests/test_deploy_resolve_config.py`` holds its twin).
_NO_REQUEST_INPUT = (
    "The pipeline has no Quote Input or Workbench Input leading to its response, so there is "
    "no request to price. Add a Quote Input (@pipeline.api_input(...)) or a Workbench Input "
    "(@pipeline.workbench_input(...)) and connect it through to the response."
)


class TestScoreSeedsARequestInputAlone:
    """A frame given to ``score()`` goes to the pipeline's Quote Input or Workbench Input, as
    a deployment's request does. A Data Input reads its own data and is never given it."""

    def test_the_refusal_is_deploys_sentence(self):
        assert NO_REQUEST_INPUT == _NO_REQUEST_INPUT

    def test_a_sole_data_input_is_never_seeded(self):
        p = Pipeline("sole")
        read: list[str] = []

        @p.data_input
        def policies() -> pl.DataFrame:
            read.append("policies")
            return pl.DataFrame({"x": [999]})

        @p.polars
        def priced(policies: pl.DataFrame) -> pl.DataFrame:
            return policies.with_columns(y=pl.col("x") + 1)

        p.connect("policies", "priced")
        with pytest.raises(ExecutionError) as refused:
            p.score(pl.DataFrame({"x": [41]}))
        message = str(refused.value)
        assert message.startswith(
            _NO_REQUEST_INPUT + " score() gives its frame to that input; to run the pipeline "
            "on what its own inputs read, call pipeline.run(source=...)."
        )
        assert read == []
        # The pipeline still runs on what its Data Input reads.
        assert p.run(source="live")["y"].to_list() == [1000]

    def test_several_data_inputs_are_refused_as_one_is(self):
        p = Pipeline("several")

        @p.data_input
        def src1() -> pl.DataFrame:
            return pl.DataFrame({"x": [999]})

        @p.data_input
        def src2() -> pl.DataFrame:
            return pl.DataFrame({"x": [888]})

        @p.polars
        def merge(src1: pl.DataFrame, src2: pl.DataFrame) -> pl.DataFrame:
            return pl.concat([src1, src2.rename({"x": "y"})], how="horizontal")

        p.connect("src1", "merge").connect("src2", "merge")
        with pytest.raises(ExecutionError) as refused:
            p.score(pl.DataFrame({"x": [42]}))
        assert str(refused.value).startswith(_NO_REQUEST_INPUT)

    def test_a_quote_input_the_response_does_not_read_is_no_request_input(self):
        """ "Leading to its response": a Quote Input connected to nothing takes no frame."""
        p = Pipeline("aside")

        @p.api_input
        def quote_input() -> pl.DataFrame:
            return pl.DataFrame({"x": [1]})

        @p.data_input
        def policies() -> pl.DataFrame:
            return pl.DataFrame({"x": [999]})

        @p.output
        def quote_response(policies: pl.DataFrame) -> pl.DataFrame:
            return policies

        p.connect("policies", "quote_response")
        with pytest.raises(ExecutionError) as refused:
            p.score(pl.DataFrame({"x": [42]}))
        assert str(refused.value).startswith(_NO_REQUEST_INPUT)

    def test_a_workbench_input_the_response_does_not_read_is_no_request_input(self):
        """A Workbench Input a Quote Response does not read takes no frame either: only a
        Workbench Output reads one beside its edges, for its quote's identity."""
        p = Pipeline("aside")

        @p.workbench_input
        def workbench_input() -> pl.DataFrame:
            raise AssertionError("an unconnected Workbench Input is never seeded or run")

        @p.data_input
        def policies() -> pl.DataFrame:
            return pl.DataFrame({"x": [999]})

        @p.output
        def quote_response(policies: pl.DataFrame) -> pl.DataFrame:
            return policies

        p.connect("policies", "quote_response")
        with pytest.raises(ExecutionError) as refused:
            p.score(pl.DataFrame({"x": [42]}))
        assert str(refused.value).startswith(_NO_REQUEST_INPUT)

    def test_a_flagged_data_input_reads_its_own_data(self):
        """`api_input=True` on a Data Input marks nothing: the Quote Input takes the frame
        and the Data Input beside it reads what it always reads."""
        p = Pipeline("flagged")

        @p.api_input
        def quote_input() -> pl.DataFrame:
            raise AssertionError("the Quote Input is seeded, not called")

        @p.data_input(api_input=True)
        def table() -> pl.DataFrame:
            return pl.DataFrame({"y": [888]})

        @p.polars
        def merge(quote_input: pl.DataFrame, table: pl.DataFrame) -> pl.DataFrame:
            return pl.concat([quote_input, table], how="horizontal")

        p.connect("quote_input", "merge").connect("table", "merge")
        scored = p.score(pl.DataFrame({"x": [42]}))
        assert scored.to_dict(as_series=False) == {"x": [42], "y": [888]}

    def test_a_quote_input_and_a_workbench_input_together_are_refused(self):
        p = Pipeline("both")

        @p.api_input
        def quote_input() -> pl.DataFrame:
            return pl.DataFrame({"x": [999]})

        @p.workbench_input
        def workbench_input() -> pl.DataFrame:
            return pl.DataFrame({"x": [888]})

        @p.polars
        def merge(quote_input: pl.DataFrame, workbench_input: pl.DataFrame) -> pl.DataFrame:
            return pl.concat([quote_input, workbench_input.rename({"x": "y"})], how="horizontal")

        p.connect("quote_input", "merge").connect("workbench_input", "merge")
        with pytest.raises(ExecutionError) as refused:
            p.score(pl.DataFrame({"x": [42]}))
        assert str(refused.value).startswith(
            "score() found multiple live inputs. Only one Quote Input or Workbench Input node "
            "is allowed per pipeline."
        )
        assert refused.value.context["sources"] == ["quote_input", "workbench_input"]


# ---------------------------------------------------------------------------
# api_input decorator marks the deploy seed (F513)
# ---------------------------------------------------------------------------


class TestApiInputDecoratorMarksSeed:
    def test_api_input_decorator_alone_marks_deploy_input(self):
        """@pipeline.api_input (no kwarg) must mark the node as the live seed."""
        p = Pipeline("decorated")

        @p.api_input
        def quote_input() -> pl.DataFrame:
            raise AssertionError("api_input source must be seeded, not called")

        @p.data_input
        def static() -> pl.DataFrame:
            return pl.DataFrame({"y": [5]})

        @p.polars
        def combine(quote_input: pl.DataFrame, static: pl.DataFrame) -> pl.DataFrame:
            return pl.concat([quote_input, static], how="horizontal")

        p.connect("quote_input", "combine").connect("static", "combine")
        result = p.score(pl.DataFrame({"x": [9]}))
        assert result["x"].to_list() == [9]
        assert result["y"].to_list() == [5]

    def test_is_deploy_input_from_node_type(self):
        n = Node(
            name="live",
            description="",
            fn=lambda: None,
            is_source=True,
            config={"_node_type": NodeType.API_INPUT},
        )
        assert n.is_deploy_input is True


# ---------------------------------------------------------------------------
# Duplicate node names fail loud at registration (F288)
# ---------------------------------------------------------------------------


class TestDuplicateNodeName:
    def test_duplicate_name_raises_at_registration(self):
        p = Pipeline("dupes")

        @p.data_input
        def src() -> pl.DataFrame:
            return pl.DataFrame({"x": [1]})

        with pytest.raises(ValueError, match="Duplicate node name 'src'"):

            @p.polars
            def src(df: pl.DataFrame) -> pl.DataFrame:  # intentional collision
                return df


class TestGlobalConstantsRuntimeApi:
    """The live API a generated file with constants imports against."""

    def test_the_constructor_names_only_the_canonical_file(self) -> None:
        Pipeline("p", global_constants="config/global_constants.json")

        with pytest.raises(ValueError, match="must be 'config/global_constants.json'"):
            Pipeline("p", global_constants="constants.json")

    def test_the_sentinel_explains_where_constants_are_read(self) -> None:
        from haute.errors import GlobalConstantError

        sentinel = Pipeline("p").global_constants

        assert (
            sentinel
            is Submodel("s", definition_id="s", input_ports=[], output_ports=[]).global_constants
        )
        with pytest.raises(GlobalConstantError, match="read in node code while the pipeline runs"):
            _ = sentinel.rate
        with pytest.raises(GlobalConstantError, match="read-only"):
            sentinel.rate = 2
        with pytest.raises(AttributeError):
            _ = sentinel.__wrapped__

    @pytest.mark.usefixtures("submodel_imports")
    def test_generated_pipeline_and_submodel_files_with_constants_import(
        self,
        tmp_path,
    ) -> None:
        import importlib.util

        from haute._types import PipelineGraph
        from haute.codegen import graph_to_code_multi

        INNER_CODE = "df = pl.LazyFrame({'b': [global_constants.rate]})"  # noqa: N806
        graph = PipelineGraph.model_validate(
            {
                "nodes": [
                    {
                        "id": "quotes",
                        "data": {
                            "label": "quotes",
                            "nodeType": "polars",
                            "config": {"code": "df = pl.LazyFrame({'a': [global_constants.rate]})"},
                        },
                    },
                    {
                        "id": "instance_sm",
                        "type": "submodel",
                        "data": {
                            "label": "sm_alias",
                            "nodeType": "submodel",
                            "config": {"definition_id": "definition_sm", "alias": "sm_alias"},
                        },
                    },
                ],
                "edges": [],
                "global_constants": [{"name": "rate", "type": "float", "value": 1.0}],
                "submodels": {
                    "definition_sm": {
                        "definitionId": "definition_sm",
                        "file": "modules/sm.py",
                        "graph": {
                            "pipeline_name": "sm",
                            "nodes": [
                                {
                                    "id": "inner",
                                    "data": {
                                        "label": "inner",
                                        "nodeType": "polars",
                                        "config": {"code": INNER_CODE},
                                    },
                                }
                            ],
                            "edges": [],
                        },
                        "inputPorts": [],
                        "outputPorts": [],
                    }
                },
            }
        )
        files = graph_to_code_multi(graph, pipeline_name="main", source_file="main.py")
        for rel_path, code in files.items():
            target = tmp_path / rel_path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(code, encoding="utf-8")

        for rel_path in files:
            spec = importlib.util.spec_from_file_location(
                f"generated_{rel_path.replace('/', '_')[:-3]}", tmp_path / rel_path
            )
            assert spec is not None and spec.loader is not None
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            assert module.global_constants is Pipeline("x").global_constants


def _write_sidecar(base_dir, node_type: NodeType, func_name: str, config: dict) -> str:
    """Write *config*, as the editor holds it, to the node's sidecar in the form a save
    writes it (a Constant's values as a map, a rating table as a grid), and return the
    sidecar's path relative to *base_dir*."""
    from haute._config_io import config_path_for_node, node_config_json

    rel_path = config_path_for_node(node_type, func_name)
    target = base_dir / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(node_config_json(node_type, config, node_label=func_name).encode("utf-8"))
    return rel_path.as_posix()


def _switch_pipeline(tmp_path, *, sources: list[str] | None) -> Pipeline:
    """A file-backed pipeline whose switch routes ``live`` and ``nb_batch``."""
    import json

    def constant(name: str, origin: str) -> str:
        values = {"values": [{"name": "origin", "value": origin}]}
        return _write_sidecar(tmp_path, NodeType.CONSTANT, name, values)

    live = constant("live_rows", "live")
    batch = constant("nb_rows", "nb_batch")
    switch = _write_sidecar(
        tmp_path,
        NodeType.LIVE_SWITCH,
        "switch",
        {"input_scenario_map": {"live_rows": "live", "nb_rows": "nb_batch"}},
    )
    source = (
        "import haute\n\n"
        'pipeline = haute.Pipeline("p")\n\n\n'
        f'@pipeline.constant(config="{live}")\n'
        "def live_rows(): ...\n\n\n"
        f'@pipeline.constant(config="{batch}")\n'
        "def nb_rows(): ...\n\n\n"
        f'@pipeline.live_switch(config="{switch}")\n'
        "def switch(live_rows, nb_rows): ...\n\n\n"
        'pipeline.connect("live_rows", "switch")\n'
        'pipeline.connect("nb_rows", "switch")\n'
    )
    path = tmp_path / "main.py"
    path.write_text(source, encoding="utf-8")
    if sources is not None:
        sidecar = {"sources": sources, "active_source": sources[0]}
        (tmp_path / "main.haute.json").write_text(json.dumps(sidecar), encoding="utf-8")
    namespace: dict = {"__file__": str(path), "__name__": "pipeline_under_test"}
    exec(compile(source, str(path), "exec"), namespace)
    return namespace["pipeline"]


class TestRunSource:
    """``run()`` routes the source it is given and never guesses one."""

    def test_run_routes_the_named_source(self, tmp_path) -> None:
        pipeline = _switch_pipeline(tmp_path, sources=["live", "nb_batch"])

        assert pipeline.run(source="nb_batch").lazy().collect()["origin"].to_list() == ["nb_batch"]
        assert pipeline.run(source="live").lazy().collect()["origin"].to_list() == ["live"]

    def test_a_bare_run_is_refused_naming_the_pipelines_sources(self, tmp_path) -> None:
        pipeline = _switch_pipeline(tmp_path, sources=["live", "nb_batch"])

        with pytest.raises(TypeError, match=r"source=.*sources are live, nb_batch"):
            pipeline.run()

    def test_without_a_sidecar_the_only_source_is_live(self, tmp_path) -> None:
        pipeline = _switch_pipeline(tmp_path, sources=None)

        with pytest.raises(TypeError, match=r"sources are live\."):
            pipeline.run()


_FACTORS_MODULE = """\
import haute
import polars as pl

submodel = haute.Submodel(
    "factors",
    definition_id="definition_factors",
    input_ports=[{"name": "rows", "targets": [{"node_id": "aged"}]}],
    output_ports=[{"name": "factored", "source": {"node_id": "factor"}}],
    pipeline_dir="..",
)


@submodel.polars
def aged(rows: pl.LazyFrame) -> pl.LazyFrame:
    return rows.with_columns(age=2025 - pl.col("year"))


@submodel.polars
def factor(aged: pl.LazyFrame) -> pl.LazyFrame:
    return aged.with_columns(factor=pl.when(pl.col("age") > 10).then(1.2).otherwise(1.0))


submodel.connect("aged", "factor")
"""


def _definition(name: str) -> Submodel:
    """A submodel definition with no nodes, as a module defines it."""
    return Submodel(name, definition_id=f"definition_{name}", input_ports=[], output_ports=[])


def _write_module(tmp_path, name: str, source: str) -> None:
    """``modules/<name>.py`` beside the pipeline, in a regular package as Save writes it."""
    package = tmp_path / "modules"
    package.mkdir(exist_ok=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / f"{name}.py").write_text(source, encoding="utf-8")


def _exec_pipeline(path, source: str) -> dict:
    """Run pipeline *source* as the file *path*, as ``python main.py`` imports it."""
    path.write_text(source, encoding="utf-8")
    namespace: dict = {"__file__": str(path), "__name__": "pipeline_under_test"}
    exec(compile(source, str(path), "exec"), namespace)
    return namespace


def _submodel_pipeline(tmp_path, main_body: str, factors: str = _FACTORS_MODULE):
    """Write a pipeline importing ``modules/factors.py``; return its path and live pipeline."""
    rows = _write_sidecar(
        tmp_path,
        NodeType.CONSTANT,
        "quotes",
        {"values": [{"name": "year", "value": 2010}]},
    )
    _write_module(tmp_path, "factors", factors)
    source = (
        "import haute\n"
        "import polars as pl\n\n"
        "from modules import factors\n\n"
        'pipeline = haute.Pipeline("p")\n\n\n'
        f'@pipeline.constant(config="{rows}")\n'
        "def quotes(): ...\n\n\n" + main_body
    )
    path = tmp_path / "main.py"
    return path, _exec_pipeline(path, source)["pipeline"]


def _haute_run_frame(path, node_id: str) -> pl.DataFrame:
    """The frame ``haute run`` computes for *node_id*: parse, flatten, execute."""
    from haute.executor import execute_graph
    from haute.parser import parse_pipeline_file

    result = execute_graph(parse_pipeline_file(path, flatten=True), node_id, source="live")[node_id]
    assert result.status == "ok", result.error
    return pl.DataFrame(result.preview)


@pytest.mark.usefixtures("submodel_imports")
class TestStandaloneSubmodels:
    """A standalone run executes a submodel occurrence as ``haute run`` does."""

    def test_a_run_through_a_submodel_returns_haute_runs_result(self, tmp_path) -> None:
        path, pipeline = _submodel_pipeline(
            tmp_path,
            "@pipeline.polars\n"
            "def premium(factored: pl.LazyFrame) -> pl.LazyFrame:\n"
            "    return factored.with_columns(premium=pl.col('factor') * 100)\n\n\n"
            'pipeline.submodel(factors.submodel, "factors")\n'
            'pipeline.connect("quotes", "factors", target_port="rows")\n'
            'pipeline.connect("factors", "premium", source_port="factored")\n',
        )

        standalone = pipeline.run(source="live")

        assert standalone.to_dicts() == [{"year": 2010, "age": 15, "factor": 1.2, "premium": 120.0}]
        assert standalone.equals(_haute_run_frame(path, "premium"))

    def test_an_unexpanded_graph_refuses_to_run_naming_the_occurrence(self, tmp_path) -> None:
        """An executor given the occurrence itself refuses, rather than passing its input
        through and answering without the submodel (BUG-18)."""
        from haute.executor import execute_graph
        from haute.parser import parse_pipeline_file

        path, _pipeline = _submodel_pipeline(
            tmp_path,
            "@pipeline.polars\n"
            "def premium(factored: pl.LazyFrame) -> pl.LazyFrame:\n"
            "    return factored.with_columns(premium=pl.col('factor') * 100)\n\n\n"
            'pipeline.submodel(factors.submodel, "factors")\n'
            'pipeline.connect("quotes", "factors", target_port="rows")\n'
            'pipeline.connect("factors", "premium", source_port="factored")\n',
        )

        with pytest.raises(ExecutionError, match="Submodel 'factors' reached execution"):
            execute_graph(parse_pipeline_file(path), "premium", source="live")

    def test_a_submodel_can_be_the_pipelines_output(self, tmp_path) -> None:
        _path, pipeline = _submodel_pipeline(
            tmp_path,
            'pipeline.submodel(factors.submodel, "factors")\n'
            'pipeline.connect("quotes", "factors", target_port="rows")\n',
        )

        assert pipeline.run(source="live")["factor"].to_list() == [1.2]

    def test_two_occurrences_of_one_definition_each_run(self, tmp_path) -> None:
        _path, pipeline = _submodel_pipeline(
            tmp_path,
            "@pipeline.polars\n"
            "def both(factored: pl.LazyFrame, again: pl.LazyFrame) -> pl.LazyFrame:\n"
            "    return pl.concat([factored, again])\n\n\n"
            'pipeline.submodel(factors.submodel, "factors")\n'
            'pipeline.submodel(factors.submodel, "again", instance_of="factors")\n'
            'pipeline.connect("quotes", "factors", target_port="rows")\n'
            'pipeline.connect("quotes", "again", target_port="rows")\n'
            'pipeline.connect("factors", "both", source_port="factored")\n'
            'pipeline.connect("again", "both", source_port="factored")\n',
        )

        assert pipeline.run(source="live")["factor"].to_list() == [1.2, 1.2]

    def test_score_seeds_its_frame_through_a_submodel(self, tmp_path) -> None:
        _write_module(tmp_path, "factors", _FACTORS_MODULE)
        source = (
            "import haute\n"
            "import polars as pl\n\n"
            "from modules import factors\n\n"
            'pipeline = haute.Pipeline("p")\n\n\n'
            "@pipeline.api_input\n"
            "def quote_input() -> pl.LazyFrame:\n"
            '    return pl.LazyFrame({"year": [2010]})\n\n\n'
            'pipeline.submodel(factors.submodel, "factors")\n'
            'pipeline.connect("quote_input", "factors", target_port="rows")\n'
        )
        pipeline = _exec_pipeline(tmp_path / "main.py", source)["pipeline"]

        assert pipeline.run(source="live")["factor"].to_list() == [1.2]
        scored = pipeline.score(pl.DataFrame({"year": [2020]}))

        assert scored["factor"].to_list() == [1.0]

    def test_a_port_input_takes_its_parameters_place_among_a_nodes_inputs(self, tmp_path) -> None:
        _write_module(
            tmp_path,
            "rates",
            "import haute\n"
            "import polars as pl\n\n"
            "submodel = haute.Submodel(\n"
            '    "rates",\n'
            '    definition_id="definition_rates",\n'
            '    input_ports=[{"name": "rows", "targets": [{"node_id": "joined"}]}],\n'
            '    output_ports=[{"name": "out", "source": {"node_id": "joined"}}],\n'
            '    pipeline_dir="..",\n'
            ")\n\n\n"
            "@submodel.polars\n"
            "def table() -> pl.LazyFrame:\n"
            '    return pl.LazyFrame({"rate": [2.0]})\n\n\n'
            "@submodel.polars\n"
            "def joined(rows: pl.LazyFrame, table: pl.LazyFrame) -> pl.LazyFrame:\n"
            '    return rows.join(table, how="cross")\n\n\n'
            'submodel.connect("table", "joined")\n',
        )
        source = (
            "import haute\n"
            "import polars as pl\n\n"
            "from modules import rates\n\n"
            'pipeline = haute.Pipeline("p")\n\n\n'
            "@pipeline.polars\n"
            "def quotes() -> pl.LazyFrame:\n"
            '    return pl.LazyFrame({"year": [2010]})\n\n\n'
            'pipeline.submodel(rates.submodel, "rates")\n'
            'pipeline.connect("quotes", "rates", target_port="rows")\n'
        )
        namespace = _exec_pipeline(tmp_path / "main.py", source)

        assert namespace["pipeline"].run(source="live").columns == ["year", "rate"]

    def test_a_submodel_module_is_an_ordinary_import_and_a_run_imports_nothing(
        self, tmp_path
    ) -> None:
        """The pipeline file imports the module, as Python imports any other: a string
        annotation in it resolves, and running the pipeline loads nothing more."""
        import sys

        _path, pipeline = _submodel_pipeline(
            tmp_path,
            'pipeline.submodel(factors.submodel, "factors")\n'
            'pipeline.connect("quotes", "factors", target_port="rows")\n',
            factors=_FACTORS_MODULE.replace(
                "import polars as pl\n",
                "import polars as pl\n"
                "from dataclasses import dataclass\n\n\n"
                "@dataclass\n"
                "class Rate:\n"
                '    value: "float"\n',
            ),
        )
        modules_before = set(sys.modules)

        assert "modules.factors" in sys.modules
        assert pipeline.run(source="live")["factor"].to_list() == [1.2]
        assert set(sys.modules) == modules_before

    def test_a_pipeline_whose_nodes_all_live_in_a_submodel_runs_and_scores(self, tmp_path) -> None:
        _write_module(
            tmp_path,
            "whole",
            "import haute\n"
            "import polars as pl\n\n"
            "submodel = haute.Submodel(\n"
            '    "whole",\n'
            '    definition_id="definition_whole",\n'
            "    input_ports=[],\n"
            '    output_ports=[{"name": "out", "source": {"node_id": "doubled"}}],\n'
            '    pipeline_dir="..",\n'
            ")\n\n\n"
            "@submodel.api_input\n"
            "def quote_input() -> pl.LazyFrame:\n"
            '    return pl.LazyFrame({"x": [1]})\n\n\n'
            "@submodel.polars\n"
            "def doubled(quote_input: pl.LazyFrame) -> pl.LazyFrame:\n"
            '    return quote_input.with_columns(y=pl.col("x") * 2)\n\n\n'
            'submodel.connect("quote_input", "doubled")\n',
        )
        source = (
            "import haute\n\n"
            "from modules import whole\n\n"
            'pipeline = haute.Pipeline("p")\n'
            'pipeline.submodel(whole.submodel, "whole")\n'
        )
        pipeline = _exec_pipeline(tmp_path / "main.py", source)["pipeline"]

        assert pipeline.run(source="live")["y"].to_list() == [2]
        assert pipeline.score(pl.DataFrame({"x": [5]}))["y"].to_list() == [10]
        with pytest.raises(TypeError, match=r"sources are live\."):
            pipeline.run()

    def test_a_hooks_df_input_from_a_port_comes_first(self, tmp_path) -> None:
        rated_config = _write_sidecar(
            tmp_path,
            NodeType.RATING_STEP,
            "rated",
            {
                "tables": [
                    {
                        "factors": ["year"],
                        "output_column": "rel",
                        "entries": [{"year": 2010, "value": 1.5}],
                    }
                ],
                "combined_outputs": [],
            },
        )
        (tmp_path / "modules").mkdir()
        (tmp_path / "modules" / "rating.py").write_text(
            "import haute\n"
            "import polars as pl\n\n"
            "submodel = haute.Submodel(\n"
            '    "rating",\n'
            '    definition_id="definition_rating",\n'
            '    input_ports=[{"name": "rows", "targets": [{"node_id": "rated"}]}],\n'
            '    output_ports=[{"name": "out", "source": {"node_id": "rated"}}],\n'
            '    pipeline_dir="..",\n'
            ")\n\n\n"
            "@submodel.polars\n"
            "def lookup() -> pl.LazyFrame:\n"
            '    return pl.LazyFrame({"note": ["n"]})\n\n\n'
            f'@submodel.rating_step(config="{rated_config}")\n'
            "def rated(df: pl.LazyFrame, lookup: pl.LazyFrame) -> pl.LazyFrame:\n"
            '    return df.join(lookup, how="cross")\n\n\n'
            'submodel.connect("lookup", "rated")\n',
            encoding="utf-8",
        )
        source = (
            "import haute\n"
            "import polars as pl\n\n"
            "from modules import rating\n\n"
            'pipeline = haute.Pipeline("p")\n\n\n'
            "@pipeline.polars\n"
            "def quotes() -> pl.LazyFrame:\n"
            '    return pl.LazyFrame({"year": [2010]})\n\n\n'
            'pipeline.submodel(rating.submodel, "rating")\n'
            'pipeline.connect("quotes", "rating", target_port="rows")\n'
        )
        path = tmp_path / "main.py"
        path.write_text(source, encoding="utf-8")
        namespace: dict = {"__file__": str(path), "__name__": "pipeline_under_test"}
        exec(compile(source, str(path), "exec"), namespace)

        assert namespace["pipeline"].run(source="live").to_dicts() == [
            {"year": 2010, "rel": 1.5, "note": "n"}
        ]

    def test_a_quote_input_frame_is_named_by_its_frame_handle(self, tmp_path) -> None:
        rated_config = _write_sidecar(
            tmp_path,
            NodeType.RATING_STEP,
            "rated",
            {
                "tables": [
                    {
                        "factors": ["year"],
                        "output_column": "rel",
                        "entries": [{"year": 2010, "value": 1.5}],
                    }
                ],
                "combined_outputs": [],
            },
        )
        (tmp_path / "modules").mkdir()
        (tmp_path / "modules" / "rating.py").write_text(
            "import haute\n"
            "import polars as pl\n\n"
            "submodel = haute.Submodel(\n"
            '    "rating",\n'
            '    definition_id="definition_rating",\n'
            '    input_ports=[{"name": "rows", "targets": [{"node_id": "rated"}]}],\n'
            '    output_ports=[{"name": "out", "source": {"node_id": "rated"}}],\n'
            '    pipeline_dir="..",\n'
            ")\n\n\n"
            '@submodel.api_input(config="config/api_input/payload.json")\n'
            "def quote_input(): ...\n\n\n"
            f'@submodel.rating_step(config="{rated_config}")\n'
            "def rated(df: pl.LazyFrame, lookup: pl.LazyFrame) -> pl.LazyFrame:\n"
            '    return df.join(lookup.lazy(), how="cross")\n\n\n'
            'submodel.connect("quote_input", "rated", source_port="lookup")\n',
            encoding="utf-8",
        )
        source = (
            "import haute\n"
            "import polars as pl\n\n"
            "from modules import rating\n\n"
            'pipeline = haute.Pipeline("p")\n\n\n'
            "@pipeline.polars\n"
            "def quotes() -> pl.LazyFrame:\n"
            '    return pl.LazyFrame({"year": [2010]})\n\n\n'
            'pipeline.submodel(rating.submodel, "rating")\n'
            'pipeline.connect("quotes", "rating", target_port="rows")\n'
        )
        path = tmp_path / "main.py"
        path.write_text(source, encoding="utf-8")
        namespace: dict = {"__file__": str(path), "__name__": "pipeline_under_test"}
        exec(compile(source, str(path), "exec"), namespace)

        scored = namespace["pipeline"].score({"lookup": pl.DataFrame({"note": ["n"]})})

        assert scored.to_dicts() == [{"year": 2010, "rel": 1.5, "note": "n"}]

    def test_a_definition_from_another_projects_modules_is_refused(
        self, tmp_path, monkeypatch
    ) -> None:
        """``from modules import factors`` reads Python's module cache: in a process that
        imported another project's ``modules`` first, it returns that project's
        definition, which the registration refuses rather than running."""
        first, second = tmp_path / "first", tmp_path / "second"
        for project, factor in ((first, "1.2"), (second, "9.9")):
            project.mkdir()
            _write_module(project, "factors", _FACTORS_MODULE.replace("1.2", factor))
        source = (
            "import haute\n\n"
            "from modules import factors\n\n"
            'pipeline = haute.Pipeline("p")\n'
            'pipeline.submodel(factors.submodel, "factors")\n'
        )
        monkeypatch.syspath_prepend(str(first))
        _exec_pipeline(first / "main.py", source)
        monkeypatch.syspath_prepend(str(second))

        with pytest.raises(ImportError, match="imported another project's `modules` package"):
            _exec_pipeline(second / "main.py", source)

    def test_a_module_without_a_submodel_fails_the_import_naming_it(self, tmp_path) -> None:
        """Python itself refuses the registration, when the pipeline file is imported."""
        with pytest.raises(AttributeError, match=r"factors.*has no attribute 'submodel'"):
            _submodel_pipeline(
                tmp_path,
                'pipeline.submodel(factors.submodel, "factors")\n'
                'pipeline.connect("quotes", "factors", target_port="rows")\n',
                factors="import haute\n",
            )
