"""Served-price integrity: validate-time scoring must match serve-time scoring.

Regression tests for the deploy identity cluster (C0.3):

* **F055** — the test-before-live gate (``score_test_quotes``) and the
  output-schema dry-run (``infer_output_schema``) must score with the exact
  bundled ``artifact_paths`` the container serves, not a divergent live lookup.
* **F056** — ``infer_output_schema``'s cache key must fold in the served
  artifact identity so a model retrained in place (byte-identical graph config)
  busts the stale schema instead of baking it into the manifest.
* **F138** — a misconfigured ``modelScore`` node must NOT deploy as a silent
  identity passthrough; the deploy scorer fails loud instead.
* **F564** — parity: the artifacts loaded at validate time are byte-identical
  to the bundled container artifacts, and a ``modelScore`` with no bundled
  model raises at validate time rather than serving unscored inputs.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import polars as pl
import pytest

from haute.deploy._config import DeployConfig
from haute.errors import DeployError
from haute.modelling._feature_contract import (
    CONTRACT_FILENAME,
    build_contract,
    save_contract,
)
from tests._deploy_helpers import FIXTURE_DIR
from tests._deploy_helpers import make_resolved_deploy as _make_resolved
from tests._deploy_internals_helpers import (
    _single_frame_api_input_config,
    quote_input_config,
    quote_request,
)
from tests._project import use_project
from tests.conftest import build_test_api_input_snapshots, make_output_config
from tests.conftest import make_graph as _g

pytestmark = pytest.mark.usefixtures("_widen_sandbox_root")

PIPELINE_FILE = FIXTURE_DIR / "pipeline.py"


# ---------------------------------------------------------------------------
# Graph builders
# ---------------------------------------------------------------------------


def _model_score_graph(config: dict, *, output_column: str = "x", x_type: str = "float"):
    """apiInput ``src`` (its ``x`` declared *x_type*) → modelScore ``ms`` → output ``out``
    (maps ``ms.<col>``)."""
    return _g(
        {
            "nodes": [
                {
                    "id": "src",
                    "data": {
                        "label": "src",
                        "nodeType": "apiInput",
                        "config": quote_input_config({"x": x_type}, label="src"),
                    },
                },
                {
                    "id": "ms",
                    "data": {"label": "ms", "nodeType": "modelScore", "config": config},
                },
                {
                    "id": "out",
                    "data": {
                        "label": "out",
                        "nodeType": "output",
                        "config": make_output_config([output_column], source_port="ms"),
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


def _passthrough_schema_graph(sample_path):
    """apiInput ``src`` (reads the JSON sample ``sample_path``) → output ``out``."""
    return _g(
        {
            "nodes": [
                {
                    "id": "src",
                    "data": {
                        "label": "src",
                        "nodeType": "apiInput",
                        "config": _single_frame_api_input_config(
                            "x", "float", label="src", path=str(sample_path)
                        ),
                    },
                },
                {
                    "id": "out",
                    "data": {
                        "label": "out",
                        "nodeType": "output",
                        "config": make_output_config([]),
                    },
                },
            ],
            "edges": [
                {
                    "id": "e1",
                    "source": "src",
                    "target": "out",
                    "sourceHandle": "src",
                }
            ],
        }
    )


# ---------------------------------------------------------------------------
# F056 — artifact identity fingerprint helper + cache key
# ---------------------------------------------------------------------------


class TestArtifactIdentityFingerprint:
    def test_empty_returns_blank(self):
        from haute.deploy._scorer import artifact_identity_fingerprint

        assert artifact_identity_fingerprint(None) == ""
        assert artifact_identity_fingerprint({}) == ""

    def test_changes_when_artifact_bytes_change(self, tmp_path):
        from haute.deploy._scorer import artifact_identity_fingerprint

        art = tmp_path / "model.cbm"
        art.write_bytes(b"v1")
        fp1 = artifact_identity_fingerprint({"ms__model.cbm": str(art)})

        art.write_bytes(b"a much longer set of model bytes")
        fp2 = artifact_identity_fingerprint({"ms__model.cbm": str(art)})

        assert fp1 and fp2
        assert fp1 != fp2

    def test_stable_when_unchanged(self, tmp_path):
        from haute.deploy._scorer import artifact_identity_fingerprint

        art = tmp_path / "model.cbm"
        art.write_bytes(b"stable")
        paths = {"ms__model.cbm": str(art)}
        assert artifact_identity_fingerprint(paths) == artifact_identity_fingerprint(paths)


class TestOutputSchemaCacheFoldsArtifactIdentity:
    """F056: retraining a model in place must bust the output-schema cache."""

    def test_cache_busts_on_artifact_change(self, tmp_path, monkeypatch):
        from haute.deploy._schema import infer_output_schema

        use_project(tmp_path)
        pq = tmp_path / "data.json"
        pq.write_text('[{"x": 1.0}]', encoding="utf-8")
        graph = _passthrough_schema_graph(pq)

        art = tmp_path / "model.cbm"
        art.write_bytes(b"regression-v1")
        artifact_paths = {"ms__model.cbm": str(art)}

        # First run: an old (regression) model produces a Float64 prediction.
        with patch(
            "haute.deploy._scorer.score_graph",
            return_value=pl.DataFrame({"prediction": [1.0]}),
        ) as first:
            r1 = infer_output_schema(
                graph, "out", ["src"], artifact_paths=artifact_paths, project_root=tmp_path
            )
        first.assert_called_once()
        assert r1 == {"prediction": "Float64"}

        # Model retrained in place under the SAME config — new classification
        # model emits an Int64 label.  The graph fingerprint is byte-identical;
        # only the artifact bytes changed.
        art.write_bytes(b"classification-v2 with different bytes")
        with patch(
            "haute.deploy._scorer.score_graph",
            return_value=pl.DataFrame({"prediction": [1]}),
        ) as second:
            r2 = infer_output_schema(
                graph, "out", ["src"], artifact_paths=artifact_paths, project_root=tmp_path
            )

        # The dry-run MUST re-run (cache busted) and observe the new dtype.
        second.assert_called_once()
        assert r2 == {"prediction": "Int64"}

    def test_no_artifacts_keeps_cache_key_stable(self, tmp_path, monkeypatch):
        """No bundled artifacts still produce a stable checked schema identity."""
        from haute.deploy._schema import (
            deploy_schema_cache_fingerprint,
            infer_output_schema,
        )

        use_project(tmp_path)
        pq = tmp_path / "data.json"
        pq.write_text('[{"x": 1.0}]', encoding="utf-8")
        graph = _passthrough_schema_graph(pq)

        # Pre-seed the cache under the plain graph fingerprint (no artifacts).
        fp = deploy_schema_cache_fingerprint(
            graph,
            output_node_id="out",
            input_node_ids=["src"],
            artifact_paths={},
        )
        cache_dir = tmp_path / ".haute_cache"
        cache_dir.mkdir(exist_ok=True)
        (cache_dir / "output_schema.json").write_text(
            json.dumps({"entries": {fp: {"premium": "Float64"}}})
        )

        with patch("haute.deploy._scorer.score_graph") as score:
            result = infer_output_schema(
                graph, "out", ["src"], artifact_paths={}, project_root=tmp_path
            )

        score.assert_not_called()  # cache hit — key unchanged
        assert result == {"premium": "Float64"}

    def test_alternating_pipelines_each_keep_their_entry(self, tmp_path):
        """DEP-R12B: the cache holds one entry per fingerprint, not the last deploy's."""
        import haute.deploy._schema as schema_module
        from haute.deploy._schema import SCHEMA_CACHE_FILE, infer_output_schema

        pq = tmp_path / "data.json"
        pq.write_text('[{"x": 1.0}]', encoding="utf-8")
        first = _passthrough_schema_graph(pq)
        second = first.model_copy(
            update={
                "nodes": [
                    node.with_config(make_output_config(["x"])) if node.id == "out" else node
                    for node in first.nodes
                ]
            }
        )
        dry_runs: list[str] = []

        def dry_run(graph: Any, *_args: Any, **_kwargs: Any) -> dict[str, str]:
            name = "second" if graph.node_map["out"].data.config["output_mapping"] else "first"
            dry_runs.append(name)
            return {f"{name}_premium": "Float64"}

        with patch.object(schema_module, "_dry_run_output_schema", side_effect=dry_run):
            for graph in (first, second, first, second):
                infer_output_schema(graph, "out", ["src"], project_root=tmp_path)
            assert dry_runs == ["first", "second"], "each unchanged pipeline reuses its entry"

            pq.write_text('[{"x": 2.0}]', encoding="utf-8")
            infer_output_schema(first, "out", ["src"], project_root=tmp_path)
            assert dry_runs == ["first", "second", "first"], "a changed input is a new entry"

        entries = json.loads((tmp_path / SCHEMA_CACHE_FILE).read_text())["entries"]
        assert len(entries) == 3

    def test_a_dry_run_from_another_cwd_writes_the_cache_atomically_under_the_project(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """DEP-R12B: the cache is the project's, never the working directory's."""
        import shutil

        import haute.deploy._schema as schema_module
        from haute.deploy import DeployConfig, resolve_config
        from haute.deploy._schema import SCHEMA_CACHE_FILE

        example = Path(__file__).resolve().parents[1] / "src/haute/assistant/assets/examples"
        project = tmp_path / "project"
        shutil.copytree(example / "minimal_live_quote", project)
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        use_project(elsewhere)
        writes: list[Path] = []
        atomic_write_text = schema_module.atomic_write_text

        def recording_write(path: Path, data: str) -> None:
            writes.append(path)
            atomic_write_text(path, data)

        with (
            patch.object(schema_module, "atomic_write_text", side_effect=recording_write),
            resolve_config(DeployConfig.from_project(project)),
        ):
            pass

        assert writes == [project.resolve() / SCHEMA_CACHE_FILE]
        assert not (elsewhere / ".haute_cache").exists()

    def test_cache_identity_changes_when_direct_input_bytes_change(self, tmp_path):
        from haute.deploy._schema import deploy_schema_cache_fingerprint

        pq = tmp_path / "data.json"
        pq.write_text('[{"x": 1.0}]', encoding="utf-8")
        graph = _passthrough_schema_graph(pq)
        first = deploy_schema_cache_fingerprint(
            graph,
            output_node_id="out",
            input_node_ids=["src"],
            artifact_paths={},
        )

        pq.write_text('[{"renamed": "new schema"}]', encoding="utf-8")
        second = deploy_schema_cache_fingerprint(
            graph,
            output_node_id="out",
            input_node_ids=["src"],
            artifact_paths={},
        )

        assert second != first

    def test_cache_identity_changes_with_the_polars_version(self, tmp_path, monkeypatch):
        from haute.deploy._schema import deploy_schema_cache_fingerprint

        pq = tmp_path / "data.json"
        pq.write_text('[{"x": 1.0}]', encoding="utf-8")
        graph = _passthrough_schema_graph(pq)

        def fingerprint() -> str:
            return deploy_schema_cache_fingerprint(
                graph, output_node_id="out", input_node_ids=["src"], artifact_paths={}
            )

        current = fingerprint()
        monkeypatch.setattr(pl, "__version__", "9.9.9")

        assert fingerprint() != current

    def test_cache_identity_is_stable_for_input_node_order(self, tmp_path):
        from haute.deploy._schema import deploy_schema_cache_fingerprint

        pq = tmp_path / "data.json"
        pq.write_text('[{"x": 1.0}]', encoding="utf-8")
        graph = _passthrough_schema_graph(pq)

        first = deploy_schema_cache_fingerprint(
            graph,
            output_node_id="out",
            input_node_ids=["src", "other"],
            artifact_paths={},
        )
        second = deploy_schema_cache_fingerprint(
            graph,
            output_node_id="out",
            input_node_ids=["other", "src"],
            artifact_paths={},
        )

        assert second == first


# ---------------------------------------------------------------------------
# F138 — misconfigured modelScore must not serve as a silent passthrough
# ---------------------------------------------------------------------------


class TestModelScorePassthroughRejectedAtDeploy:
    @pytest.mark.parametrize(
        "config",
        [
            {"source_type": "", "output_column": "pred"},
            {"output_column": "pred"},
            {"source_type": "run", "run_id": "", "output_column": "pred"},
            {"source_type": "registered", "registered_model": "", "output_column": "pred"},
        ],
    )
    def test_unconfigured_model_score_raises(self, config):
        from haute.deploy._scorer import score_graph

        graph = _model_score_graph(config)
        with pytest.raises(DeployError, match="passthrough"):
            score_graph(
                graph=graph,
                input_df=quote_request([{"x": 1.0}]),
                input_node_ids=["src"],
                output_node_id="out",
            )

    def test_configured_run_source_does_not_trip_guard(self):
        """A node with a valid run source is NOT a passthrough — guard stays off.

        It falls through to the base builder (live MLflow load).  We only need
        to prove the deploy guard does not fire; the MLflow load itself is
        expected to fail loudly for a bogus run, and that error is emphatically
        NOT the passthrough DeployError.
        """
        from haute.deploy._scorer import score_graph

        graph = _model_score_graph(
            {
                "source_type": "run",
                "run_id": "does-not-exist",
                "artifact_path": "model.cbm",
                "output_column": "pred",
            }
        )
        with pytest.raises(Exception) as exc_info:  # noqa: PT011 - asserting NOT-a-passthrough
            score_graph(
                graph=graph,
                input_df=quote_request([{"x": 1.0}]),
                input_node_ids=["src"],
                output_node_id="out",
            )
        assert "silent identity passthrough" not in str(exc_info.value)


# ---------------------------------------------------------------------------
# F055 / F564 — validate-time scoring uses the pinned bundle, byte-identically
# ---------------------------------------------------------------------------


def _resolved_with(graph, quotes_dir, artifacts, input_schema=None):
    config = DeployConfig(
        pipeline_file=PIPELINE_FILE,
        model_name="test-model",
        test_quotes_dir=quotes_dir,
    )
    return _make_resolved(
        config=config,
        pruned_graph=graph,
        input_node_ids=["src"],
        output_node_id="out",
        artifacts=artifacts,
        # The test quotes' one column, as the sample recorded it.
        input_schema=input_schema or {"x": "Float64"},
    )


class TestScoreTestQuotesThreadsArtifacts:
    def test_forwards_bundled_artifacts_byte_identical(self, tmp_path):
        """F055/F564: score_test_quotes passes the exact bundled artifact paths.

        The forwarded mapping must equal ``{name: str(path)}`` of
        ``resolved.artifacts`` — the same source ``_container.py`` builds
        ``_artifact_paths`` from — so validate and serve load identical bytes.
        """
        from haute.deploy._validators import score_test_quotes

        quotes = tmp_path / "quotes"
        quotes.mkdir()
        (quotes / "a.json").write_text(json.dumps([{"input": {"x": 1.0}}]))

        model = tmp_path / "model.cbm"
        model.write_bytes(b"model-bytes")
        contract = tmp_path / CONTRACT_FILENAME
        contract.write_bytes(b"{}")
        artifacts = {"ms__model.cbm": model, f"ms__{CONTRACT_FILENAME}": contract}

        graph = _model_score_graph(
            {
                "source_type": "run",
                "run_id": "r1",
                "artifact_path": "model.cbm",
                "output_column": "x",
            }
        )
        resolved = _resolved_with(graph, quotes, artifacts)

        captured: dict[str, object] = {}

        def fake_score_graph(**kwargs):
            captured.update(kwargs)
            return pl.DataFrame({"x": [1.0]})

        with patch("haute.deploy._validators.score_graph", side_effect=fake_score_graph):
            score_test_quotes(resolved)

        assert captured["artifact_paths"] == {
            "ms__model.cbm": str(model),
            f"ms__{CONTRACT_FILENAME}": str(contract),
        }

    def test_validate_gate_rejects_contract_only_model_score(self, tmp_path):
        """F564: a bundled contract but NO bundled model must fail at validate.

        Before the artifacts were threaded, the misconfigured node scored as a
        silent passthrough (``status == 'ok'``).  Now the pinned contract is
        exercised and the missing-model failure surfaces at the gate.
        """
        from haute.deploy._validators import score_test_quotes

        save_contract(
            build_contract(
                features=["x"],
                feature_types={"x": "Float64"},
                categorical_features=[],
                target_name="y",
                target_type="Float64",
                task="regression",
            ),
            tmp_path / CONTRACT_FILENAME,
        )
        quotes = tmp_path / "quotes"
        quotes.mkdir()
        (quotes / "a.json").write_text(json.dumps([{"input": {"x": 1.0}}]))

        graph = _model_score_graph({"source_type": "", "output_column": "x"})
        resolved = _resolved_with(
            graph,
            quotes,
            {f"ms__{CONTRACT_FILENAME}": tmp_path / CONTRACT_FILENAME},
        )

        results = score_test_quotes(resolved)

        assert len(results) == 1
        assert results[0]["status"] == "error"
        assert "no bundled model artifact" in results[0]["error"]

    def test_validate_gate_enforces_bundled_contract_drift(self, tmp_path):
        """F055/F564: a drifting quote is blocked at validate, as at serve.

        The bundled contract declares ``x: Float64``; the Quote Input declares ``x`` a
        whole number, which the quote is read as, as the container reads a request.  With the pinned
        contract threaded in, the gate raises FeatureMismatch — the same error the
        container would raise on drift.
        """
        from haute.deploy._validators import score_test_quotes

        save_contract(
            build_contract(
                features=["x"],
                feature_types={"x": "Float64"},
                categorical_features=[],
                target_name="y",
                target_type="Float64",
                task="regression",
            ),
            tmp_path / CONTRACT_FILENAME,
        )
        quotes = tmp_path / "quotes"
        quotes.mkdir()
        # Int64 x — drifts from the contract's Float64.
        (quotes / "a.json").write_text(json.dumps([{"input": {"x": 1}}]))

        graph = _model_score_graph({"source_type": "", "output_column": "x"}, x_type="int")
        resolved = _resolved_with(
            graph,
            quotes,
            {f"ms__{CONTRACT_FILENAME}": tmp_path / CONTRACT_FILENAME},
            input_schema={"x": "Int64"},
        )

        results = score_test_quotes(resolved)

        assert len(results) == 1
        assert results[0]["status"] == "error"
        assert "contract mismatch" in results[0]["error"].lower()


class TestEditorAndPackagedScoringAgree:
    def test_dry_run_and_packaged_scoring_return_identical_rows_for_the_same_input(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from haute._output_assembler import render_output_document
        from haute.deploy._model_code import HauteModel
        from haute.deploy._pruner import find_output_node, prune_for_deploy
        from haute.deploy._scorer import score_graph
        from haute.executor import execute_graph

        use_project(tmp_path)
        input_file = tmp_path / "input.json"
        input_df = pl.DataFrame({"x": [1.5, 2.0, None], "label": ["row1", "row2", "row3"]})
        input_file.write_text(json.dumps(input_df.to_dicts()), encoding="utf-8")
        tables = [
            {
                "path": "$[:]",
                "label": "src",
                "emit": True,
                "columns": [
                    {"name": "x", "path": "$[:].x", "type": "float", "selected": True},
                    {"name": "label", "path": "$[:].label", "type": "str", "selected": True},
                ],
            }
        ]

        graph = _g(
            {
                "nodes": [
                    {
                        "id": "src",
                        "data": {
                            "label": "src",
                            "nodeType": "apiInput",
                            "config": {"path": str(input_file), "tables": tables},
                        },
                    },
                    {
                        "id": "trans",
                        "data": {
                            "label": "trans",
                            "nodeType": "polars",
                            "config": {
                                "code": "df = src.with_columns(doubled=pl.col('x') * 2.0)",
                            },
                        },
                    },
                    {
                        "id": "out",
                        "data": {
                            "label": "out",
                            "nodeType": "output",
                            "config": make_output_config(
                                ["x", "label", "doubled"], source_port="trans"
                            ),
                        },
                    },
                ],
                "edges": [
                    {"id": "e1", "source": "src", "target": "trans", "sourceHandle": "src"},
                    {"id": "e2", "source": "trans", "target": "out"},
                ],
            }
        )

        out_id = find_output_node(graph)
        pruned, _kept, _removed = prune_for_deploy(graph, out_id)

        # 1. Editor path: dry-run/preview execution, from the sample's table snapshots
        build_test_api_input_snapshots(input_file, graph.node_map["src"].data.config)
        exec_results = execute_graph(graph, target_node_id=out_id)
        assert exec_results[out_id].status == "ok"
        editor_rows = exec_results[out_id].preview

        # 2. Deploy path: score_graph
        score_df = score_graph(
            graph=pruned,
            input_df=quote_request(input_df),
            input_node_ids=["src"],
            output_node_id=out_id,
        )
        score_rows = score_df.to_dicts()

        # 3. Packaged model path: HauteModel.predict over bundled manifest
        manifest = {
            "polars_version": pl.__version__,
            "pruned_graph": pruned.model_dump(),
            "input_node_ids": ["src"],
            "output_node_id": out_id,
            "input_schema": {name: str(dtype) for name, dtype in input_df.schema.items()},
            "request_rows": {
                "multi_quote": "in_request_order",
                "refusals": [],
                "checked_lookups": [],
            },
            "artifacts": {},
        }
        manifest_path = tmp_path / "deploy_manifest.json"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

        model = HauteModel()
        ctx = MagicMock()
        ctx.artifacts = {"deploy_manifest": str(manifest_path)}
        model.load_context(ctx)

        predict_frame = pl.from_pandas(model.predict(ctx, input_df.to_pandas()))
        predict_rows = predict_frame.to_dicts()

        # JSON-safe conversion
        def to_json_safe(rows: list[dict]) -> list[dict]:
            return json.loads(json.dumps(rows))

        editor_json = to_json_safe(editor_rows)
        score_json = to_json_safe(score_rows)
        predict_json = to_json_safe(predict_rows)

        assert len(editor_json) == 3
        assert score_json == predict_json
        # The editor previews the Quote Response's document; a deployment answers with
        # the document rendered from its frame (null fields left out).
        assert (
            editor_json
            == to_json_safe(render_output_document(score_df))
            == to_json_safe(render_output_document(predict_frame))
        )
