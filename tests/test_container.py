"""Tests for the container deployment target (_container.py)."""

from __future__ import annotations

import ast
import asyncio
import dataclasses
import importlib.util
import json
import sys
import threading
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import polars as pl
import pytest
from fastapi.testclient import TestClient

from haute._project_context import context_thread
from haute._types import NodeType
from haute.deploy._config import ContainerConfig, ResolvedDeploy
from haute.deploy._container import (
    _SCORING_RUNTIME_DEPENDENCIES,
    DEFAULT_QUOTE_REQUEST_BODY_LIMIT_BYTES,
    DEFAULT_QUOTE_RESPONSE_ROW_LIMIT,
    ContainerBuildResult,
    _check_docker_available,
    _docker_push,
    _extra_deps_by_artifact,
    _generate_app_source,
    _generate_dockerfile,
    _git_sha_short,
    _pinned_dockerfile_deps,
    _validate_base_image,
    _validate_model_name,
    build_and_push_image,
    deploy_to_container,
    deploy_to_platform_container,
)
from haute.deploy._mlflow import DeployResult
from haute.deploy._request_limits import (
    DEPLOY_QUOTE_REQUEST_BODY_LIMIT_BYTES_ENV,
    DEPLOY_QUOTE_REQUEST_BODY_LIMIT_MB_ENV,
    RequestBodyHeaderError,
    RequestBodyLimitError,
    deploy_quote_request_body_limit_bytes,
    read_limited_json_body,
)
from haute.deploy._utils import build_manifest as _build_manifest
from haute.errors import DeployError
from haute.graph_utils import GraphNode, NodeData, PipelineGraph
from tests._deploy_helpers import make_resolved_deploy
from tests._project import use_project

# Container builds pin price-contour from the package index; see the fixture.
pytestmark = pytest.mark.usefixtures("released_price_contour")

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _make_resolved(
    artifacts: dict[str, Path] | None = None,
    container: ContainerConfig | None = None,
    model_name: str = "test-model",
    target: str = "container",
    project_root: Path | None = None,
) -> ResolvedDeploy:
    """Build a minimal ResolvedDeploy for container unit tests.

    Delegates to the shared helper with container-specific defaults.
    ``ContainerConfig`` uses a patch-pinned base image so the post-init
    check in ``DeployConfig`` accepts the target-``container`` config;
    tests that exercise image validation itself pass an explicit
    ``container=ContainerConfig(base_image=...)`` override.
    """
    return make_resolved_deploy(
        pipeline_file=Path("main.py"),
        model_name=model_name,
        target=target,
        container=container or ContainerConfig(base_image="python:3.11.9-slim"),
        pruned_graph=PipelineGraph(nodes=[GraphNode(id="n1", data=NodeData(label="n1"))]),
        artifacts=artifacts or {},
        input_schema={"age": "int", "region": "str"},
        output_schema={"premium": "float"},
        removed_node_ids=["exposure"],
        **({} if project_root is None else {"project_root": project_root}),
    )


def _load_generated_app(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    result_df: pl.DataFrame,
    *,
    artifacts: dict[str, str] | None = None,
    commit: str | None = None,
):
    manifest = {
        **({} if commit is None else {"commit": commit}),
        "pruned_graph": PipelineGraph(
            nodes=[GraphNode(id="quotes", data=NodeData(label="quotes"))],
            edges=[],
        ).model_dump(mode="json"),
        "input_node_ids": ["quotes"],
        "output_node_id": "quotes",
        # The quotes these tests send: {"age": 30}.
        "input_schema": {"age": "Int64"},
        "request_rows": {"multi_quote": "in_request_order", "refusals": [], "checked_lookups": []},
        "artifacts": artifacts or {},
        "output_fields": None,
    }
    (tmp_path / "deploy_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    app_path = tmp_path / "app.py"
    app_path.write_text(_generate_app_source("motor", 8080), encoding="utf-8")

    def fake_score_graph(**kwargs):
        execution_context = kwargs.get("execution_context")
        if execution_context is not None:
            with execution_context.stage("deploy_collect", node_id="quotes"):
                pass
        return result_df

    monkeypatch.setattr("haute.deploy._scorer.score_graph", fake_score_graph)
    module_name = f"_haute_generated_app_{tmp_path.name}"
    spec = importlib.util.spec_from_file_location(module_name, app_path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
        return module
    finally:
        sys.modules.pop(module_name, None)


class _FakeRequest:
    def __init__(self, *, headers: dict[str, str] | None = None, chunks: list[bytes]):
        self.headers = headers or {}
        self.chunks = chunks
        self.yielded_chunks = 0

    async def stream(self):
        for chunk in self.chunks:
            self.yielded_chunks += 1
            yield chunk


#: The answer to a body that is neither a quote nor an array of quotes.
_NOT_RECORDS = {
    "error_code": "quote_request_not_records",
    "error": "Expected a JSON object or array of objects.",
}

# haute's own dependency marker: the CPU-only XGBoost build except on macOS.
_EXPECTED_XGBOOST = "xgboost" if sys.platform == "darwin" else "xgboost-cpu"


def _runtime_roots(resolved: ResolvedDeploy) -> tuple[list[str], str]:
    """The roots a scoring image's runtime lock resolves, and its haute requirement."""
    haute, *roots = _pinned_dockerfile_deps(resolved)
    return roots, haute


# ---------------------------------------------------------------------------
# Validation - base image
# ---------------------------------------------------------------------------


class TestValidateBaseImage:
    @pytest.mark.parametrize(
        "image",
        [
            "python:3.11-slim",
            "docker.io/myrepo/image:v1",
            "ghcr.io/org/img:latest",
            "registry.example.com:5000/app:1.0",
            "ubuntu",
            "nvidia/cuda:12.0-base",
        ],
    )
    def test_valid_images_accepted(self, image: str) -> None:
        _validate_base_image(image)

    @pytest.mark.parametrize(
        "image",
        [
            "python:3.11 slim",
            "image\ninjection",
            "img|cat",
            "img'quote",
            'img"double',
            "img;rm -rf /",
            "img`whoami`",
            "img$HOME",
            "img&bg",
        ],
    )
    def test_rejects_shell_metacharacters(self, image: str) -> None:
        with pytest.raises(ValueError, match="Invalid base_image"):
            _validate_base_image(image)

    def test_rejects_empty_string(self) -> None:
        with pytest.raises(ValueError, match="Invalid base_image"):
            _validate_base_image("")

    def test_rejects_very_long_image_name(self) -> None:
        long_name = "a" * 10_000
        _validate_base_image(long_name)

    def test_rejects_whitespace_only(self) -> None:
        with pytest.raises(ValueError, match="Invalid base_image"):
            _validate_base_image("   ")


# ---------------------------------------------------------------------------
# Validation - model name
# ---------------------------------------------------------------------------


class TestValidateModelName:
    @pytest.mark.parametrize(
        "name",
        [
            "motor",
            "motor-pricing",
            "pricing_v1",
            "model123",
            "A-B-C",
        ],
    )
    def test_valid_names_accepted(self, name: str) -> None:
        _validate_model_name(name)

    @pytest.mark.parametrize(
        "name",
        [
            "has space",
            "has.dot",
            "has/slash",
            "has\\backslash",
            "has@at",
            "has!bang",
            "has$dollar",
            "has;semi",
        ],
    )
    def test_rejects_special_characters(self, name: str) -> None:
        with pytest.raises(ValueError, match="Invalid model_name"):
            _validate_model_name(name)

    def test_rejects_empty_string(self) -> None:
        with pytest.raises(ValueError, match="Invalid model_name"):
            _validate_model_name("")

    def test_rejects_whitespace_only(self) -> None:
        with pytest.raises(ValueError, match="Invalid model_name"):
            _validate_model_name("  ")


# ---------------------------------------------------------------------------
# App generation
# ---------------------------------------------------------------------------


class TestGenerateAppSource:
    def test_produces_valid_python(self) -> None:
        source = _generate_app_source("motor", 8080)
        ast.parse(source)

    def test_contains_health_endpoint(self) -> None:
        source = _generate_app_source("motor", 8080)
        assert "/health" in source
        assert '"memory_enforcement": "admission_rss_best_effort"' in source

    def test_contains_quote_endpoint(self) -> None:
        source = _generate_app_source("motor", 8080)
        assert "/quote" in source

    def test_embeds_model_name(self) -> None:
        source = _generate_app_source("motor-pricing", 9000)
        assert "motor-pricing" in source

    def test_imports_score_graph(self) -> None:
        source = _generate_app_source("m", 8080)
        # The names the app binds from the scorer, however the import is laid out.
        scorer_import = source[source.index("from haute.deploy._scorer import") :].split(")", 1)[0]
        for name in (
            "QuoteRequest",
            "admit_deploy_execution",
            "score_graph",
            "score_graph_lazy",
        ):
            assert name in scorer_import
        assert "from fastapi.responses import JSONResponse, StreamingResponse" in source
        assert "bounded_collect_batches" in source
        assert "from haute._execution_context import" in source
        assert "ExecutionCancelledError" in source
        assert "ExecutionMemoryLimitExceededError" in source
        assert "from haute.errors import" in source
        assert "BoundedMemoryUnsupportedError" in source
        assert "HauteError" in source
        assert "is_public_contract_error" in source
        assert "read_limited_json_body" in source
        assert "RequestBodyLimitError" in source
        assert "await request.json()" not in source
        assert 'operation="deploy_quote"' in source
        assert "row_count=row_count" in source
        assert "execution_context=execution_context" in source

    def test_resolves_manifest_artifacts_relative_to_manifest(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        artifact_dir = tmp_path / "artifacts"
        artifact_dir.mkdir()
        artifact = artifact_dir / "lookup.parquet"
        artifact.write_bytes(b"artifact")
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        use_project(elsewhere)

        module = _load_generated_app(
            tmp_path,
            monkeypatch,
            pl.DataFrame({"premium": [1.0]}),
            artifacts={"lookup": "artifacts/lookup.parquet"},
        )

        assert Path(module._artifact_paths["lookup"]) == artifact.resolve()

    def test_quote_admits_before_polars_dataframe_materialisation(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from haute._execution_admission import ExecutionAdmissionError
        from haute._execution_context import ExecutionProfile

        module = _load_generated_app(
            tmp_path,
            monkeypatch,
            pl.DataFrame({"premium": [100.0]}),
        )
        admission_error = ExecutionAdmissionError(
            "deploy_quote",
            profile=ExecutionProfile.DEPLOY_BATCH,
            memory_limit_bytes=512,
            rss_at_admission_bytes=600,
            process_rss_limit_bytes=512,
            reason="process_rss_limit_exceeded",
        )
        captured: dict[str, object] = {}

        def reject_admission(*, operation: str, row_count: int, profile=None):
            captured["operation"] = operation
            captured["row_count"] = row_count
            raise admission_error

        def fail_dataframe(*_args, **_kwargs):
            raise AssertionError("Polars DataFrame should not be built before admission")

        monkeypatch.setattr(module, "admit_deploy_execution", reject_admission)
        monkeypatch.setattr(
            "haute.deploy._scorer.admit_deploy_execution",
            reject_admission,
        )
        monkeypatch.setattr(module.pl, "DataFrame", fail_dataframe)

        response = TestClient(module.app).post("/quote", json=[{"age": 30}, {"age": 31}])

        assert response.status_code == 507
        assert response.json()["error_code"] == "memory_limit"
        assert response.json()["profile"] == "deploy_batch"
        assert captured == {"operation": "deploy_quote", "row_count": 2}

    @pytest.mark.parametrize(
        ("body", "expected_status", "expected_content"),
        [
            (
                b"{not json",
                422,
                {
                    "error_code": "invalid_json",
                    "operation": "deploy_quote",
                    "reason": "invalid_json",
                },
            ),
            (
                b'"not an object"',
                400,
                _NOT_RECORDS,
            ),
            (
                b"123",
                400,
                _NOT_RECORDS,
            ),
            (
                b"null",
                400,
                _NOT_RECORDS,
            ),
            (
                b"[]",
                200,
                None,
            ),
        ],
    )
    def test_quote_rejects_malformed_json_and_non_record_payloads(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        body: bytes,
        expected_status: int,
        expected_content: dict[str, object] | None,
    ) -> None:
        mock_score = MagicMock(return_value=pl.DataFrame({"premium": []}))
        module = _load_generated_app(
            tmp_path,
            monkeypatch,
            pl.DataFrame({"premium": [100.0]}),
        )
        monkeypatch.setattr(module, "score_graph", mock_score)

        response = TestClient(module.app).post(
            "/quote",
            content=body,
            headers={"content-type": "application/json"},
        )

        assert response.status_code == expected_status
        if expected_status == 422:
            data = response.json()
            assert data["error_code"] == "invalid_json"
            assert data["reason"] == "invalid_json"
            assert "traceback" not in response.text.lower()
            mock_score.assert_not_called()
        elif expected_status == 400:
            data = response.json()
            assert data == expected_content
            mock_score.assert_not_called()
        elif expected_status == 200:
            data = response.json()
            assert data["rows"] == []
            assert data["row_count"] == 0
            mock_score.assert_called_once()

    def test_quote_maps_runtime_memory_failure_to_typed_507(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from haute._execution_context import ExecutionMemoryLimitExceededError

        module = _load_generated_app(
            tmp_path,
            monkeypatch,
            pl.DataFrame({"premium": [100.0]}),
        )
        memory_error = ExecutionMemoryLimitExceededError(
            "deploy_quote",
            rss_bytes=600,
            limit_bytes=512,
            baseline_rss_bytes=1,
            rss_limit_bytes=513,
        )

        def fail_score_graph(**_kwargs):
            raise memory_error

        monkeypatch.setattr(module, "score_graph", fail_score_graph)

        response = TestClient(module.app).post("/quote", json={"age": 30})

        assert response.status_code == 507
        assert response.json()["error_code"] == "memory_limit"
        assert response.json()["operation"] == "deploy_quote"
        assert response.json()["reason"] == "rss_exceeds_memory_limit"

    def test_quote_maps_bounded_streaming_failure_to_actionable_422(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from haute.errors import BoundedMemoryUnsupportedError

        module = _load_generated_app(
            tmp_path,
            monkeypatch,
            pl.DataFrame({"premium": [100.0]}),
        )

        def fail_score_graph(**_kwargs):
            raise BoundedMemoryUnsupportedError("Bounded streaming sink failed", path="sink")

        monkeypatch.setattr(module, "score_graph", fail_score_graph)

        response = TestClient(module.app).post("/quote", json={"age": 30})

        assert response.status_code == 422
        assert response.json()["error_code"] == "bounded_streaming_unsupported"
        assert "Bounded streaming sink failed" in response.json()["detail"]

    def test_quote_maps_public_preamble_failure_to_stable_422(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from haute.errors import PreambleError

        module = _load_generated_app(tmp_path, monkeypatch, pl.DataFrame({"premium": [100.0]}))
        error = PreambleError("invalid preamble", source_line=7)
        monkeypatch.setattr(module, "score_graph", lambda **_kwargs: (_ for _ in ()).throw(error))

        response = TestClient(module.app).post("/quote", json={"age": 30})

        assert response.status_code == 422
        assert response.json() == error.to_payload()

    def test_quote_maps_cancellation_to_typed_response(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from haute._execution_context import ExecutionCancelledError

        module = _load_generated_app(
            tmp_path,
            monkeypatch,
            pl.DataFrame({"premium": [100.0]}),
        )

        def fail_score_graph(**_kwargs):
            raise ExecutionCancelledError("deploy_quote", job_id="job-1")

        monkeypatch.setattr(module, "score_graph", fail_score_graph)

        response = TestClient(module.app).post("/quote", json={"age": 30})

        assert response.status_code == 499
        assert response.json()["error_code"] == "execution_cancelled"
        assert response.json()["operation"] == "deploy_quote"
        assert response.json()["job_id"] == "job-1"

    def test_quote_unexpected_score_failure_is_not_laundered_as_validation(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        module = _load_generated_app(
            tmp_path,
            monkeypatch,
            pl.DataFrame({"premium": [100.0]}),
        )

        def fail_score_graph(**_kwargs):
            raise RuntimeError("corrupt model artifact")

        monkeypatch.setattr(module, "score_graph", fail_score_graph)

        response = TestClient(module.app, raise_server_exceptions=False).post(
            "/quote",
            json={"age": 30},
        )

        assert response.status_code == 500
        body = response.json()
        assert body["error_code"] == "deploy_internal_error"
        assert body != {"error": "Validation error"}

    def test_a_500_names_its_request_id_and_never_the_exception_text(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """DEP-R15: the envelope carries an id the log line carries too, not the detail."""
        module = _load_generated_app(
            tmp_path,
            monkeypatch,
            pl.DataFrame({"premium": [100.0]}),
        )

        def fail_score_graph(**_kwargs):
            raise RuntimeError("cannot open /srv/models/motor/secret_model.cbm")

        monkeypatch.setattr(module, "score_graph", fail_score_graph)
        client = TestClient(module.app, raise_server_exceptions=False)

        with caplog.at_level("ERROR", logger="haute.deploy.container"):
            failed = client.post("/quote", json={"age": 30})
        healthy = client.get("/health")

        assert failed.status_code == 500
        body = failed.json()
        assert "/srv/models" not in failed.text
        assert body["error_code"] == "deploy_internal_error"
        assert body["request_id"] == failed.headers["X-Request-ID"]
        [record] = caplog.records
        assert body["request_id"] in record.getMessage()
        assert "/srv/models/motor/secret_model.cbm" in str(record.exc_info[1])
        # Every response names its request; each request gets its own id.
        assert healthy.headers["X-Request-ID"] not in {"", body["request_id"]}

    @pytest.mark.parametrize(
        "commit", ["4f2a9c1d" * 5, None], ids=["built in a checkout", "built outside one"]
    )
    def test_health_names_the_commit_the_image_was_built_from(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, commit: str | None
    ) -> None:
        """The plain Docker target pushes an image and starts nothing, so the service a
        smoke test reaches may still be the release before. The image says which commit
        it is, and `haute smoke` holds that to the commit checked out."""
        module = _load_generated_app(
            tmp_path, monkeypatch, pl.DataFrame({"premium": [100.0]}), commit=commit
        )

        health = TestClient(module.app).get("/health").json()

        assert "commit" in health
        assert health["commit"] == commit

    def test_a_failure_no_route_handles_is_the_correlated_500(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """DEP-R15: an exception escaping the route still names its request id."""
        module = _load_generated_app(tmp_path, monkeypatch, pl.DataFrame({"premium": [100.0]}))

        def broken_request(*_args, **_kwargs):
            """The request handed to the scorer, failing as no route handles."""
            raise RuntimeError("request builder broke at /srv/haute/app.py")

        monkeypatch.setattr(module, "QuoteRequest", broken_request)
        client = TestClient(module.app, raise_server_exceptions=False)

        with caplog.at_level("ERROR", logger="haute.deploy.container"):
            failed = client.post("/quote", json={"age": 30})

        assert failed.status_code == 500
        assert "/srv/haute" not in failed.text
        body = failed.json()
        assert body["error_code"] == "deploy_internal_error"
        assert body["request_id"] == failed.headers["X-Request-ID"]
        [record] = caplog.records
        assert record.getMessage() == f"deploy_request_failed request_id={body['request_id']}"

    @pytest.mark.parametrize(
        ("body", "recurses_out"),
        [
            (b'{"age": ' + b"9" * 4400 + b"}", False),
            (b"[" * 100_000 + b"]" * 100_000, True),
        ],
        ids=["integer-past-the-digit-limit", "nesting-past-the-recursion-limit"],
    )
    def test_json_python_cannot_read_is_an_invalid_json_422(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: bytes, recurses_out: bool
    ) -> None:
        """Where Python's reader gives up on nesting differs by version: at its recursion
        limit before 3.14, and from 3.14 at the stack it has left, where a Linux process
        reads these 100,000 levels. So the reader is made to recurse out on this body, as it
        does at its real limit, whatever the version."""
        module = _load_generated_app(tmp_path, monkeypatch, pl.DataFrame({"premium": [100.0]}))
        if recurses_out:
            loads = json.loads

            def recursing(raw: Any, *args: Any, **kwargs: Any) -> Any:
                if raw == body:
                    raise RecursionError("maximum recursion depth exceeded while decoding")
                return loads(raw, *args, **kwargs)

            monkeypatch.setattr(json, "loads", recursing)

        response = TestClient(module.app).post(
            "/quote", content=body, headers={"Content-Type": "application/json"}
        )

        assert response.status_code == 422
        assert response.json()["error_code"] == "invalid_json"
        assert response.headers["X-Request-ID"]

    def test_quote_rejects_oversized_content_length_before_json_materialisation(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv(DEPLOY_QUOTE_REQUEST_BODY_LIMIT_BYTES_ENV, "8")
        module = _load_generated_app(
            tmp_path,
            monkeypatch,
            pl.DataFrame({"premium": [100.0]}),
        )

        def fail_admission(*_args, **_kwargs):
            raise AssertionError("admission should not run for oversized bodies")

        def fail_dataframe(*_args, **_kwargs):
            raise AssertionError("Polars DataFrame should not be built for oversized bodies")

        monkeypatch.setattr(module, "admit_deploy_execution", fail_admission)
        monkeypatch.setattr(module.pl, "DataFrame", fail_dataframe)

        response = TestClient(module.app, raise_server_exceptions=False).post(
            "/quote",
            content=b'{"age":30}',
            headers={"content-type": "application/json"},
        )

        assert response.status_code == 413
        assert response.json() == {
            "error_code": "request_body_too_large",
            "operation": "deploy_quote",
            "max_request_body_bytes": 8,
            "content_length_bytes": len(b'{"age":30}'),
            "observed_request_body_bytes": len(b'{"age":30}'),
            "reason": "content_length_exceeds_limit",
        }

    def test_quote_accepts_content_length_at_configured_limit(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        body = b'{"age":30}'
        monkeypatch.setenv(DEPLOY_QUOTE_REQUEST_BODY_LIMIT_BYTES_ENV, str(len(body)))
        module = _load_generated_app(
            tmp_path,
            monkeypatch,
            pl.DataFrame({"premium": [100.0]}),
        )

        response = TestClient(module.app).post(
            "/quote",
            content=body,
            headers={"content-type": "application/json"},
        )

        assert response.status_code == 200
        assert response.json()["rows"] == [{"premium": 100.0}]

    def test_invalid_quote_request_body_limit_config_fails_loudly(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv(DEPLOY_QUOTE_REQUEST_BODY_LIMIT_BYTES_ENV, "0")

        with pytest.raises(RuntimeError, match=DEPLOY_QUOTE_REQUEST_BODY_LIMIT_BYTES_ENV):
            _load_generated_app(
                tmp_path,
                monkeypatch,
                pl.DataFrame({"premium": [100.0]}),
            )

    def test_default_quote_request_body_limit_is_embedded(self) -> None:
        source = _generate_app_source("motor", 8080)
        assert DEFAULT_QUOTE_REQUEST_BODY_LIMIT_BYTES == 8 * 1024 * 1024
        assert "deploy_quote_request_body_limit_bytes()" in source

    def test_request_body_limit_config_bytes_wins_over_mb(self) -> None:
        assert (
            deploy_quote_request_body_limit_bytes(
                {
                    DEPLOY_QUOTE_REQUEST_BODY_LIMIT_BYTES_ENV: "9",
                    DEPLOY_QUOTE_REQUEST_BODY_LIMIT_MB_ENV: "99",
                }
            )
            == 9
        )

    def test_request_body_limit_config_supports_mb(self) -> None:
        assert (
            deploy_quote_request_body_limit_bytes({DEPLOY_QUOTE_REQUEST_BODY_LIMIT_MB_ENV: "2"})
            == 2 * 1024 * 1024
        )

    @pytest.mark.parametrize("raw", ["0", "-1", "abc"])
    def test_request_body_limit_config_invalid_values_fail_loudly(self, raw: str) -> None:
        with pytest.raises(RuntimeError, match=DEPLOY_QUOTE_REQUEST_BODY_LIMIT_BYTES_ENV):
            deploy_quote_request_body_limit_bytes({DEPLOY_QUOTE_REQUEST_BODY_LIMIT_BYTES_ENV: raw})

    @pytest.mark.asyncio
    async def test_limited_json_reader_rejects_oversized_content_length_before_stream(
        self,
    ) -> None:
        request = _FakeRequest(headers={"content-length": "9"}, chunks=[b'{"age":30}'])

        with pytest.raises(RequestBodyLimitError) as exc_info:
            await read_limited_json_body(
                request,
                operation="deploy_quote",
                limit_bytes=8,
            )

        assert request.yielded_chunks == 0
        assert exc_info.value.to_payload() == {
            "error_code": "request_body_too_large",
            "operation": "deploy_quote",
            "max_request_body_bytes": 8,
            "content_length_bytes": 9,
            "observed_request_body_bytes": 9,
            "reason": "content_length_exceeds_limit",
        }

    @pytest.mark.asyncio
    async def test_limited_json_reader_rejects_stream_without_content_length_at_limit(
        self,
    ) -> None:
        request = _FakeRequest(headers={}, chunks=[b'{"ag', b'e":30}'])

        with pytest.raises(RequestBodyLimitError) as exc_info:
            await read_limited_json_body(
                request,
                operation="deploy_quote",
                limit_bytes=8,
            )

        assert request.yielded_chunks == 2
        assert exc_info.value.to_payload() == {
            "error_code": "request_body_too_large",
            "operation": "deploy_quote",
            "max_request_body_bytes": 8,
            "content_length_bytes": None,
            "observed_request_body_bytes": 10,
            "reason": "stream_exceeds_limit",
        }

    @pytest.mark.parametrize(
        ("raw", "reason"),
        [("not-an-int", "invalid_content_length"), ("-1", "negative_content_length")],
    )
    @pytest.mark.asyncio
    async def test_limited_json_reader_rejects_invalid_content_length(
        self,
        raw: str,
        reason: str,
    ) -> None:
        request = _FakeRequest(headers={"content-length": raw}, chunks=[b'{"age":30}'])

        with pytest.raises(RequestBodyHeaderError) as exc_info:
            await read_limited_json_body(
                request,
                operation="deploy_quote",
                limit_bytes=20,
            )

        assert request.yielded_chunks == 0
        assert exc_info.value.to_payload() == {
            "error_code": "invalid_request_body_header",
            "operation": "deploy_quote",
            "header": "content-length",
            "content_length_header": raw,
            "reason": reason,
        }

    @pytest.mark.parametrize(
        "row_count",
        [
            1,
            DEFAULT_QUOTE_RESPONSE_ROW_LIMIT - 1,
            DEFAULT_QUOTE_RESPONSE_ROW_LIMIT,
            DEFAULT_QUOTE_RESPONSE_ROW_LIMIT + 1,
            10 * DEFAULT_QUOTE_RESPONSE_ROW_LIMIT,
        ],
    )
    def test_quote_response_uses_stable_envelope_at_limit_boundaries(
        self,
        row_count: int,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        module = _load_generated_app(
            tmp_path,
            monkeypatch,
            pl.DataFrame({"premium": list(range(row_count))}),
        )
        original_iter_rows = pl.DataFrame.iter_rows
        serialized_heights: list[int] = []

        def guarded_iter_rows(self: pl.DataFrame, *args, **kwargs):
            serialized_heights.append(self.height)
            if self.height > DEFAULT_QUOTE_RESPONSE_ROW_LIMIT:
                raise AssertionError("quote response serialized more rows than the limit")
            return original_iter_rows(self, *args, **kwargs)

        monkeypatch.setattr(pl.DataFrame, "iter_rows", guarded_iter_rows)

        response = TestClient(module.app).post("/quote", json=[{"age": 30}])

        assert response.status_code == 200
        body = response.json()
        expected_returned_rows = min(row_count, DEFAULT_QUOTE_RESPONSE_ROW_LIMIT)
        assert set(body) == {
            "rows",
            "row_count",
            "returned_rows",
            "truncated",
            "limit",
            "execution_metrics",
        }
        assert body["row_count"] == row_count
        assert body["returned_rows"] == expected_returned_rows
        assert body["limit"] == DEFAULT_QUOTE_RESPONSE_ROW_LIMIT
        assert body["truncated"] is (row_count > DEFAULT_QUOTE_RESPONSE_ROW_LIMIT)
        assert body["execution_metrics"]["operation"] == "deploy_quote"
        assert body["execution_metrics"]["profile"] in {"deploy_live", "deploy_batch"}
        assert "deploy_collect" in body["execution_metrics"]["stage_elapsed_ms"]
        assert body["execution_metrics"]["stage_count"] >= 1
        assert len(body["rows"]) == expected_returned_rows
        assert body["rows"][0] == {"premium": 0}
        assert body["rows"][-1] == {"premium": expected_returned_rows - 1}
        assert serialized_heights == [expected_returned_rows]

    def test_quote_response_uses_stable_empty_envelope_for_zero_rows(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        module = _load_generated_app(
            tmp_path,
            monkeypatch,
            pl.DataFrame({"premium": pl.Series([], dtype=pl.Int64)}),
        )

        response = TestClient(module.app).post("/quote", json=[])

        assert response.status_code == 200
        assert response.json() == {
            "rows": [],
            "row_count": 0,
            "returned_rows": 0,
            "truncated": False,
            "limit": DEFAULT_QUOTE_RESPONSE_ROW_LIMIT,
            "execution_metrics": response.json()["execution_metrics"],
        }
        assert response.json()["execution_metrics"]["operation"] == "deploy_quote"

    def test_quote_streams_ndjson_when_requested(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        module = _load_generated_app(
            tmp_path,
            monkeypatch,
            pl.DataFrame({"premium": [999.0]}),
        )
        cleanup_calls: list[bool] = []

        def fail_score_graph(**_kwargs):
            raise AssertionError("NDJSON path should not collect through score_graph")

        def fake_score_graph_lazy(**kwargs):
            return SimpleNamespace(
                lazy_frame=pl.DataFrame({"premium": [1.5, 2.5]}).lazy(),
                execution_context=kwargs["execution_context"],
                cleanup=lambda *, preserve_primary_error: cleanup_calls.append(
                    preserve_primary_error
                ),
            )

        monkeypatch.setattr(module, "score_graph", fail_score_graph)
        monkeypatch.setattr(module, "score_graph_lazy", fake_score_graph_lazy)

        response = TestClient(module.app).post(
            "/quote",
            json=[{"age": 30}],
            headers={"accept": "application/x-ndjson"},
        )

        assert response.status_code == 200
        assert response.headers["content-type"].startswith("application/x-ndjson")
        assert [json.loads(line) for line in response.text.splitlines()] == [
            {"premium": 1.5},
            {"premium": 2.5},
        ]
        assert cleanup_calls == [False]

    def test_ndjson_scoring_failure_returns_logged_500(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        module = _load_generated_app(
            tmp_path,
            monkeypatch,
            pl.DataFrame({"premium": [999.0]}),
        )
        cleanup_calls: list[bool] = []

        def fake_score_graph_lazy(**kwargs):
            return SimpleNamespace(
                lazy_frame=pl.DataFrame({"premium": [1.5, 2.5]}).lazy(),
                execution_context=kwargs["execution_context"],
                cleanup=lambda *, preserve_primary_error: cleanup_calls.append(
                    preserve_primary_error
                ),
            )

        def failing_batches(*_args, **_kwargs):
            yield pl.DataFrame({"premium": [1.5]})
            raise RuntimeError("late stream failure")

        monkeypatch.setattr(module, "score_graph_lazy", fake_score_graph_lazy)
        monkeypatch.setattr(module, "bounded_collect_batches", failing_batches)
        log_failure = MagicMock()
        monkeypatch.setattr(module.logger, "exception", log_failure)

        response = TestClient(module.app).post(
            "/quote",
            json=[{"age": 30}],
            headers={"accept": "application/x-ndjson"},
        )

        assert response.status_code == 500
        assert response.json()["error_code"] == "deploy_internal_error"
        assert "late stream failure" not in response.text
        assert cleanup_calls == [True]
        log_failure.assert_called_once_with(
            "%s request_id=%s", "deploy_quote_failed", response.json()["request_id"]
        )

    def test_ndjson_materialization_runs_off_event_loop(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        module = _load_generated_app(
            tmp_path,
            monkeypatch,
            pl.DataFrame({"premium": [999.0]}),
        )
        cleanup_calls: list[bool] = []

        def fake_score_graph_lazy(**kwargs):
            return SimpleNamespace(
                lazy_frame=pl.DataFrame({"premium": [1.5]}).lazy(),
                execution_context=kwargs["execution_context"],
                cleanup=lambda *, preserve_primary_error: cleanup_calls.append(
                    preserve_primary_error
                ),
            )

        materialize_thread_ids: list[int] = []
        materialize = module._materialize_quote_ndjson

        def tracked_materialize(plan):
            materialize_thread_ids.append(threading.get_ident())
            return materialize(plan)

        monkeypatch.setattr(module, "score_graph_lazy", fake_score_graph_lazy)
        monkeypatch.setattr(module, "_materialize_quote_ndjson", tracked_materialize)

        async def exercise_quote() -> tuple[int, bytes]:
            event_loop_thread_id = threading.get_ident()
            response = await module.quote(
                _FakeRequest(
                    headers={"accept": "application/x-ndjson"},
                    chunks=[b'[{"age": 30}]'],
                )
            )
            body = b""
            async for chunk in response.body_iterator:
                body += chunk if isinstance(chunk, bytes) else chunk.encode("utf-8")
            return event_loop_thread_id, body

        event_loop_thread_id, body = asyncio.run(exercise_quote())

        assert materialize_thread_ids
        assert materialize_thread_ids[0] != event_loop_thread_id
        assert json.loads(body) == {"premium": 1.5}
        assert cleanup_calls == [False]


# ---------------------------------------------------------------------------
# Dockerfile generation
# ---------------------------------------------------------------------------


class TestGenerateDockerfile:
    def test_selects_strict_server_memory_policy(self) -> None:
        df = _generate_dockerfile("python:3.11-slim", 8080, _make_resolved())

        assert "ENV HAUTE_EXECUTION_MEMORY_POLICY=strict_server" in df

    def test_keeps_polars_spilling_off_and_inside_the_container(self) -> None:
        df = _generate_dockerfile("python:3.11-slim", 8080, _make_resolved())

        assert "ENV POLARS_OOC_MEMORY_BUDGET_FRACTION=1000000\n" in df
        assert "ENV POLARS_OOC_SPILL_DIR=/app/.haute_cache/polars-spill\n" in df
        assert "ENV POLARS_UNKNOWN_EXTENSION_TYPE_BEHAVIOR=load_as_storage\n" in df

    def test_default_base_image(self) -> None:
        resolved = _make_resolved()
        df = _generate_dockerfile("python:3.11-slim", 8080, resolved)
        assert df.startswith("FROM python:3.11-slim")

    def test_installs_the_odbc_drivers_libraries_only_for_a_sqlserver_quote_store(self) -> None:
        # A release whose quote store is on SQL Server connects through the ODBC Driver 18
        # inside mssql-python's wheels, which loads these from the base image's distribution:
        # no repository of Microsoft's, and no licence to accept.
        df = _generate_dockerfile("python:3.11-slim", 8080, _make_resolved(), sqlserver_odbc=True)

        assert (
            "apt-get install -y --no-install-recommends \\\n    libltdl7 libkrb5-3 libgssapi-krb5-2"
            in df
        )
        assert "packages.microsoft.com" not in df
        assert "ACCEPT_EULA" not in df
        # Each step continues the one RUN, and the libraries are in before the Python runtime.
        assert "RUN apt-get update \\\n && apt-get install" in df
        assert df.index("libltdl7") < df.index("RUN pip install")
        assert "libltdl7" not in _generate_dockerfile("python:3.11-slim", 8080, _make_resolved())

    def test_custom_port(self) -> None:
        resolved = _make_resolved()
        df = _generate_dockerfile("python:3.11-slim", 9090, resolved)
        assert "EXPOSE 9090" in df
        assert '"9090"' in df

    def test_installs_the_bundles_locks_by_hash_and_checks_the_runtime(self) -> None:
        """DEP-R09: the image resolves nothing; it installs the locks and checks them."""
        df = _generate_dockerfile("python:3.11-slim", 8080, _make_resolved())

        installs = [line for line in df.splitlines() if line.startswith("RUN pip install")]
        assert installs == [
            "RUN pip install --no-cache-dir --no-deps --require-hashes --only-binary :all: \\",
            "RUN pip install --no-cache-dir --no-deps --require-hashes -r haute.lock",
        ]
        assert "    -r requirements.lock\n" in df
        assert "COPY requirements.lock haute.lock dependency_lock.json ./\n" in df
        check = "RUN python -m haute.deploy._runtime_check dependency_lock.json\n"
        assert df.index(check) > df.index("-r haute.lock")

    def test_pins_core_runtime_dependencies(self) -> None:
        deps, haute = _runtime_roots(_make_resolved())

        assert haute == f"haute=={version('haute')}"
        assert f"polars=={version('polars')}" in deps
        assert f"fastapi=={version('fastapi')}" in deps
        assert "polars" not in deps
        assert "fastapi" not in deps

    def test_installs_haute_without_its_dependencies_and_the_scoring_runtime_only(
        self,
    ) -> None:
        # DEP-R02: haute's own dependencies bring the assistant, tuning, editor
        # and MLflow stacks; the image installs haute --no-deps plus a locked
        # scoring runtime instead.
        deps, haute = _runtime_roots(_make_resolved())
        names = {dep.split("==")[0].split("[")[0] for dep in deps}

        assert haute == f"haute=={version('haute')}"
        assert names == {name for name, _ in _SCORING_RUNTIME_DEPENDENCIES}
        assert not names & {"anthropic", "openai", "optuna", "libcst", "mlflow", "tomlkit"}

    @pytest.mark.parametrize("source_type", ["run", "registered", "file"])
    def test_no_optimiser_apply_adds_mlflow(self, source_type: str) -> None:
        # An optimiser result chosen from MLflow is bundled when the bundle is built, so
        # nothing a served graph reads comes from MLflow and no image installs it.
        resolved = make_resolved_deploy(
            pipeline_file=Path("main.py"),
            target="container",
            container=ContainerConfig(base_image="python:3.11.9-slim"),
            pruned_graph=PipelineGraph(
                nodes=[
                    GraphNode(
                        id="apply",
                        data=NodeData(
                            label="apply",
                            nodeType=NodeType.OPTIMISER_APPLY,
                            config={"source_type": source_type},
                        ),
                    )
                ]
            ),
        )

        deps, _haute = _runtime_roots(resolved)

        assert not any(dep.startswith("mlflow") for dep in deps)

    def test_fails_loudly_when_core_dependency_metadata_is_unavailable(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from haute.deploy import _container

        def fake_version(package: str) -> str:
            if package == "fastapi":
                raise PackageNotFoundError(package)
            return "1.2.3"

        monkeypatch.setattr(_container, "metadata_version", fake_version)

        with pytest.raises(DeployError, match="Cannot pin dependency 'fastapi'"):
            _pinned_dockerfile_deps(_make_resolved())

    def test_includes_catboost_for_cbm(self) -> None:
        resolved = _make_resolved(artifacts={"freq.cbm": Path("models/freq.cbm")})
        deps, _haute = _runtime_roots(resolved)

        assert f"catboost=={version('catboost')}" in deps
        assert "catboost" not in deps

    def test_pins_sklearn_for_pkl_to_the_deploying_environment(self) -> None:
        """The container unpickles the model, so the model runtime is pinned
        exactly like the core runtime -- a bare ``scikit-learn`` would let pip
        install whatever is latest at image-build time and load the pickle
        under a different version than wrote it."""
        resolved = _make_resolved(artifacts={"model.pkl": Path("models/model.pkl")})
        deps, _haute = _runtime_roots(resolved)

        assert f"scikit-learn=={version('scikit-learn')}" in deps
        assert "scikit-learn" not in deps

    def test_extra_deps_follow_core_deps_in_sorted_order(self) -> None:
        resolved = _make_resolved(
            artifacts={"sev.lgbm": Path("sev.lgbm"), "freq.cbm": Path("freq.cbm")}
        )
        deps, _haute = _runtime_roots(resolved)

        assert deps[-3:] == [
            f"catboost=={version('catboost')}",
            f"lightgbm=={version('lightgbm')}",
            f"pandas=={version('pandas')}",
        ]

    def test_lgb_artifact_without_lightgbm_installed_fails_loudly(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A model runtime that is absent from the deploying environment cannot
        be pinned, so deploy fails naming the artifact and the package rather
        than letting the image install an arbitrary version."""
        from haute.deploy import _container

        def fake_version(package: str) -> str:
            if package == "lightgbm":
                raise PackageNotFoundError(package)
            return "1.2.3"

        monkeypatch.setattr(_container, "metadata_version", fake_version)
        resolved = _make_resolved(artifacts={"model.lgb": Path("models/model.lgb")})

        with pytest.raises(DeployError) as excinfo:
            _pinned_dockerfile_deps(resolved)

        message = str(excinfo.value)
        assert "'lightgbm'" in message
        assert "model.lgb" in message


# ---------------------------------------------------------------------------
# Dependency detection
# ---------------------------------------------------------------------------


class TestDetectExtraDeps:
    def test_empty_artifacts(self) -> None:
        resolved = _make_resolved(artifacts={})
        assert list(_extra_deps_by_artifact(resolved)) == []

    def test_cbm_maps_to_catboost(self) -> None:
        resolved = _make_resolved(artifacts={"m.cbm": Path("m.cbm")})
        assert list(_extra_deps_by_artifact(resolved)) == ["catboost"]

    @pytest.mark.parametrize("artifact", ["m.pkl", "m.pickle", "m.joblib"])
    def test_a_pickle_brings_every_package_the_restricted_unpickler_allows(
        self, artifact: str
    ) -> None:
        # The container unpickles with the same allowlist; every third-party
        # package it names beyond the scoring runtime must be installed.
        from haute._sandbox import _ALLOWED_PICKLE_CLASSES, _ALLOWED_PICKLE_GLOBALS

        allowed = {module.partition(".")[0] for module, _ in _ALLOWED_PICKLE_CLASSES}
        allowed |= {module.partition(".")[0] for module, _ in _ALLOWED_PICKLE_GLOBALS}
        importable_from = {
            "catboost": "catboost",
            "interpret": "interpret-core",
            "pandas": "pandas",
            "sklearn": "scikit-learn",
        }
        in_runtime_or_stdlib = {"numpy", "polars", "joblib", *sys.stdlib_module_names}

        assert allowed - in_runtime_or_stdlib == set(importable_from)
        resolved = _make_resolved(artifacts={artifact: Path(artifact)})
        assert list(_extra_deps_by_artifact(resolved)) == sorted(importable_from.values())

    def test_lgb_maps_to_lightgbm(self) -> None:
        resolved = _make_resolved(artifacts={"m.lgb": Path("m.lgb")})
        assert list(_extra_deps_by_artifact(resolved)) == ["lightgbm"]

    def test_xgb_maps_to_the_installed_xgboost_distribution(self) -> None:
        resolved = _make_resolved(artifacts={"m.xgb": Path("m.xgb")})
        assert list(_extra_deps_by_artifact(resolved)) == [_EXPECTED_XGBOOST]

    def test_an_xgboost_model_pins_the_distribution_installed_here(self) -> None:
        # haute depends on xgboost-cpu except on macOS; pinning reads installed
        # metadata, so naming the wrong distribution fails Dockerfile generation.
        resolved = _make_resolved(artifacts={"m.ubj": Path("m.ubj")})

        deps, _haute = _runtime_roots(resolved)

        assert f"{_EXPECTED_XGBOOST}=={version(_EXPECTED_XGBOOST)}" in deps
        assert f"pandas=={version('pandas')}" in deps

    @pytest.mark.parametrize(
        ("artifact", "expected"),
        [
            ("m.ubj", sorted([_EXPECTED_XGBOOST, "pandas"])),
            ("m.lgbm", ["lightgbm", "pandas"]),
            ("m.ebm", ["interpret-core", "pandas"]),
            ("m.tboost", ["t-boost"]),
            ("m.rsglm", ["rustystats"]),
        ],
    )
    def test_each_haute_model_family_brings_its_engine(
        self, artifact: str, expected: list[str]
    ) -> None:
        # haute is installed --no-deps, so every exported model format must name
        # the engine that loads it (and pandas where haute's encoding needs it).
        resolved = _make_resolved(artifacts={artifact: Path(artifact)})
        assert list(_extra_deps_by_artifact(resolved)) == expected

    def test_onnx_maps_to_onnxruntime(self) -> None:
        resolved = _make_resolved(artifacts={"m.onnx": Path("m.onnx")})
        assert list(_extra_deps_by_artifact(resolved)) == ["onnxruntime"]

    def test_txt_does_not_match(self) -> None:
        resolved = _make_resolved(artifacts={"readme.txt": Path("readme.txt")})
        assert list(_extra_deps_by_artifact(resolved)) == []

    def test_json_does_not_match(self) -> None:
        resolved = _make_resolved(artifacts={"config.json": Path("config.json")})
        assert list(_extra_deps_by_artifact(resolved)) == []

    def test_multiple_artifacts_deduped_and_sorted(self) -> None:
        resolved = _make_resolved(
            artifacts={
                "freq.cbm": Path("freq.cbm"),
                "sev.cbm": Path("sev.cbm"),
                "glm.rsglm": Path("glm.rsglm"),
            }
        )
        assert list(_extra_deps_by_artifact(resolved)) == ["catboost", "rustystats"]

    def test_case_insensitive(self) -> None:
        resolved = _make_resolved(artifacts={"Model.CBM": Path("Model.CBM")})
        assert list(_extra_deps_by_artifact(resolved)) == ["catboost"]


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------


class TestBuildManifest:
    def test_required_keys_present(self) -> None:
        resolved = _make_resolved()
        m = _build_manifest(resolved)
        required = {
            "haute_version",
            "pipeline_name",
            "target",
            "created_at",
            "created_by",
            "input_node_ids",
            "output_node_id",
            "input_schema",
            "output_schema",
            "artifacts",
            "pruned_graph",
            "nodes_deployed",
            "nodes_skipped",
        }
        assert required.issubset(m.keys())

    def test_pipeline_name_matches_config(self) -> None:
        resolved = _make_resolved(model_name="motor-pricing")
        m = _build_manifest(resolved)
        assert m["pipeline_name"] == "motor-pricing"

    def test_target_is_container(self) -> None:
        resolved = _make_resolved()
        m = _build_manifest(resolved)
        assert m["target"] == "container"

    def test_nodes_deployed_count(self) -> None:
        resolved = _make_resolved()
        m = _build_manifest(resolved)
        assert m["nodes_deployed"] == 1

    def test_nodes_skipped_count(self) -> None:
        resolved = _make_resolved()
        m = _build_manifest(resolved)
        assert m["nodes_skipped"] == 1

    def test_schemas_included(self) -> None:
        resolved = _make_resolved()
        m = _build_manifest(resolved)
        assert m["input_schema"] == {"age": "int", "region": "str"}
        assert m["output_schema"] == {"premium": "float"}


# ---------------------------------------------------------------------------
# _docker_push
# ---------------------------------------------------------------------------


class TestDockerPush:
    def test_success_when_returncode_zero(self) -> None:
        with patch("haute.deploy._container.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stderr="")
            _docker_push("myregistry/model:abc1234")

        mock_run.assert_called_once_with(
            ["docker", "push", "myregistry/model:abc1234"],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def test_raises_deploy_error_on_failure(self) -> None:
        with patch("haute.deploy._container.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                returncode=1,
                stderr="denied: requested access to the resource is denied",
            )
            with pytest.raises(DeployError, match="Docker push failed") as exc_info:
                _docker_push("myregistry/model:abc1234")
            assert "denied" in str(exc_info.value)


# ---------------------------------------------------------------------------
# _check_docker_available (additional: FileNotFoundError path)
# ---------------------------------------------------------------------------


class TestCheckDockerAvailableExtra:
    def test_raises_deploy_error_on_file_not_found(self) -> None:
        with patch("haute.deploy._container.subprocess.run") as mock_run:
            mock_run.side_effect = FileNotFoundError("docker not found")
            with pytest.raises(DeployError, match="Docker is not available"):
                _check_docker_available()


# ---------------------------------------------------------------------------
# _git_sha_short (additional: failed git command path)
# ---------------------------------------------------------------------------


class TestGitShaShortExtra:
    def test_returns_local_when_the_git_command_fails(self) -> None:
        with patch("haute.deploy._container._run_git_ok", return_value=(False, "")):
            assert _git_sha_short() == "local"


# ---------------------------------------------------------------------------
# build_and_push_image
# ---------------------------------------------------------------------------


class TestBuildAndPushImage:
    """Tests for the full build_and_push_image flow with mocked externals.

    We also mock _generate_app_source and _generate_dockerfile because the
    generated source contains unicode (checkmark chars) which cannot be
    written via Path.write_text on Windows cp1252.  Those generators have
    their own dedicated test classes above.
    """

    _COMMON_PATCHES = [
        "_docker_push",
        "_docker_build",
        "_check_docker_available",
        "_generate_app_source",
        "_generate_dockerfile",
    ]

    @pytest.fixture(autouse=True)
    def _deploy_from_elsewhere(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Each build runs from ``tmp_path/elsewhere``, not the project: a build's files
        belong under the project, wherever it is deployed from."""
        (tmp_path / "elsewhere").mkdir()
        use_project(tmp_path / "elsewhere")

    def _make_resolved_with_artifacts(
        self,
        tmp_path: Path,
        registry: str = "",
        artifacts: dict[str, str] | None = None,
    ) -> ResolvedDeploy:
        """A resolved deploy of the project at ``tmp_path/project`` with real artifact files."""
        project = tmp_path / "project"
        project.mkdir(exist_ok=True)
        paths = {}
        for name, content in (artifacts or {"model.cbm": "fake model data"}).items():
            path = project / name
            path.write_text(content)
            paths[name] = path
        return _make_resolved(
            artifacts=paths,
            project_root=project,
            container=ContainerConfig(
                registry=registry,
                port=8080,
                base_image="python:3.11.9-slim",
            ),
        )

    @patch("haute.deploy._container._generate_dockerfile", return_value="FROM python:3.11-slim\n")
    @patch("haute.deploy._container._generate_app_source", return_value="# app\n")
    @patch("haute.deploy._container._docker_push")
    @patch("haute.deploy._container._docker_build")
    @patch("haute.deploy._container._check_docker_available")
    @patch("haute.deploy._container._git_sha_short", return_value="abc1234")
    def test_full_build_no_registry(
        self,
        mock_sha: MagicMock,
        mock_check: MagicMock,
        mock_build: MagicMock,
        mock_push: MagicMock,
        mock_app: MagicMock,
        mock_df: MagicMock,
        tmp_path: Path,
    ) -> None:
        """Without registry: builds locally, does not push."""
        resolved = self._make_resolved_with_artifacts(tmp_path, registry="")
        said: list[str] = []

        result = build_and_push_image(resolved, said.append, keep_build=True)

        # The kept directory is the result's to name, and `haute deploy` says it once:
        # said as a step too, the command's log named it twice.
        assert not [line for line in said if "kept" in line]
        assert isinstance(result, ContainerBuildResult)
        assert result.image_tag == "test-model:abc1234"
        assert result.model_name == "test-model"
        # A container's version is its image's tag, the commit it was built from.
        assert result.model_version == "abc1234"
        assert result.build_dir is not None
        assert (result.build_dir / "deploy_manifest.json").exists()
        mock_build.assert_called_once()
        mock_push.assert_not_called()

    @pytest.mark.parametrize(
        "commit", ["c0ffee" + "0" * 34, None], ids=["in a checkout", "git names none"]
    )
    @patch("haute.deploy._container._generate_dockerfile", return_value="FROM python:3.11-slim\n")
    @patch("haute.deploy._container._generate_app_source", return_value="# app\n")
    @patch("haute.deploy._container._docker_push")
    @patch("haute.deploy._container._docker_build")
    @patch("haute.deploy._container._check_docker_available")
    @patch("haute.deploy._container._git_sha_short", return_value="c0ffee0")
    def test_a_deploys_image_records_the_commit_it_was_built_from(
        self,
        mock_sha: MagicMock,
        mock_check: MagicMock,
        mock_build: MagicMock,
        mock_push: MagicMock,
        mock_app: MagicMock,
        mock_df: MagicMock,
        tmp_path: Path,
        commit: str | None,
    ) -> None:
        """In full, in the manifest `/health` reads: the tag's short form can grow as a
        repository does, and two builds must compare equal or not, never nearly."""
        resolved = self._make_resolved_with_artifacts(tmp_path, registry="")

        with patch("haute.deploy._container.checked_out_commit", return_value=commit) as asked:
            result = build_and_push_image(resolved, keep_build=True)

        asked.assert_called_once_with(resolved.project_root)
        assert result.build_dir is not None
        manifest = json.loads(
            (result.build_dir / "deploy_manifest.json").read_text(encoding="utf-8")
        )
        # Left out, not null or "local": a bundle with no commit says nothing of one, as a
        # workbench release's, which records its own release, does.
        assert manifest.get("commit", "left out") == (commit or "left out")

    @patch("haute.deploy._container._generate_dockerfile", return_value="FROM python:3.11-slim\n")
    @patch("haute.deploy._container._generate_app_source", return_value="# app\n")
    @patch("haute.deploy._container._docker_push")
    @patch("haute.deploy._container._docker_build")
    @patch("haute.deploy._container._check_docker_available")
    @patch("haute.deploy._container._git_sha_short", return_value="def5678")
    def test_full_build_with_registry(
        self,
        mock_sha: MagicMock,
        mock_check: MagicMock,
        mock_build: MagicMock,
        mock_push: MagicMock,
        mock_app: MagicMock,
        mock_df: MagicMock,
        tmp_path: Path,
    ) -> None:
        """With registry: builds and pushes."""
        resolved = self._make_resolved_with_artifacts(tmp_path, registry="myregistry.io/models")

        result = build_and_push_image(resolved, keep_build=True)

        assert result.image_tag == "myregistry.io/models/test-model:def5678"
        mock_push.assert_called_once_with("myregistry.io/models/test-model:def5678")

    @patch("haute.deploy._container._generate_dockerfile", return_value="FROM python:3.11-slim\n")
    @patch("haute.deploy._container._generate_app_source", return_value="# app\n")
    @patch("haute.deploy._container._docker_push")
    @patch("haute.deploy._container._docker_build")
    @patch("haute.deploy._container._check_docker_available")
    @patch("haute.deploy._container._git_sha_short", return_value="abc1234")
    def test_artifacts_copied_to_build_dir(
        self,
        mock_sha: MagicMock,
        mock_check: MagicMock,
        mock_build: MagicMock,
        mock_push: MagicMock,
        mock_app: MagicMock,
        mock_df: MagicMock,
        tmp_path: Path,
    ) -> None:
        """Artifact files are copied into .haute_build/artifacts/."""
        resolved = self._make_resolved_with_artifacts(tmp_path)

        result = build_and_push_image(resolved, keep_build=True)

        assert result.build_dir is not None
        artifact_dest = result.build_dir / "artifacts" / "model.cbm"
        assert artifact_dest.exists()
        assert artifact_dest.read_text() == "fake model data"

    @patch("haute.deploy._container._generate_dockerfile", return_value="FROM python:3.11-slim\n")
    @patch("haute.deploy._container._generate_app_source", return_value="# app\n")
    @patch("haute.deploy._container._docker_push")
    @patch("haute.deploy._container._docker_build")
    @patch("haute.deploy._container._check_docker_available")
    @patch("haute.deploy._container._git_sha_short", return_value="abc1234")
    def test_dockerfile_and_app_generated(
        self,
        mock_sha: MagicMock,
        mock_check: MagicMock,
        mock_build: MagicMock,
        mock_push: MagicMock,
        mock_app: MagicMock,
        mock_df: MagicMock,
        tmp_path: Path,
    ) -> None:
        """Dockerfile and app.py are generated in the build directory."""
        resolved = self._make_resolved_with_artifacts(tmp_path)

        result = build_and_push_image(resolved, keep_build=True)

        assert result.build_dir is not None
        assert (result.build_dir / "Dockerfile").exists()
        assert (result.build_dir / "app.py").exists()
        assert (result.build_dir / "deploy_manifest.json").exists()

    @patch("haute.deploy._container._generate_dockerfile", return_value="FROM python:3.11-slim\n")
    @patch("haute.deploy._container._generate_app_source", return_value="# app\n")
    @patch("haute.deploy._container._docker_push")
    @patch("haute.deploy._container._docker_build")
    @patch("haute.deploy._container._check_docker_available")
    @patch("haute.deploy._container._git_sha_short", return_value="abc1234")
    def test_manifest_records_the_pinned_container_dependencies(
        self,
        mock_sha: MagicMock,
        mock_check: MagicMock,
        mock_build: MagicMock,
        mock_push: MagicMock,
        mock_app: MagicMock,
        mock_df: MagicMock,
        tmp_path: Path,
    ) -> None:
        """A reader of the container can see exactly what it was built against."""
        resolved = self._make_resolved_with_artifacts(tmp_path)

        result = build_and_push_image(resolved, keep_build=True)

        assert result.build_dir is not None
        manifest = json.loads((result.build_dir / "deploy_manifest.json").read_text())
        # The roots, each at the version installed here, and (the offline resolver adds
        # none) their closure, locked for the image: haute first, then every lock pin.
        roots = [
            *(
                f"{install_name}=={version(distribution)}"
                for distribution, install_name in _SCORING_RUNTIME_DEPENDENCIES
            ),
            f"catboost=={version('catboost')}",
        ]
        assert manifest["dependency_lock"]["roots"] == roots
        assert manifest["dependency_lock"]["platform"] == "x86_64-manylinux_2_28"
        assert manifest["dependency_lock"]["python_version"] == "3.11.9"
        assert manifest["container_dependencies"] == [
            f"haute=={version('haute')}",
            *sorted(root.replace("[standard]", "") for root in roots),
        ]
        # The image installs the lock and checks its runtime against the record.
        build_dir = result.build_dir
        assert "--hash=sha256:" in (build_dir / "requirements.lock").read_text()
        haute_lock = (build_dir / "haute.lock").read_text()
        assert f"\nhaute=={version('haute')} \\\n    --hash=sha256:" in haute_lock
        # The index is recorded without the credential the resolve used.
        assert "s3cret" not in haute_lock + (build_dir / "requirements.lock").read_text()
        record = json.loads((build_dir / "dependency_lock.json").read_text())
        assert record["pins"]["catboost"] == version("catboost")
        assert "catboost" not in record["haute_omitted"], "a selected engine is never omitted"
        assert "optuna" in record["haute_omitted"]

    @patch("haute.deploy._container._generate_dockerfile", return_value="FROM python:3.11-slim\n")
    @patch("haute.deploy._container._generate_app_source", return_value="# app\n")
    @patch("haute.deploy._container._docker_build")
    @patch("haute.deploy._container._check_docker_available")
    @patch("haute.deploy._container._git_sha_short", return_value="abc1234")
    def test_cleanup_on_exception(
        self,
        mock_sha: MagicMock,
        mock_check: MagicMock,
        mock_build: MagicMock,
        mock_app: MagicMock,
        mock_df: MagicMock,
        tmp_path: Path,
    ) -> None:
        """A failed build removes its own directory and nothing else under .haute_build."""
        mock_build.side_effect = RuntimeError("docker build failed")
        resolved = self._make_resolved_with_artifacts(tmp_path)
        builds = tmp_path / "project" / ".haute_build"
        builds.mkdir()
        (builds / "notes.txt").write_text("the user's own file")
        (builds / "other-build").mkdir()
        (builds / "other-build" / "deploy_manifest.json").write_text("{}")

        with pytest.raises(RuntimeError, match="docker build failed"):
            build_and_push_image(resolved)

        assert sorted(path.name for path in builds.iterdir()) == ["notes.txt", "other-build"]
        assert (builds / "notes.txt").read_text() == "the user's own file"
        assert (builds / "other-build" / "deploy_manifest.json").read_text() == "{}"
        assert not (tmp_path / "elsewhere" / ".haute_build").exists()

    @patch("haute.deploy._container._generate_dockerfile", return_value="FROM python:3.11-slim\n")
    @patch("haute.deploy._container._generate_app_source", return_value="# app\n")
    @patch("haute.deploy._container._docker_push")
    @patch("haute.deploy._container._docker_build")
    @patch("haute.deploy._container._check_docker_available")
    @patch("haute.deploy._container._git_sha_short", return_value="abc1234")
    def test_progress_callback_called(
        self,
        mock_sha: MagicMock,
        mock_check: MagicMock,
        mock_build: MagicMock,
        mock_push: MagicMock,
        mock_app: MagicMock,
        mock_df: MagicMock,
        tmp_path: Path,
    ) -> None:
        """Progress callback receives step messages."""
        resolved = self._make_resolved_with_artifacts(tmp_path)
        messages: list[str] = []

        build_and_push_image(resolved, progress=messages.append)

        assert any("manifest" in m.lower() for m in messages)
        assert any("docker image" in m.lower() for m in messages)

    @patch("haute.deploy._container._generate_dockerfile", return_value="FROM python:3.11-slim\n")
    @patch("haute.deploy._container._generate_app_source", return_value="# app\n")
    @patch("haute.deploy._container._docker_push")
    @patch("haute.deploy._container._docker_build")
    @patch("haute.deploy._container._check_docker_available")
    @patch("haute.deploy._container._git_sha_short", return_value="abc1234")
    def test_registry_trailing_slash_stripped(
        self,
        mock_sha: MagicMock,
        mock_check: MagicMock,
        mock_build: MagicMock,
        mock_push: MagicMock,
        mock_app: MagicMock,
        mock_df: MagicMock,
        tmp_path: Path,
    ) -> None:
        """Trailing slash on registry is stripped from image tag."""
        resolved = self._make_resolved_with_artifacts(tmp_path, registry="myregistry.io/")

        result = build_and_push_image(resolved, keep_build=True)

        assert result.image_tag == "myregistry.io/test-model:abc1234"

    @patch("haute.deploy._container._generate_dockerfile", return_value="FROM python:3.11-slim\n")
    @patch("haute.deploy._container._generate_app_source", return_value="# app\n")
    @patch("haute.deploy._container._docker_push")
    @patch("haute.deploy._container._docker_build")
    @patch("haute.deploy._container._check_docker_available")
    @patch("haute.deploy._container._git_sha_short", return_value="abc1234")
    def test_a_shipped_build_leaves_nothing_behind_and_runs_from_any_cwd(
        self,
        mock_sha: MagicMock,
        mock_check: MagicMock,
        mock_build: MagicMock,
        mock_push: MagicMock,
        mock_app: MagicMock,
        mock_df: MagicMock,
        tmp_path: Path,
    ) -> None:
        """DEP-R12A: the build stages under the project and is removed once it shipped."""
        resolved = self._make_resolved_with_artifacts(tmp_path)

        result = build_and_push_image(resolved)

        assert result.build_dir is None
        assert list((tmp_path / "project" / ".haute_build").iterdir()) == []
        assert not (tmp_path / "elsewhere" / ".haute_build").exists()

    @patch("haute.deploy._container._generate_dockerfile", return_value="FROM python:3.11-slim\n")
    @patch("haute.deploy._container._generate_app_source", return_value="# app\n")
    @patch("haute.deploy._container._docker_push")
    @patch("haute.deploy._container._check_docker_available")
    @patch("haute.deploy._container._git_sha_short", return_value="abc1234")
    def test_consecutive_and_concurrent_builds_ship_only_their_own_artifacts(
        self,
        mock_sha: MagicMock,
        mock_check: MagicMock,
        mock_push: MagicMock,
        mock_app: MagicMock,
        mock_df: MagicMock,
        tmp_path: Path,
    ) -> None:
        """DEP-R12A: an earlier or a simultaneous build's artefacts never reach a bundle."""
        import threading

        shipped: dict[str, list[str]] = {}
        both_staged = threading.Barrier(2, timeout=30)

        def docker_build(build_dir: Path, image_tag: str) -> None:
            manifest = json.loads((build_dir / "deploy_manifest.json").read_text())
            shipped[manifest["output_node_id"] + "@" + str(build_dir)] = sorted(
                path.name for path in (build_dir / "artifacts").iterdir()
            )
            assert sorted(Path(path).name for path in manifest["artifacts"].values()) == sorted(
                path.name for path in (build_dir / "artifacts").iterdir()
            )
            if threading.current_thread() is not threading.main_thread():
                both_staged.wait()

        first = self._make_resolved_with_artifacts(tmp_path, artifacts={"a.cbm": "A"})
        second = self._make_resolved_with_artifacts(tmp_path, artifacts={"b.cbm": "B"})
        second = dataclasses.replace(second, output_node_id="second")

        with patch("haute.deploy._container._docker_build", side_effect=docker_build):
            build_and_push_image(first)
            build_and_push_image(second)
            threads = [
                context_thread(build_and_push_image, args=(resolved,))
                for resolved in (first, second)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

        assert len(shipped) == 4, "every build stages in a directory of its own"
        for key, files in shipped.items():
            assert files == (["b.cbm"] if key.startswith("second@") else ["a.cbm"])
        assert list((tmp_path / "project" / ".haute_build").iterdir()) == []


# ---------------------------------------------------------------------------
# deploy_to_container
# ---------------------------------------------------------------------------


class TestDeployToContainer:
    """Tests for deploy_to_container()."""

    @patch("haute.deploy._container.build_and_push_image")
    def test_returns_deploy_result_with_correct_fields(
        self, mock_build: MagicMock, tmp_path: Path
    ) -> None:
        mock_build.return_value = ContainerBuildResult(
            image_tag="test-model:abc1234",
            model_name="test-model",
            model_version="abc1234",
            build_dir=tmp_path,
        )
        resolved = _make_resolved()
        result = deploy_to_container(resolved)

        assert isinstance(result, DeployResult)
        assert result.model_name == "test-model"
        assert result.model_version == "abc1234"
        assert result.model_uri == "test-model:abc1234"
        assert result.endpoint_url is None
        assert result.build_dir == tmp_path

    @patch("haute.deploy._container.build_and_push_image")
    def test_passes_progress_to_build(self, mock_build: MagicMock) -> None:
        mock_build.return_value = ContainerBuildResult(
            image_tag="m:v",
            model_name="m",
            model_version="abc1234",
            build_dir=None,
        )
        progress_fn = MagicMock()
        deploy_to_container(_make_resolved(), progress=progress_fn)
        mock_build.assert_called_once_with(_make_resolved(), progress_fn, keep_build=False)


# ---------------------------------------------------------------------------
# deploy_to_platform_container
# ---------------------------------------------------------------------------


class TestDeployToPlatformContainer:
    """Build-and-push-only platform targets finish after the push."""

    @staticmethod
    def _built(tmp_path: Path) -> ContainerBuildResult:
        return ContainerBuildResult(
            image_tag="registry.example/test-model:abc",
            model_name="test-model",
            model_version="abc1234",
            build_dir=None,
        )

    @pytest.mark.parametrize("target", ["aws-ecs", "gcp-run"])
    @patch("haute.deploy._container.build_and_push_image")
    def test_returns_the_pushed_image_and_no_address(
        self, mock_build: MagicMock, target: str, tmp_path: Path
    ) -> None:
        """The build says its steps through *progress*; that the service was not updated
        is the outcome, which the result carries (no address) and `haute deploy` words
        once."""
        mock_build.return_value = self._built(tmp_path)
        resolved = _make_resolved(
            target=target,
            container=ContainerConfig(base_image="python:3.11.9-slim", registry="registry.example"),
        )
        messages: list[str] = []

        result = deploy_to_platform_container(resolved, progress=messages.append)

        assert isinstance(result, DeployResult)
        assert result.model_uri == "registry.example/test-model:abc"
        assert result.endpoint_url is None
        mock_build.assert_called_once_with(resolved, messages.append, keep_build=False)
        assert messages == []

    @patch("haute.deploy._container.build_and_push_image")
    def test_requires_a_registry_before_building(self, mock_build: MagicMock) -> None:
        resolved = _make_resolved(target="aws-ecs")

        with pytest.raises(DeployError, match=r"needs a registry.*\[deploy\.container\] registry"):
            deploy_to_platform_container(resolved)

        mock_build.assert_not_called()

    @patch("haute.deploy._container.build_and_push_image")
    def test_a_failed_push_fails_the_deploy(self, mock_build: MagicMock) -> None:
        mock_build.side_effect = DeployError("docker push failed")
        resolved = _make_resolved(
            target="gcp-run",
            container=ContainerConfig(base_image="python:3.11.9-slim", registry="registry.example"),
        )

        with pytest.raises(DeployError, match="docker push failed"):
            deploy_to_platform_container(resolved)


# ---------------------------------------------------------------------------
# Answers JSON cannot carry (DPL-02)
# ---------------------------------------------------------------------------


class TestNonFiniteAnswers:
    """A NaN or an infinity in an answer is refused naming its column and quote (422)."""

    @staticmethod
    def _logged(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
        logged = MagicMock()
        monkeypatch.setattr("haute.deploy._response_json.logger.warning", logged)
        return logged

    def test_a_quote_answered_with_an_infinity_is_refused_by_name(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # premium = base / exposure with exposure 0: the quote's division by zero.
        frame = pl.DataFrame({"base": [100.0], "exposure": [0.0]})
        answer = frame.select(premium=pl.col("base") / pl.col("exposure"), tax=pl.lit(1.0))
        module = _load_generated_app(tmp_path, monkeypatch, answer)
        logged = self._logged(monkeypatch)

        response = TestClient(module.app).post("/quote", json={"age": 30})

        assert response.status_code == 422, response.text
        assert response.json() == {
            "error_code": "output_not_finite",
            "message": response.json()["message"],
            "column": "premium",
            "quote": 0,
            "value": "inf",
        }
        assert "'premium' is inf for the quote at index 0" in response.json()["message"]
        logged.assert_called_once_with("output_not_finite", column="premium", quote=0, value="inf")

    def test_an_ndjson_answer_with_a_nan_is_refused_by_name(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        module = _load_generated_app(tmp_path, monkeypatch, pl.DataFrame({"premium": [1.0]}))
        logged = self._logged(monkeypatch)

        def nan_plan(**kwargs):
            return SimpleNamespace(
                lazy_frame=pl.DataFrame({"premium": [0.0]}).lazy().select(pl.col("premium") / 0.0),
                execution_context=kwargs["execution_context"],
                cleanup=lambda *, preserve_primary_error: None,
            )

        monkeypatch.setattr(module, "score_graph_lazy", nan_plan)

        response = TestClient(module.app).post(
            "/quote", json=[{"age": 30}], headers={"accept": "application/x-ndjson"}
        )

        assert response.status_code == 422, response.text
        assert (response.json()["column"], response.json()["quote"]) == ("premium", 0)
        assert response.json()["value"] == "nan"
        logged.assert_called_once_with("output_not_finite", column="premium", quote=0, value="nan")

    def test_a_batch_names_the_quote_in_either_mode(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from haute.errors import NonFiniteOutputError

        module = _load_generated_app(tmp_path, monkeypatch, pl.DataFrame({"premium": [1.0]}))
        scored = tmp_path / "scored.parquet"
        pl.DataFrame({"premium": [1.0, 2.0, float("-inf")]}).write_parquet(scored)
        result = SimpleNamespace(result_path=scored, row_count=3, execution_metrics={})
        monkeypatch.setattr(module, "_DEPLOY_STREAM_CHUNK_SIZE", 2)

        with pytest.raises(NonFiniteOutputError) as envelope:
            module._batch_response_content(result)
        with pytest.raises(NonFiniteOutputError) as streamed:
            module._materialize_batch_ndjson(SimpleNamespace(execution_context=None), result)

        # The third quote, whether in the envelope or in the stream's second chunk.
        assert (envelope.value.column, envelope.value.quote) == ("premium", 2)
        assert (streamed.value.column, streamed.value.quote) == ("premium", 2)

    def test_a_nested_value_is_named_by_its_path(self) -> None:
        from haute.deploy._response_json import response_rows
        from haute.errors import NonFiniteOutputError

        answer = pl.DataFrame(
            {"pricing": [{"items": [1.0, 2.0]}, {"items": [3.0, float("nan")]}], "ok": [1, 2]}
        )
        with pytest.raises(NonFiniteOutputError) as caught:
            response_rows(answer)

        assert (caught.value.column, caught.value.quote) == ("pricing.items[1]", 1)

    def test_every_refusal_of_quote_carries_an_error_code(self) -> None:
        """Each answer the generated app builds with a status code is a payload holding an
        ``error_code``: a dict literal naming one, or a contract error's own payload."""
        tree = ast.parse(_generate_app_source("motor", 8080))
        payload_calls = {"to_payload", "memory_answer"}
        refusals = 0
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "JSONResponse"
            ):
                continue
            keywords = {keyword.arg: keyword.value for keyword in node.keywords}
            if "status_code" not in keywords:
                continue
            refusals += 1
            content = keywords["content"]
            if isinstance(content, ast.Dict):
                keys = [key.value for key in content.keys if isinstance(key, ast.Constant)]
                assert "error_code" in keys, ast.unparse(node)
            elif isinstance(content, ast.Call):
                func = content.func
                name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
                assert name in payload_calls, ast.unparse(node)
            else:
                # ``exc.payload``: a batch child's contract or memory payload.
                assert ast.unparse(content) == "exc.payload", ast.unparse(node)
        assert refusals > 10
