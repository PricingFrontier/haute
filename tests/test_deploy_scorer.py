"""Tests for haute.deploy._scorer internals.

* ``contract_dtype_name`` — every dtype branch (Boolean / String / Int /
  Float / fallback). A wrong mapping here would silently pass or fail
  contract-drift detection in ``_assert_runtime_contract_matches``.
* ``_assert_runtime_contract_matches`` — the matching path for each
  canonical dtype, plus the MISSING-feature placeholder branch.
* score_graph builders: the modelScore contract-only short-circuit
  (no model bundled, just a contract), the static dataInput remap, the refusal
  of an input node that takes no request, which artifacts each node type
  bundles, and the refusal to read a sample row from an input node without a path.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import polars as pl
import pytest

from haute.errors import FeatureMismatchError, SchemaMismatchError
from haute.modelling._feature_contract import (
    CONTRACT_FILENAME,
    build_contract,
    save_contract,
)
from tests._deploy_internals_helpers import quote_input_config, quote_request
from tests.conftest import make_graph as _g

pytestmark = pytest.mark.usefixtures("_widen_sandbox_root")

# ===========================================================================
# contract_dtype_name — every branch
# ===========================================================================


class TestCanonicalDtype:
    """Map polars dtypes to the canonical contract dtype string."""

    def test_boolean(self):
        from haute._polars_dtypes import contract_dtype_name

        assert contract_dtype_name(pl.Boolean) == "Boolean"

    @pytest.mark.parametrize(
        "dtype", [pl.Utf8, pl.String, pl.Categorical, pl.Categorical("lexical")], ids=str
    )
    def test_string_family(self, dtype):
        from haute._polars_dtypes import contract_dtype_name

        assert contract_dtype_name(dtype) == "String"

    @pytest.mark.parametrize("dtype", [pl.Int8, pl.Int32, pl.Int64, pl.UInt16, pl.UInt64])
    def test_integer_family(self, dtype):
        from haute._polars_dtypes import contract_dtype_name

        assert contract_dtype_name(dtype) == "Int64"

    @pytest.mark.parametrize("dtype", [pl.Float32, pl.Float64])
    def test_float_family(self, dtype):
        from haute._polars_dtypes import contract_dtype_name

        assert contract_dtype_name(dtype) == "Float64"

    def test_fallback_returns_str_repr(self):
        """Unrecognised dtypes fall through to ``str(dtype)``."""
        from haute._polars_dtypes import contract_dtype_name

        result = contract_dtype_name(pl.Datetime)
        assert result == str(pl.Datetime)
        assert result not in ("Boolean", "String", "Int64", "Float64")


# ===========================================================================
# _assert_runtime_contract_matches — matching path per dtype + MISSING
# ===========================================================================


class TestAssertRuntimeContractMatches:
    """Drive each canonical-dtype branch through a *matching* contract so a
    wrong mapping would surface as a spurious FeatureMismatchError.
    """

    @staticmethod
    def _save(tmp_path, *, feature_types, categorical_features):
        contract = build_contract(
            features=list(feature_types),
            feature_types=feature_types,
            categorical_features=categorical_features,
            target_name="y",
            target_type="Float64",
            task="regression",
        )
        path = tmp_path / CONTRACT_FILENAME
        save_contract(contract, path)
        return str(path)

    def test_boolean_int_float_string_all_match(self, tmp_path):
        """A live frame whose dtypes canonicalise to the contract types must
        pass — exercises the Boolean, Int, Float and String branches at once.
        """
        from haute.deploy._scorer import _assert_runtime_contract_matches

        path = self._save(
            tmp_path,
            feature_types={
                "flag": "Boolean",
                "count": "Int64",
                "amount": "Float64",
                "region": "String",
            },
            categorical_features=["region"],
        )

        lf = pl.DataFrame(
            {
                "flag": [True, False],
                "count": pl.Series([1, 2], dtype=pl.Int32),
                "amount": pl.Series([1.0, 2.0], dtype=pl.Float32),
                "region": ["north", "south"],
            }
        ).lazy()

        # Must not raise — the canonical mapping agrees with the contract.
        _assert_runtime_contract_matches(lf, path, "regression")

    def test_missing_feature_raises_with_placeholder(self, tmp_path):
        """A contract feature absent from the live schema is recorded as
        ``MISSING`` so the contract diff names the missing column and raises.
        """
        from haute.deploy._scorer import _assert_runtime_contract_matches

        path = self._save(
            tmp_path,
            feature_types={"age": "Int64", "region": "String"},
            categorical_features=["region"],
        )

        # ``region`` is absent at runtime → MISSING placeholder → mismatch.
        lf = pl.DataFrame({"age": [25, 30]}).lazy()

        with pytest.raises(FeatureMismatchError):
            _assert_runtime_contract_matches(lf, path, "regression")

    def test_a_live_128_bit_feature_is_refused_with_the_cast(self, tmp_path):
        """A scoring frame whose integer feature arrives as Int128 (Polars 2's
        Int64 + UInt64) is refused by name before any model converts it."""
        from haute.deploy._scorer import _assert_runtime_contract_matches

        path = self._save(
            tmp_path,
            feature_types={"policy_key": "Int64"},
            categorical_features=[],
        )
        lf = pl.LazyFrame({"a": [1, 2], "b": pl.Series([3, 4], dtype=pl.UInt64)}).select(
            policy_key=pl.col("a") + pl.col("b")
        )

        with pytest.raises(SchemaMismatchError, match="Column 'policy_key' is Int128"):
            _assert_runtime_contract_matches(lf, path, "regression")

    def test_dtype_drift_raises(self, tmp_path):
        """A live dtype that canonicalises differently from the contract
        (Boolean where Float was trained) raises FeatureMismatchError.
        """
        from haute.deploy._scorer import _assert_runtime_contract_matches

        path = self._save(
            tmp_path,
            feature_types={"amount": "Float64"},
            categorical_features=[],
        )

        lf = pl.DataFrame({"amount": [True, False]}).lazy()

        with pytest.raises(FeatureMismatchError):
            _assert_runtime_contract_matches(lf, path, "regression")


# ===========================================================================
# score_graph — modelScore contract-only short-circuit
# ===========================================================================


class TestScoreGraphModelScoreContractOnly:
    """When the model artifact is absent from the remap but a feature
    contract WAS bundled, score_graph validates the live schema against the
    contract (so drift errors stay precise) and then fails loudly: deploy
    scoring must never manufacture predictions without a real model artifact.
    """

    @staticmethod
    def _graph(output_columns=("age", "region"), request=None):
        """The graph, its Quote Input reading *request*: each column and its type."""
        return _g(
            {
                "nodes": [
                    {
                        "id": "src",
                        "data": {
                            "label": "src",
                            "nodeType": "apiInput",
                            "config": quote_input_config(
                                request or {"age": "int", "region": "str"}, label="src"
                            ),
                        },
                    },
                    {
                        "id": "ms",
                        "data": {
                            "label": "ms",
                            "nodeType": "modelScore",
                            "config": {
                                "source_type": "run",
                                "run_id": "r1",
                                "artifact_path": "model.cbm",
                                "task": "regression",
                            },
                        },
                    },
                    {
                        "id": "out",
                        "data": {
                            "label": "out",
                            "nodeType": "output",
                            "config": {
                                "output_mapping": [
                                    {
                                        "source_port": "ms",
                                        "source_column": col,
                                        "output_path": f"$[:].{col}",
                                        "enabled": True,
                                    }
                                    for col in output_columns
                                ],
                            },
                        },
                    },
                ],
                "edges": [
                    {
                        "id": "e1",
                        "source": "src",
                        "target": "ms",
                        "sourceHandle": "src",
                    },
                    {"id": "e2", "source": "ms", "target": "out"},
                ],
            }
        )

    def test_contract_only_match_raises_missing_model(self, tmp_path):
        """Contract bundled, model NOT bundled, contract matches → the schema
        check passes but scoring fails loudly because there is no model
        artifact to produce honest predictions.
        """
        from haute.deploy._scorer import score_graph

        contract = build_contract(
            features=["age", "region"],
            feature_types={"age": "Int64", "region": "String"},
            categorical_features=["region"],
            target_name="y",
            target_type="Float64",
            task="regression",
        )
        contract_path = tmp_path / CONTRACT_FILENAME
        save_contract(contract, contract_path)

        live = pl.DataFrame({"age": [25, 30], "region": ["north", "south"]})

        # Only the contract is in the remap — no ``ms__model.cbm`` entry.
        with pytest.raises(RuntimeError, match="no bundled model artifact"):
            score_graph(
                graph=self._graph(),
                input_df=quote_request(live),
                input_node_ids=["src"],
                output_node_id="out",
                artifact_paths={f"ms__{CONTRACT_FILENAME}": str(contract_path)},
            )

    def test_contract_only_drift_raises(self, tmp_path):
        """Contract bundled, model NOT bundled, contract drifts → raise."""
        from haute.deploy._scorer import score_graph

        contract = build_contract(
            features=["age", "region"],
            feature_types={"age": "Int64", "region": "String"},
            categorical_features=["region"],
            target_name="y",
            target_type="Float64",
            task="regression",
        )
        contract_path = tmp_path / CONTRACT_FILENAME
        save_contract(contract, contract_path)

        # region is Int64 at runtime instead of String: the Quote Input declares it so.
        live = pl.DataFrame({"age": [25, 30], "region": [1, 2]})

        with pytest.raises(FeatureMismatchError):
            score_graph(
                graph=self._graph(request={"age": "int", "region": "int"}),
                input_df=quote_request(live),
                input_node_ids=["src"],
                output_node_id="out",
                artifact_paths={f"ms__{CONTRACT_FILENAME}": str(contract_path)},
            )

    def test_model_present_and_contract_match(self, tmp_path):
        """Both model and contract bundled, contract matches → the model
        score path runs the contract check (line 352->353) then loads.
        """
        import numpy as np

        from haute.deploy._scorer import score_graph

        cbm_path = tmp_path / "model.cbm"
        cbm_path.write_bytes(b"fake")

        contract = build_contract(
            features=["x"],
            feature_types={"x": "Float64"},
            categorical_features=[],
            target_name="y",
            target_type="Float64",
            task="regression",
        )
        contract_path = tmp_path / CONTRACT_FILENAME
        save_contract(contract, contract_path)

        mock_model = MagicMock()
        mock_model.feature_names_ = ["x"]
        mock_model.predict.return_value = np.array([42.0])

        live = pl.DataFrame({"x": [1.0]})
        remap = {
            "ms__model.cbm": str(cbm_path),
            f"ms__{CONTRACT_FILENAME}": str(contract_path),
        }

        with patch("haute._mlflow_io._load_catboost_model", return_value=mock_model):
            result = score_graph(
                graph=self._graph(output_columns=("x", "prediction"), request={"x": "float"}),
                input_df=quote_request(live),
                input_node_ids=["src"],
                output_node_id="out",
                artifact_paths=remap,
            )

        assert isinstance(result, pl.DataFrame)


# ===========================================================================
# score_graph — static dataInput remap
# ===========================================================================


class TestScoreGraphStaticDataSourceRemap:
    """A static dataInput (non-apiInput) node with a remapped artifact path
    reads from the local bundled file at runtime.
    """

    @pytest.mark.parametrize("bundled", [True, False])
    def test_static_source_reads_remapped_path(self, tmp_path, bundled):
        from haute.deploy._scorer import score_graph

        # Bundled static parquet at a local path.
        ds_path = tmp_path / "factors.parquet"
        pl.DataFrame({"area": ["A", "B"], "factor": [1.1, 1.2]}).write_parquet(ds_path)

        graph = _g(
            {
                "nodes": [
                    {
                        "id": "src",
                        "data": {
                            "label": "src",
                            "nodeType": "apiInput",
                            "config": quote_input_config({"x": "float"}, label="src"),
                        },
                    },
                    {
                        "id": "static_ds",
                        "data": {
                            "label": "static_ds",
                            "nodeType": "dataInput",
                            "config": {
                                "input_type": "file",
                                "format": "csv",
                                "mode": "scan",
                                "path": "original/factors.csv",
                                "arguments": {},
                            },
                        },
                    },
                    {
                        "id": "out",
                        "data": {
                            "label": "out",
                            "nodeType": "output",
                            "config": {
                                "output_mapping": [
                                    {
                                        "source_port": "static_ds",
                                        "source_column": col,
                                        "output_path": f"$[:].{col}",
                                        "enabled": True,
                                    }
                                    for col in ("area", "factor")
                                ],
                            },
                        },
                    },
                ],
                "edges": [
                    {
                        "id": "e1",
                        "source": "src",
                        "target": "static_ds",
                        "sourceHandle": "src",
                    },
                    {"id": "e2", "source": "static_ds", "target": "out"},
                ],
            }
        )

        input_df = pl.DataFrame({"x": [1.0]})
        remap = {
            ("static_ds" if bundled else "unrelated") + "__snapshot.part-00000.parquet": str(
                ds_path
            )
        }

        if not bundled:
            from haute._polars_io_registry import PolarsIoConfigError

            # An unrelated bundled file must not mask this source's missing snapshot.
            with pytest.raises(PolarsIoConfigError, match="input_snapshot_missing"):
                score_graph(
                    graph=graph,
                    input_df=quote_request(input_df),
                    input_node_ids=["src"],
                    output_node_id="out",
                    artifact_paths=remap,
                )
            return

        result = score_graph(
            graph=graph,
            input_df=quote_request(input_df),
            input_node_ids=["src"],
            output_node_id="out",
            artifact_paths=remap,
        )

        # The output node sees the static source's rows (the dataInput
        # intercept replaced the file read with the remapped local path).
        assert isinstance(result, pl.DataFrame)
        assert set(result.columns) >= {"area", "factor"}
        assert sorted(result["area"].to_list()) == ["A", "B"]


# ===========================================================================
# score_graph — a node that takes no request
# ===========================================================================


#: The two forms a request reaches the scorer in: the records a service reads, and a frame
#: (a Workbench Input's dry-run sample). Before this branch a frame was fed to any node named
#: as the input, so each refusal is held for both (Codex review R3-2).
_EITHER_FORM = pytest.mark.parametrize(
    "sent", [quote_request, pl.DataFrame], ids=["quote-request", "frame"]
)


class TestScoreGraphInputTakesNoRequest:
    """A request goes to a Workbench Input or a Quote Input with its file chosen: any
    other node named as the input is refused by name, never fed the request, in whichever
    form it comes."""

    @_EITHER_FORM
    def test_a_data_input_named_as_the_input_is_refused(self, sent):
        from haute.deploy._scorer import score_graph

        graph = _g(
            {
                "nodes": [
                    {
                        "id": "src",
                        "data": {
                            "label": "src",
                            "nodeType": "dataInput",
                            "config": {
                                "input_type": "file",
                                "format": "parquet",
                                "mode": "scan",
                                "path": "data/never_read.parquet",
                                "arguments": {},
                                "code": "df = df.with_columns(doubled=pl.col('x') * 2)",
                            },
                        },
                    },
                    {
                        "id": "out",
                        "data": {
                            "label": "out",
                            "nodeType": "output",
                            "config": {
                                "output_mapping": [
                                    {
                                        "source_port": "src",
                                        "source_column": col,
                                        "output_path": f"$[:].{col}",
                                        "enabled": True,
                                    }
                                    for col in ("x", "doubled")
                                ],
                            },
                        },
                    },
                ],
                "edges": [{"id": "e1", "source": "src", "target": "out"}],
            }
        )

        with pytest.raises(ValueError, match=r"Node 'src' \(dataInput\) takes no request"):
            score_graph(
                graph=graph,
                input_df=sent([{"x": 1.0}, {"x": 2.0}]),
                input_node_ids=["src"],
                output_node_id="out",
            )

    @_EITHER_FORM
    def test_a_quote_input_with_no_file_chosen_is_refused(self, sent):
        from haute.deploy._scorer import score_graph

        graph = _g(
            {
                "nodes": [
                    {
                        "id": "src",
                        "data": {
                            "label": "src",
                            "nodeType": "apiInput",
                            "config": quote_input_config({"x": "float"}, path=""),
                        },
                    },
                ],
            }
        )

        with pytest.raises(ValueError, match=r"Node 'src' \(apiInput\) takes no request"):
            score_graph(
                graph=graph,
                input_df=sent([{"x": 1.0}]),
                input_node_ids=["src"],
                output_node_id="src",
            )


class TestBundledArtifactsByNodeType:
    """Which node types read a bundled artifact in place of their configured path."""

    def test_a_load_file_reads_its_bundled_file(self) -> None:
        from haute._types import GraphNode, NodeData
        from haute.deploy._scorer import _bundled_input_artifact

        node = GraphNode(
            id="loader",
            data=NodeData(
                label="loader",
                nodeType="externalFile",
                config={"path": "models/prices.pkl", "file_type": "pickle"},
            ),
        )

        remap = {"loader__prices.pkl": "/bundle/loader__prices.pkl"}
        assert _bundled_input_artifact(node, remap) == "/bundle/loader__prices.pkl"
        assert _bundled_input_artifact(node, {}) is None

    def test_a_node_type_that_ships_no_input_artifact_reads_none(self) -> None:
        from haute._types import GraphNode, NodeData
        from haute.deploy._scorer import _bundled_input_artifact

        node = GraphNode(
            id="bands",
            data=NodeData(label="bands", nodeType="banding", config={}),
        )

        assert _bundled_input_artifact(node, {"bands__x": "/bundle/bands__x"}) is None


def test_a_quote_input_without_a_path_has_no_sample_row() -> None:
    from haute.deploy._schema import _read_sample_row

    graph = _g(
        {
            "nodes": [
                {
                    "id": "request",
                    "data": {"label": "request", "nodeType": "apiInput", "config": {}},
                }
            ],
            "edges": [],
        }
    )

    with pytest.raises(ValueError, match="Input node 'request' has no path - cannot create"):
        _read_sample_row(graph, ["request"])
