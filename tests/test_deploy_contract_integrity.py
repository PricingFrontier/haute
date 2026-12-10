"""Phase 1 Package 1E — deploy contract integrity tests.

TDD suite covering:

* #14 — Static Data Input schema/readability drift must raise at prune/bundle time
* #16 — ``validate_deploy`` must raise ``DeployError`` when test quotes fail
* #17 — Bundle includes ``feature_contract.json``; scorer verifies at load

These tests are written ahead of implementation and must fail loudly until
the deploy pipeline starts honouring the feature contract and treating
test-quote failures as fatal.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import polars as pl
import pytest

from haute.deploy._config import DeployConfig, ResolvedDeploy
from haute.deploy._project_modules import ProjectModules
from haute.deploy._request_rows import RequestRows
from haute.errors import DeployError, FeatureMismatchError
from haute.graph_utils import GraphEdge, GraphNode, NodeData, NodeType, PipelineGraph
from haute.modelling._feature_contract import (
    CONTRACT_FILENAME,
    assert_contracts_match,
    build_contract,
    load_contract,
    save_contract,
)
from haute.modelling._training_job import model_contract_filename
from tests._deploy_helpers import artifact_digests, resolved_paths
from tests._deploy_internals_helpers import quote_input_config, quote_request
from tests._project import use_project
from tests.conftest import make_output_config

pytestmark = pytest.mark.usefixtures("_widen_sandbox_root")

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures"
PIPELINE_FILE = FIXTURE_DIR / "pipeline.py"


def _log_run(project: Path, monkeypatch: pytest.MonkeyPatch, *files: Path) -> str:
    """A finished run that logged each of *files*, in the project's local MLflow store.

    The store is the one a node without a destination resolves to, so the bundler
    resolves and downloads the run's model from it as a deploy does.
    """
    from mlflow.tracking import MlflowClient

    from haute._mlflow_utils import resolve_backend

    use_project(project)
    monkeypatch.setenv("MLFLOW_ALLOW_FILE_STORE", "true")
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    backend = resolve_backend("")
    client = MlflowClient(tracking_uri=backend.tracking_uri, registry_uri=backend.registry_uri)
    run_id = client.create_run(client.create_experiment("contracts")).info.run_id
    for path in files:
        client.log_artifact(run_id, str(path))
    client.set_terminated(run_id)
    return run_id


def _declared_catboost(path: Path) -> None:
    """A real CatBoost model that declares no offset, saved at *path*."""
    from catboost import CatBoostRegressor

    model = CatBoostRegressor(iterations=2, depth=1, verbose=0, allow_writing_files=False)
    model.fit([[1.0], [2.0], [3.0]], [1.0, 2.0, 3.0])
    model.get_metadata()["haute_offset_column"] = ""
    model.save_model(str(path))


# ---------------------------------------------------------------------------
# Shared helpers (mirrors tests.test_deploy_config but local to avoid
# depending on private test utilities from another file).
# ---------------------------------------------------------------------------


def _make_node(
    node_id: str,
    node_type: NodeType = NodeType.POLARS,
    config: dict | None = None,
    label: str | None = None,
) -> GraphNode:
    return GraphNode(
        id=node_id,
        data=NodeData(label=label or node_id, nodeType=node_type, config=config or {}),
    )


def _make_resolved(
    *,
    nodes: list[GraphNode] | None = None,
    edges: list[GraphEdge] | None = None,
    input_node_ids: list[str] | None = None,
    output_node_id: str = "output",
    artifacts: dict[str, Path] | None = None,
    input_schema: dict[str, str] | None = None,
    output_schema: dict[str, str] | None = None,
    config: DeployConfig | None = None,
) -> ResolvedDeploy:
    graph = PipelineGraph(nodes=nodes or [], edges=edges or [])
    config = config or DeployConfig(pipeline_file=PIPELINE_FILE, model_name="test-model")
    return ResolvedDeploy(
        config=config,
        **resolved_paths(config),
        full_graph=graph,
        pruned_graph=graph,
        input_node_ids=input_node_ids or ["api_in"],
        output_node_id=output_node_id,
        artifacts=artifacts or {},
        input_schema=input_schema or {"col": "Int64"},
        output_schema=output_schema or {"result": "Float64"},
        project_modules=ProjectModules(utility=None, unbundled_imports=()),
        request_rows=RequestRows(multi_quote="in_request_order"),
        artifact_digests=artifact_digests(artifacts or {}),
    )


# ===========================================================================
# Item #14 — Pruner/bundler must detect static-source schema drift
# ===========================================================================


class TestStaticDataSourceSchemaDrift:
    """A retained Data Input must satisfy its canonical schema at bundle time."""

    def test_pruner_surfaces_static_source_schema_mismatch(self, tmp_path: Path) -> None:
        """The bundler must execute a bounded readability probe against the schema."""
        from haute.deploy._bundler import collect_artifacts
        from haute.deploy._pruner import prune_for_deploy

        # The declared schema order disagrees with the file. Polars can build
        # a LazyFrame schema from this declaration without touching a row, so
        # bundle validation must force a bounded readability probe.
        bad_csv = tmp_path / "area_factors.csv"
        bad_csv.write_text("factor,area\n1.2,A\n1.3,B\n")

        graph = PipelineGraph.model_validate(
            {
                "nodes": [
                    {
                        "id": "static_ds",
                        "data": {
                            "label": "static_ds",
                            "nodeType": "dataInput",
                            "config": {
                                "input_type": "file",
                                "format": "csv",
                                "mode": "scan",
                                "path": str(bad_csv),
                                "arguments": {
                                    "schema": {
                                        "area": "String",
                                        "factor": "Float64",
                                    }
                                },
                            },
                        },
                    },
                    {
                        "id": "output",
                        "data": {
                            "label": "output",
                            "nodeType": "output",
                            "config": make_output_config([]),
                        },
                    },
                ],
                "edges": [
                    {"id": "e1", "source": "static_ds", "target": "output"},
                ],
            }
        )

        pruned, _kept, _removed = prune_for_deploy(graph, "output")

        with pytest.raises(DeployError) as exc_info:
            collect_artifacts(pruned, [], tmp_path)

        msg = str(exc_info.value)
        assert "static_ds" in msg or "area_factors" in msg or "column" in msg.lower()

    def test_static_source_schema_declaration_mismatch_raises(
        self,
        tmp_path: Path,
    ) -> None:
        """Deploy bundling must validate static source schema declarations."""
        from haute.deploy._bundler import collect_artifacts

        source_path = tmp_path / "static.csv"
        source_path.write_text("quote_id,premium\n001,10.5\n", encoding="utf-8")
        graph = PipelineGraph.model_validate(
            {
                "nodes": [
                    {
                        "id": "static_ds",
                        "data": {
                            "label": "static_ds",
                            "nodeType": "dataInput",
                            "config": {
                                "input_type": "file",
                                "format": "csv",
                                "mode": "scan",
                                "path": str(source_path),
                                "arguments": {
                                    "schema": {
                                        "quote_id": "String",
                                    }
                                },
                            },
                        },
                    }
                ],
                "edges": [],
            }
        )

        with pytest.raises(DeployError, match="static_ds"):
            collect_artifacts(graph, [], tmp_path)

    def test_static_json_source_without_snapshot_rejected_at_bundling(
        self,
        tmp_path: Path,
    ) -> None:
        """A snapshot-backed static source with no built snapshot fails before scoring."""
        from contextlib import ExitStack

        from haute.deploy._bundler import collect_artifacts

        source_path = tmp_path / "static.json"
        source_path.write_text(json.dumps([{"quote_id": "001"}]), encoding="utf-8")
        graph = PipelineGraph.model_validate(
            {
                "nodes": [
                    {
                        "id": "static_ds",
                        "data": {
                            "label": "static_ds",
                            "nodeType": "dataInput",
                            "config": {
                                "input_type": "file",
                                "format": "json",
                                "mode": "read",
                                "path": str(source_path),
                                "arguments": {},
                            },
                        },
                    }
                ],
                "edges": [],
            }
        )

        with ExitStack() as stack, pytest.raises(DeployError) as exc_info:
            collect_artifacts(graph, [], tmp_path, resources=stack)

        message = str(exc_info.value).lower()
        assert "static_ds" in message
        assert "ready, valid matching snapshot" in message

    def test_a_lease_failure_keeps_its_own_type_and_a_bad_config_names_its_fault(
        self, tmp_path: Path
    ) -> None:
        # DEP-R13: only a missing or unverifiable snapshot is the project's to rebuild; a
        # lease that fails another way is never reported as an invalid configuration.
        from contextlib import ExitStack

        from haute.deploy._bundler import collect_artifacts

        source_path = tmp_path / "static.json"
        source_path.write_text(json.dumps([{"quote_id": "001"}]), encoding="utf-8")
        config = {
            "input_type": "file",
            "format": "json",
            "mode": "read",
            "path": str(source_path),
            "arguments": {},
        }

        def graph(node_config: dict[str, Any]) -> PipelineGraph:
            node = {"id": "static_ds", "data": {"nodeType": "dataInput", "config": node_config}}
            return PipelineGraph.model_validate({"nodes": [node], "edges": []})

        lock_held = TimeoutError("the source cache lock is held by another process")
        with (
            ExitStack() as stack,
            patch("haute._source_cache.SourceCacheStore.lease", side_effect=lock_held),
            pytest.raises(TimeoutError, match="lock is held"),
        ):
            collect_artifacts(graph(config), [], tmp_path, resources=stack)

        with pytest.raises(DeployError, match="invalid Data Input configuration: .*input_type"):
            collect_artifacts(graph({**config, "input_type": "carrier-pigeon"}), [], tmp_path)


# ===========================================================================
# Item #16 — validate_deploy must fail on test-quote errors
# ===========================================================================


class TestValidateDeployFailsOnTestQuotes:
    """``validate_deploy`` currently captures test-quote errors into result
    dicts; the CLI layer manually checks them.  Fail-loud policy: the
    validation function itself must raise ``DeployError`` when any test
    quote fails scoring.
    """

    def test_test_quote_scoring_failure_raises_deploy_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """When a JSON quote is missing required features for scoring,
        validate_deploy must raise ``DeployError`` — not return an empty
        errors list while the broken quote silently fails downstream.
        """
        from haute.deploy._validators import validate_deploy

        # Set up a test_quotes directory with a deliberately bad quote.
        tq_dir = tmp_path / "quotes"
        tq_dir.mkdir()
        (tq_dir / "bad.json").write_text(
            json.dumps([{"input": {"wrong_column": 1, "also_wrong": 2}}])
        )

        config = DeployConfig(
            pipeline_file=PIPELINE_FILE,
            model_name="broken-model",
            test_quotes_dir=tq_dir,
        )

        inp = _make_node("api_in", node_type=NodeType.API_INPUT)
        out = _make_node("output", node_type=NodeType.OUTPUT, config=make_output_config([]))
        edge = GraphEdge(id="e1", source="api_in", target="output", sourceHandle="api_in")
        resolved = _make_resolved(
            nodes=[inp, out],
            edges=[edge],
            input_node_ids=["api_in"],
            output_node_id="output",
            input_schema={"required_col": "Int64"},
            output_schema={"prediction": "Float64"},
            config=config,
        )

        with pytest.raises(DeployError) as exc_info:
            validate_deploy(resolved)

        msg = str(exc_info.value)
        assert "bad.json" in msg or "test quote" in msg.lower() or "quote" in msg.lower()

    def test_validate_deploy_succeeds_when_no_test_quotes(self, tmp_path: Path) -> None:
        """Without a test_quotes directory, validate_deploy succeeds."""
        from haute.deploy._validators import validate_deploy

        config = DeployConfig(
            pipeline_file=PIPELINE_FILE,
            model_name="ok-model",
            test_quotes_dir=None,
        )
        inp = _make_node("api_in", node_type=NodeType.API_INPUT)
        out = _make_node("output", node_type=NodeType.OUTPUT, config=make_output_config([]))
        edge = GraphEdge(id="e1", source="api_in", target="output", sourceHandle="api_in")
        resolved = _make_resolved(
            nodes=[inp, out],
            edges=[edge],
            input_node_ids=["api_in"],
            output_node_id="output",
            config=config,
        )
        assert validate_deploy(resolved) == []

    def test_validate_deploy_aggregates_structural_and_test_errors(self, tmp_path: Path) -> None:
        """If there are BOTH structural errors AND failing test quotes, the
        DeployError must include both sources so the operator sees the full
        picture at once — not a trickle of one error per rerun.
        """
        from haute.deploy._validators import validate_deploy

        tq_dir = tmp_path / "quotes"
        tq_dir.mkdir()
        (tq_dir / "bad.json").write_text(json.dumps([{"input": {"nope": 1}}]))

        # Missing output node → structural error.  Plus a broken test quote.
        config = DeployConfig(
            pipeline_file=PIPELINE_FILE,
            model_name="both-fail",
            test_quotes_dir=tq_dir,
        )
        inp = _make_node("api_in", node_type=NodeType.API_INPUT)
        resolved = _make_resolved(
            nodes=[inp],
            edges=[],
            input_node_ids=["api_in"],
            output_node_id="ghost_output",  # not in graph
            input_schema={"nope": "Int64"},
            output_schema={"prediction": "Float64"},
            config=config,
        )

        with pytest.raises(DeployError) as exc_info:
            validate_deploy(resolved)
        msg = str(exc_info.value)
        assert "ghost_output" in msg
        # The quote failure context should also be surfaced — aggregated
        # errors give the operator a full picture in one go.
        assert "bad.json" in msg or "quote" in msg.lower()


# ===========================================================================
# Item #17 — feature_contract.json bundled; scorer verifies at load time
# ===========================================================================


class TestFeatureContractBundled:
    """After bundling, the deploy artifact layout contains a
    ``feature_contract.json`` whose hash matches the training contract.
    At scoring time the deploy scorer rebuilds the contract from live
    inputs and calls ``assert_contracts_match``; drift must raise
    :class:`FeatureMismatchError`.
    """

    def test_bundler_writes_feature_contract_artifact(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """After ``collect_artifacts`` runs on a graph with a modelScore node,
        ``feature_contract.json`` is present in the returned artifact map
        with a content hash matching the training-time contract.
        """
        from haute.deploy._bundler import collect_artifacts

        # A run that logged the model and the contract training writes beside it.
        logged = tmp_path / "logged"
        logged.mkdir()
        _declared_catboost(logged / "model.cbm")
        training_contract = build_contract(
            features=["age", "region"],
            feature_types={"age": "Int64", "region": "String"},
            categorical_features=["region"],
            target_name="ClaimCount",
            target_type="Int64",
            task="regression",
        )
        save_contract(training_contract, logged / model_contract_filename("model"))
        run_id = _log_run(
            tmp_path, monkeypatch, logged / "model.cbm", logged / model_contract_filename("model")
        )

        graph = PipelineGraph.model_validate(
            {
                "nodes": [
                    {
                        "id": "ms_contract",
                        "data": {
                            "label": "ms_contract",
                            "nodeType": "modelScore",
                            "config": {
                                "source_type": "run",
                                "run_id": run_id,
                                "artifact_path": "model.cbm",
                            },
                        },
                    },
                ],
            }
        )

        artifacts = collect_artifacts(graph, [], tmp_path)
        # The contract is bundled under the key the deploy scorer looks up.
        loaded = load_contract(artifacts[f"ms_contract__{CONTRACT_FILENAME}"])
        assert_contracts_match(training_contract, loaded)

    def test_scorer_raises_when_runtime_contract_mismatches(self, tmp_path: Path) -> None:
        """At load time the deploy scorer holds the schema the Quote Input reads the
        request into against the bundled contract; if they disagree
        the scorer must raise ``FeatureMismatchError``.
        """
        from haute.deploy._scorer import score_graph

        training_contract = build_contract(
            features=["age", "region"],
            feature_types={"age": "Int64", "region": "String"},
            categorical_features=["region"],
            target_name="y",
            target_type="Float64",
            task="regression",
        )
        contract_path = tmp_path / CONTRACT_FILENAME
        save_contract(training_contract, contract_path)

        # The Quote Input declares region a whole number instead of text → drift.
        live_df = pl.DataFrame(
            {
                "age": [25, 30],
                "region": [1, 2],  # should have been strings
            }
        )

        graph = PipelineGraph.model_validate(
            {
                "nodes": [
                    {
                        "id": "api_in",
                        "data": {
                            "label": "api_in",
                            "nodeType": "apiInput",
                            "config": quote_input_config(live_df, label="api_in"),
                        },
                    },
                    {
                        "id": "ms_contract",
                        "data": {
                            "label": "ms_contract",
                            "nodeType": "modelScore",
                            "config": {
                                "source_type": "run",
                                "run_id": "run_contract",
                                "artifact_path": "model.cbm",
                                "feature_contract_path": str(contract_path),
                            },
                        },
                    },
                    {
                        "id": "output",
                        "data": {
                            "label": "output",
                            "nodeType": "output",
                            "config": make_output_config([]),
                        },
                    },
                ],
                "edges": [
                    {
                        "id": "e1",
                        "source": "api_in",
                        "target": "ms_contract",
                        "sourceHandle": "api_in",
                    },
                    {"id": "e2", "source": "ms_contract", "target": "output"},
                ],
            }
        )

        # The scorer must detect the drift via assert_contracts_match and raise.
        with pytest.raises(FeatureMismatchError):
            score_graph(
                graph=graph,
                input_df=quote_request(live_df),
                input_node_ids=["api_in"],
                output_node_id="output",
                artifact_paths={
                    # Bundled contract — scorer looks this up when loading.
                    f"ms_contract__{CONTRACT_FILENAME}": str(contract_path),
                },
            )

    def test_a_deployed_xgboost_model_refuses_a_request_whose_feature_dtype_drifted(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An MLflow model whose file describes itself still ships its run's contract."""
        from haute.deploy._bundler import collect_artifacts
        from haute.deploy._scorer import score_graph

        run_id = self._log_xgboost_run(tmp_path, monkeypatch)
        model = {"source_type": "run", "run_id": run_id, "artifact_path": "xgb.ubj"}
        graph = _api_score_graph(model)

        artifacts = collect_artifacts(graph, ["api_in"], tmp_path)
        assert f"ms__{CONTRACT_FILENAME}" in artifacts
        paths = {key: str(path) for key, path in artifacts.items()}

        def serve(age: pl.Series) -> pl.DataFrame:
            """The request read by a Quote Input that declares ``age`` as *age* is typed."""
            frame = pl.DataFrame({"region": ["north", "east"], "age": age})
            return score_graph(
                graph=_api_score_graph(model, quotes=frame),
                input_df=quote_request(frame),
                input_node_ids=["api_in"],
                output_node_id="output",
                artifact_paths=paths,
            )

        assert serve(pl.Series([30.0, 41.0])).height == 2
        # Trained as Float64; a Quote Input declaring age a whole number reads Int64.
        with pytest.raises(FeatureMismatchError, match="contract mismatch: feature_types"):
            serve(pl.Series([30, 41]))

    def test_a_run_that_logged_no_contract_deploys_against_the_model_features(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A model trained outside Haute deploys and serves as the preview scores it."""
        import mlflow

        from haute.deploy._bundler import collect_artifacts
        from haute.deploy._scorer import score_graph

        run_id = self._log_xgboost_run(tmp_path, monkeypatch, with_contract=False)
        graph = _api_score_graph(
            {"source_type": "run", "run_id": run_id, "artifact_path": "xgb.ubj"}
        )

        downloads: list[str] = []
        download = mlflow.artifacts.download_artifacts

        def counting(artifact_uri: str, **kwargs: Any) -> str:
            downloads.append(artifact_uri)
            return download(artifact_uri, **kwargs)

        monkeypatch.setattr(mlflow.artifacts, "download_artifacts", counting)
        artifacts = collect_artifacts(graph, ["api_in"], tmp_path)
        # The run's listing names no contract, so only the model is fetched.
        assert downloads == [f"runs:/{run_id}/xgb.ubj"]

        assert f"ms__{CONTRACT_FILENAME}" not in artifacts
        served = score_graph(
            graph=graph,
            input_df=quote_request(
                [{"region": "north", "age": 30.0}, {"region": "east", "age": 41.0}]
            ),
            input_node_ids=["api_in"],
            output_node_id="output",
            artifact_paths={key: str(path) for key, path in artifacts.items()},
        )
        assert served.height == 2

    @staticmethod
    def _log_xgboost_run(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, with_contract: bool = True
    ) -> str:
        """Train an XGBoost model and log it, with its contract or not, to a local run."""
        import numpy as np

        from haute.modelling._training_job import TrainingJob

        use_project(tmp_path)
        rng = np.random.default_rng(3)
        n = 200
        job = TrainingJob(
            name="xgb",
            data=pl.DataFrame(
                {
                    "region": rng.choice(["east", "north", "south"], n).tolist(),
                    "age": rng.uniform(18, 80, n),
                    "severity": rng.gamma(2.0, 500, n),
                }
            ),
            target="severity",
            algorithm="xgboost",
            loss_function="RMSE",
            params={"num_boost_round": 5, "max_depth": 2},
            metrics=["rmse"],
            output_dir=str(tmp_path / "train"),
            evaluation={
                "schema_version": 1,
                "strategy": "random",
                "seed": 3,
                "validation": {"method": "none"},
            },
            feature_columns=["region", "age"],
        )
        model_path = Path(job.run().model_path)
        logged = [model_path]
        if with_contract:
            logged.append(model_path.with_name(model_contract_filename("xgb")))
        return _log_run(tmp_path, monkeypatch, *logged)

    def test_training_writes_contract_next_to_model(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """After ``TrainingJob.run`` the ``output_dir`` contains both the
        .cbm and the per-model ``{name}.feature_contract.json`` (4b.9 —
        models sharing one output_dir keep distinct contracts) with a
        hash consistent with the training features.
        """
        pytest.importorskip("catboost", reason="catboost optional dependency not installed")
        import numpy as np

        monkeypatch.delattr("haute.modelling._algorithms.CatBoostAlgorithm.shap_values")
        monkeypatch.setattr(
            "haute.modelling._algorithms.CatBoostAlgorithm.feature_importance_typed",
            lambda *a, **kw: [],
        )
        monkeypatch.setattr("haute.modelling._metrics.compute_pdp", lambda *a, **kw: [])

        from haute.modelling._training_job import TrainingJob

        rng = np.random.RandomState(42)
        n = 80
        df = pl.DataFrame(
            {
                "age": rng.randint(18, 70, n).astype(np.float64),
                "region": rng.choice(["north", "south"], n),
                "ClaimCount": rng.poisson(0.2, n).astype(np.float64),
                "Exposure": np.ones(n),
            }
        )
        job = TrainingJob(
            name="contract_model",
            data=df,
            target="ClaimCount",
            weight="Exposure",
            params={"iterations": 1, "depth": 1, "verbose": 0},
            output_dir=str(tmp_path),
        )
        result = job.run()

        contract_path = Path(tmp_path) / model_contract_filename("contract_model")
        assert contract_path.is_file(), (
            f"Training must write {model_contract_filename('contract_model')} next to "
            f"the model so scorers can be pointed at it; got: "
            f"{sorted(p.name for p in tmp_path.iterdir())}"
        )
        contract = load_contract(contract_path)
        assert set(contract.features) == set(result.features)
        assert set(contract.categorical_features) == set(result.cat_features)
        assert contract.task == "regression"
        assert contract.target_name == "ClaimCount"


def _api_score_graph(config: dict, *, quotes: pl.DataFrame | None = None) -> PipelineGraph:
    """A Quote Input scored by one Model Scoring node ``ms`` into the output. The input
    reads *quotes*' columns as they are typed: a text ``region`` and a float ``age``
    when none is given."""
    columns: Any = quotes if quotes is not None else {"region": "str", "age": "float"}
    return PipelineGraph.model_validate(
        {
            "nodes": [
                {
                    "id": "api_in",
                    "data": {
                        "label": "api_in",
                        "nodeType": "apiInput",
                        "config": quote_input_config(columns, label="api_in"),
                    },
                },
                {
                    "id": "ms",
                    "data": {"label": "ms", "nodeType": "modelScore", "config": dict(config)},
                },
                {
                    "id": "output",
                    "data": {
                        "label": "output",
                        "nodeType": "output",
                        "config": make_output_config(["prediction"]),
                    },
                },
            ],
            "edges": [
                {"id": "e1", "source": "api_in", "target": "ms", "sourceHandle": "api_in"},
                {"id": "e2", "source": "ms", "target": "output"},
            ],
        }
    )


def _as_a_new_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """Forget the stores MLflow opened and the file-store opt-in: a new process has neither."""
    from mlflow.tracking._tracking_service.registry import TrackingStoreRegistry

    TrackingStoreRegistry._get_store_with_resolved_uri.cache_clear()
    monkeypatch.delenv("MLFLOW_ALLOW_FILE_STORE", raising=False)


def _local_run_with_contract(project: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Any, str]:
    """A local MLflow run that logged ``model.cbm`` and its contract, seen from a new process.

    MLflow keeps the store it opened per URI, so it is dropped, and the file-store
    opt-in creating the run needed is unset: a new deploy process has neither.
    """
    from mlflow.tracking import MlflowClient

    from haute._mlflow_utils import resolve_backend

    use_project(project)
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    backend = resolve_backend("", project_root=project)
    logged = project / "logged"
    logged.mkdir()
    (logged / "model.cbm").write_bytes(b"model")
    (logged / model_contract_filename("model")).write_text('{"logged": true}', encoding="utf-8")
    monkeypatch.setenv("MLFLOW_ALLOW_FILE_STORE", "true")
    client = MlflowClient(tracking_uri=backend.tracking_uri)
    run = client.create_run(client.create_experiment("contracts"))
    client.log_artifact(run.info.run_id, str(logged / "model.cbm"))
    client.log_artifact(run.info.run_id, str(logged / model_contract_filename("model")))
    client.set_terminated(run.info.run_id)
    _as_a_new_process(monkeypatch)
    return backend, run.info.run_id


def test_a_model_downloads_from_a_local_store_a_new_process_has_not_opened(
    haute_scratch: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A deploy from a local store its process has not opened bundles the run's files."""
    from haute.deploy._bundler import collect_artifacts

    _backend, run_id = _local_run_with_contract(haute_scratch, monkeypatch)
    graph = _api_score_graph({"source_type": "run", "run_id": run_id, "artifact_path": "model.cbm"})

    artifacts = collect_artifacts(graph, ["api_in"], haute_scratch)

    assert artifacts["ms__model.cbm"].read_bytes() == b"model"
    assert artifacts[f"ms__{CONTRACT_FILENAME}"].read_text(encoding="utf-8") == '{"logged": true}'


def test_a_cached_model_s_contract_downloads_from_a_local_store_not_yet_opened(
    haute_scratch: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A download from a local backend opts into MLflow's file store itself.

    The model's copy is already cached and the process opens no client before
    the contract's download, the only store call left.
    """
    import mlflow

    from haute._mlflow_io import _resolve_artifact_local, fetch_resolved_files
    from haute._mlflow_model import resolve_model
    from haute._model_source import RunModelSource

    backend, run_id = _local_run_with_contract(haute_scratch, monkeypatch)
    source = RunModelSource(run_id=run_id, artifact_path="model.cbm", mlflow_destination="")
    resolved = resolve_model(source, backend=backend)
    assert resolved.contract is not None
    _resolve_artifact_local(mlflow, backend, run_id, resolved.artifact)
    _as_a_new_process(monkeypatch)
    downloads: list[str] = []
    download = mlflow.artifacts.download_artifacts

    def counting(artifact_uri: str, **kwargs: Any) -> str:
        downloads.append(artifact_uri)
        return download(artifact_uri, **kwargs)

    monkeypatch.setattr(mlflow.artifacts, "download_artifacts", counting)

    fetched = fetch_resolved_files(mlflow, resolved)

    assert downloads == [f"runs:/{run_id}/{model_contract_filename('model')}"]
    assert fetched.model.read_bytes() == b"model"
    assert fetched.contract is not None
    assert fetched.contract.read_text(encoding="utf-8") == '{"logged": true}'
