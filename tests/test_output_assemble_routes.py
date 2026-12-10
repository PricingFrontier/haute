"""Dry-run route for the OUTPUT editor (MULTI_FRAME_PLAN piece 8).

``POST /api/output-assemble/dry-run`` validates an in-progress (volatile)
``output_mapping``, swaps it into the target OUTPUT node, runs the graph up to
that node, and returns the rendered response document. Exercised against the
canonical data-model example so the route's assembled output matches the
``test_output_nested_roundtrip`` end-to-end proof.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
import polars as pl
import pytest
from fastapi.testclient import TestClient

from haute._execution_admission import ExecutionAdmissionError, IsolatedExecutionBudget
from haute._execution_context import ExecutionProfile
from haute._output_assembler import OutputMappingSchemaError
from haute._project_context import current_project
from haute._types import NodeType
from haute._worker_failures import (
    WorkerCrashedError,
    WorkerMemoryLimitError,
    WorkerRemoteError,
    WorkerTimeoutError,
)
from haute.errors import ConfigError, ContractColumnsMissingError, ContractMismatchError
from haute.executor import _preview_cache
from haute.routes._timeouts import BlockingWorkTimeoutError
from haute.schemas import NodeResult
from tests._failure_assertions import assert_unnamed, without_message
from tests._project import project_app, use_project
from tests.conftest import build_test_api_input_snapshots
from tests.test_output_nested_roundtrip import (
    _FIXTURE,
    _api_input_config,
    _expected_document,
    _output_mapping,
)

_PORTS = ["policies", "drivers", "licenses", "vehicles"]


def _graph_json(api_config: dict[str, Any]) -> dict[str, Any]:
    """React-Flow ``Graph`` shape: apiInput → OUTPUT over four ports. The OUTPUT
    config is deliberately empty — the dry-run supplies the (volatile) mapping."""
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
                "data": {"label": "out", "nodeType": NodeType.OUTPUT.value, "config": {}},
            },
        ],
        "edges": [
            {"id": f"e_{p}", "source": "api", "target": "out", "sourceHandle": p} for p in _PORTS
        ],
    }


@pytest.fixture()
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[TestClient, Path]]:
    use_project(tmp_path)
    original = current_project().root
    use_project(tmp_path)
    _preview_cache.clear()

    app = project_app()

    data_path = tmp_path / "data" / "data_model_example.json"
    data_path.parent.mkdir(parents=True, exist_ok=True)
    data_path.write_text(_FIXTURE.read_text())
    yield TestClient(app), data_path
    use_project(original)
    _preview_cache.clear()


def test_dry_run_assembles_nested_document(project) -> None:
    client, data_path = project
    config = _api_input_config(data_path)
    build_test_api_input_snapshots(data_path, config)

    resp = client.post(
        "/api/output-assemble/dry-run",
        json={
            "graph": _graph_json(config),
            "target": {"occurrence": None, "node_id": "out"},
            "output_mapping": _output_mapping(),
        },
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["status"] == "ok", payload.get("error")
    assert payload["document"] == _expected_document()
    assert payload["row_count"] == 2


def test_dry_run_resolves_paths_against_the_configured_pipeline(project) -> None:
    """A graph without ``source_file`` takes the pipeline ``haute.toml`` names."""
    client, data_path = project
    root = data_path.parent.parent
    (root / "haute.toml").write_text('[project]\npipeline = "rating/main.py"\n')
    (root / "rating").mkdir()
    config = {**_api_input_config(data_path), "path": "../data/data_model_example.json"}
    build_test_api_input_snapshots(data_path, config)

    resp = client.post(
        "/api/output-assemble/dry-run",
        json={
            "graph": _graph_json(config),
            "target": {"occurrence": None, "node_id": "out"},
            "output_mapping": _output_mapping(),
        },
    )

    assert resp.status_code == 200, resp.text
    assert resp.json()["document"] == _expected_document()


def test_dry_run_reads_a_one_frame_source_through_the_port_its_edge_names(project) -> None:
    """A Data Input gives one frame, under no port, and the OUTPUT editor's edge still
    names a port (the source's name). The response is assembled from that frame: the
    input-contract check reads the frame's own columns, never an empty set for want of
    columns recorded under the named port."""
    client, data_path = project
    rows = data_path.parent / "customers.parquet"
    pl.DataFrame({"customer_id": [1, 2], "premium": [100.0, 200.0]}).write_parquet(rows)
    mapping = [
        {
            "source_port": "src",
            "source_column": name,
            "output_path": f"$[:].{name}",
            "enabled": True,
        }
        for name in ("customer_id", "premium")
    ]
    graph = {
        "nodes": [
            {
                "id": "src",
                "data": {
                    "label": "src",
                    "nodeType": NodeType.DATA_INPUT.value,
                    "config": {
                        "input_type": "file",
                        "format": "parquet",
                        "mode": "scan",
                        "path": str(rows),
                        "arguments": {},
                    },
                },
            },
            {
                "id": "out",
                "data": {"label": "out", "nodeType": NodeType.OUTPUT.value, "config": {}},
            },
        ],
        "edges": [{"id": "e", "source": "src", "target": "out", "sourceHandle": "src"}],
    }

    resp = client.post(
        "/api/output-assemble/dry-run",
        json={
            "graph": graph,
            "target": {"occurrence": None, "node_id": "out"},
            "output_mapping": mapping,
        },
    )

    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["status"] == "ok", payload.get("error")
    assert payload["document"] == [
        {"customer_id": 1, "premium": 100.0},
        {"customer_id": 2, "premium": 200.0},
    ]
    assert payload["row_count"] == 2


def test_dry_run_rejects_invalid_mapping_with_422(project) -> None:
    client, data_path = project
    config = _api_input_config(data_path)
    # An indexed selector (``$[0]``) is outside the accepted ``[:]``-only subset.
    bad = [
        {
            "source_port": "policies",
            "source_column": "policy_id",
            "output_path": "$[0].policy_id",
            "enabled": True,
        }
    ]
    resp = client.post(
        "/api/output-assemble/dry-run",
        json={
            "graph": _graph_json(config),
            "target": {"occurrence": None, "node_id": "out"},
            "output_mapping": bad,
        },
    )
    assert resp.status_code == 422, resp.text


def test_dry_run_rejects_non_array_root_with_422(project) -> None:
    """The §3 ``$[:]`` root gate fires through the real route, not just in-unit.

    ``$.values[:].a`` has a ``[:]`` but NOT at the root — it was accepted before
    OUTPUT enforced the gate. The editor refuses it client-side now, but the
    server is the authority, so the route must reject it 422 too.
    """
    client, data_path = project
    config = _api_input_config(data_path)
    bad = [
        {
            "source_port": "policies",
            "source_column": "policy_id",
            "output_path": "$.values[:].policy_id",
            "enabled": True,
        }
    ]
    resp = client.post(
        "/api/output-assemble/dry-run",
        json={
            "graph": _graph_json(config),
            "target": {"occurrence": None, "node_id": "out"},
            "output_mapping": bad,
        },
    )
    assert resp.status_code == 422, resp.text
    assert "must start with '$[:]'" in resp.text


def test_dry_run_unknown_node_returns_404(project) -> None:
    client, data_path = project
    config = _api_input_config(data_path)
    resp = client.post(
        "/api/output-assemble/dry-run",
        json={
            "graph": _graph_json(config),
            "target": {"occurrence": None, "node_id": "nope"},
            "output_mapping": _output_mapping(),
        },
    )
    assert resp.status_code == 404, resp.text


def test_dry_run_unknown_node_is_refused_by_name(project) -> None:
    client, data_path = project
    resp = client.post(
        "/api/output-assemble/dry-run",
        json={
            "graph": _graph_json(_api_input_config(data_path)),
            "target": {"occurrence": None, "node_id": "nope"},
            "output_mapping": _output_mapping(),
        },
    )
    assert resp.json()["detail"] == "Node 'nope' not found"


def test_dry_run_refuses_a_target_with_control_characters(project) -> None:
    # As the Data Output's destination and write do, before anything is flattened.
    client, data_path = project
    resp = client.post(
        "/api/output-assemble/dry-run",
        json={
            "graph": _graph_json(_api_input_config(data_path)),
            "target": {"occurrence": None, "node_id": "out\x00"},
            "output_mapping": _output_mapping(),
        },
    )
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"] == "target.node_id contains control characters"


def test_dry_run_non_output_node_returns_400(project) -> None:
    client, data_path = project
    config = _api_input_config(data_path)
    resp = client.post(
        "/api/output-assemble/dry-run",
        json={
            "graph": _graph_json(config),
            # the apiInput, not an OUTPUT node
            "target": {"occurrence": None, "node_id": "api"},
            "output_mapping": _output_mapping(),
        },
    )
    assert resp.status_code == 400, resp.text


def test_dry_run_admission_refusal_returns_structured_507(project) -> None:
    client, data_path = project
    error = ExecutionAdmissionError(
        "output_assemble_dry_run",
        profile=ExecutionProfile.PREVIEW_EAGER,
        memory_limit_bytes=1024,
        rss_at_admission_bytes=2048,
        reason="memory budget exhausted",
    )

    with patch(
        "haute.routes.pipeline.create_admitted_execution_context",
        side_effect=error,
    ):
        resp = client.post(
            "/api/output-assemble/dry-run",
            json={
                "graph": _graph_json(_api_input_config(data_path)),
                "target": {"occurrence": None, "node_id": "out"},
                "output_mapping": [],
            },
        )

    assert resp.status_code == 507
    assert without_message(resp.json()["detail"]) == error.to_payload()


def test_dry_run_releases_admission_after_success(project) -> None:
    client, data_path = project
    release_calls: list[bool] = []

    class _Context:
        def release_admission(self, *, preserve_primary_error: bool = False) -> None:
            release_calls.append(preserve_primary_error)

    with (
        patch(
            "haute.routes.pipeline.create_admitted_execution_context",
            return_value=_Context(),
        ),
        patch("haute.routes.pipeline.resolve_interactive_execution_mode", return_value="thread"),
        patch(
            "haute.routes.output_assemble.execute_graph",
            return_value={"out": NodeResult(status="ok", preview=[], row_count=0)},
        ),
    ):
        resp = client.post(
            "/api/output-assemble/dry-run",
            json={
                "graph": _graph_json(_api_input_config(data_path)),
                "target": {"occurrence": None, "node_id": "out"},
                "output_mapping": [],
            },
        )

    assert resp.status_code == 200
    assert release_calls == [True]


@pytest.mark.asyncio
async def test_dry_run_timeout_defers_admission_release_until_worker_finishes(project) -> None:
    _, data_path = project
    release_calls: list[bool] = []
    execution_contexts: list[object | None] = []
    queued_work: list[Callable[[], dict[str, Any]]] = []
    background_task: asyncio.Future[object] = asyncio.get_running_loop().create_future()

    class _Context:
        def release_admission(self, *, preserve_primary_error: bool = False) -> None:
            release_calls.append(preserve_primary_error)

    context = _Context()

    def _execute_graph(*args, execution_context=None, **kwargs):
        del args, kwargs
        execution_contexts.append(execution_context)
        return {}

    async def _raise_timeout(work, **kwargs):
        del kwargs
        queued_work.append(work)
        raise BlockingWorkTimeoutError(
            "output_assemble_dry_run",
            1,
            background_task,
        )

    app = project_app()

    with (
        patch(
            "haute.routes.pipeline.create_admitted_execution_context",
            return_value=context,
        ),
        patch("haute.routes.pipeline.resolve_interactive_execution_mode", return_value="thread"),
        patch("haute.routes.output_assemble.execute_graph", _execute_graph),
        patch(
            "haute.routes.pipeline.run_blocking_with_response_timeout",
            _raise_timeout,
        ),
    ):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp = await client.post(
                "/api/output-assemble/dry-run",
                json={
                    "graph": _graph_json(_api_input_config(data_path)),
                    "target": {"occurrence": None, "node_id": "out"},
                    "output_mapping": [],
                },
            )

        assert resp.status_code == 504
        assert release_calls == []
        assert len(queued_work) == 1

        queued_work[0]()
        assert execution_contexts == [context]

    background_task.set_result(None)
    await asyncio.sleep(0)
    assert release_calls == [False]


def test_dry_run_process_dispatch_uses_admitted_budget_and_required_policy(project) -> None:
    from haute.routes.output_assemble import OutputAssembleDryRunResponse

    client, data_path = project
    release_calls: list[bool] = []
    calls: list[dict[str, Any]] = []
    budget = IsolatedExecutionBudget(
        operation="output_assemble_dry_run",
        profile=ExecutionProfile.PREVIEW_EAGER,
        memory_limit_bytes=123,
        config_key="test",
        budget_policy="fixed_default",
        process_rss_limit_bytes=456,
    )

    class _Context:
        def release_admission(self, *, preserve_primary_error: bool = False) -> None:
            release_calls.append(preserve_primary_error)

    async def _run_worker(function, *args, **kwargs):
        calls.append({"function": function, "args": args, "kwargs": kwargs})
        return OutputAssembleDryRunResponse(status="ok", document=[], row_count=0)

    with (
        patch(
            "haute.routes.pipeline.create_admitted_execution_context",
            return_value=_Context(),
        ),
        patch("haute.routes.pipeline.isolated_execution_budget", return_value=budget),
        patch(
            "haute.routes.pipeline.resolve_interactive_execution_mode",
            return_value="process",
        ),
        patch(
            "haute.routes.pipeline.resolve_worker_memory_enforcement",
            return_value="required",
        ),
        patch("haute.routes.pipeline.run_in_interactive_worker", _run_worker),
    ):
        resp = client.post(
            "/api/output-assemble/dry-run",
            json={
                "graph": _graph_json(_api_input_config(data_path)),
                "target": {"occurrence": None, "node_id": "out"},
                "output_mapping": [],
            },
        )

    assert resp.status_code == 200
    assert release_calls == [True]
    assert len(calls) == 1
    assert calls[0]["args"][-1] is budget
    assert calls[0]["kwargs"]["absolute_rss_limit_bytes"] == 456
    assert calls[0]["kwargs"]["memory_growth_limit_bytes"] == 123
    assert calls[0]["kwargs"]["require_memory_limit"] is True


def test_dry_run_worker_creates_and_releases_child_context() -> None:
    from haute.routes.output_assemble import _execute_output_assemble_dry_run_worker

    releases: list[bool] = []

    class _Context:
        def release_admission(self, *, preserve_primary_error: bool = False) -> None:
            releases.append(preserve_primary_error)

    budget = IsolatedExecutionBudget(
        operation="output_assemble_dry_run",
        profile=ExecutionProfile.PREVIEW_EAGER,
        memory_limit_bytes=1,
        config_key="test",
        budget_policy="fixed_default",
    )
    with (
        patch(
            "haute.routes.output_assemble.create_isolated_execution_context",
            return_value=_Context(),
        ),
        patch(
            "haute.routes.output_assemble.execute_graph",
            return_value={"out": NodeResult(status="ok", preview=[{"x": 1}], row_count=1)},
        ),
    ):
        response = _execute_output_assemble_dry_run_worker(object(), "out", 10, "live", budget)

    assert response.model_dump() == {
        "status": "ok",
        "document": [{"x": 1}],
        "row_count": 1,
        "error": None,
    }
    assert releases == [True]


@pytest.mark.parametrize(
    ("node_result", "expected_error"),
    [
        (None, "Assembly failed"),
        (NodeResult(status="error", error="mapping failed"), "mapping failed"),
    ],
)
def test_dry_run_worker_returns_explicit_error_for_missing_or_failed_result(
    node_result: NodeResult | None,
    expected_error: str,
) -> None:
    from haute.routes.output_assemble import _execute_output_assemble_dry_run_worker

    releases: list[bool] = []

    class _Context:
        def release_admission(self, *, preserve_primary_error: bool = False) -> None:
            releases.append(preserve_primary_error)

    budget = IsolatedExecutionBudget(
        operation="output_assemble_dry_run",
        profile=ExecutionProfile.PREVIEW_EAGER,
        memory_limit_bytes=1,
        config_key="test",
        budget_policy="fixed_default",
    )
    results = {} if node_result is None else {"out": node_result}
    with (
        patch(
            "haute.routes.output_assemble.create_isolated_execution_context",
            return_value=_Context(),
        ),
        patch("haute.routes.output_assemble.execute_graph", return_value=results),
    ):
        response = _execute_output_assemble_dry_run_worker(object(), "out", 10, "live", budget)

    assert response.status == "error"
    assert response.error == expected_error
    assert releases == [True]


@pytest.mark.parametrize("failure_kind", ["memory", "remote", "crash_memory", "crash"])
def test_dry_run_process_worker_failures_are_mapped_and_parent_admission_is_released(
    project,
    failure_kind: str,
) -> None:
    client, data_path = project
    releases: list[bool] = []

    class _Context:
        def release_admission(self, *, preserve_primary_error: bool = False) -> None:
            releases.append(preserve_primary_error)

    budget = IsolatedExecutionBudget(
        operation="output_assemble_dry_run",
        profile=ExecutionProfile.PREVIEW_EAGER,
        memory_limit_bytes=123,
        config_key="test",
        budget_policy="fixed_default",
    )
    if failure_kind == "memory":
        failure: BaseException = WorkerMemoryLimitError(
            rss_bytes=200,
            rss_limit_bytes=123,
        )
        expected_status = 507
    elif failure_kind == "crash_memory":
        failure = WorkerCrashedError(-9, memory_limited=True)
        expected_status = 507
    elif failure_kind == "crash":
        failure = WorkerCrashedError(3)
        expected_status = 500
    else:
        failure = WorkerRemoteError(
            remote_type="RuntimeError",
            remote_module="builtins",
            remote_message="private child detail",
            remote_traceback="private traceback",
            public_payload=None,
            is_memory=False,
        )
        expected_status = 500

    async def _fail(*_args, **_kwargs):
        raise failure

    with (
        patch(
            "haute.routes.pipeline.create_admitted_execution_context",
            return_value=_Context(),
        ),
        patch("haute.routes.pipeline.isolated_execution_budget", return_value=budget),
        patch(
            "haute.routes.pipeline.resolve_interactive_execution_mode",
            return_value="process",
        ),
        patch("haute.routes.pipeline.run_in_interactive_worker", _fail),
    ):
        response = client.post(
            "/api/output-assemble/dry-run",
            json={
                "graph": _graph_json(_api_input_config(data_path)),
                "target": {"occurrence": None, "node_id": "out"},
                "output_mapping": [],
            },
        )

    assert response.status_code == expected_status
    if failure_kind == "memory":
        assert response.json()["detail"]["reason"] == "worker_rss_limit_exceeded"
    elif failure_kind == "crash_memory":
        assert without_message(response.json()["detail"]) == {
            "error_code": "memory_limit",
            "operation": "output_assemble_dry_run",
            "reason": "worker_may_have_exceeded_memory_limit",
        }
    else:
        assert_unnamed(response.json()["detail"])
        assert "private child detail" not in response.text
    assert releases == [True]


@pytest.mark.parametrize(
    "failure",
    [ContractMismatchError, ContractColumnsMissingError, OutputMappingSchemaError, ConfigError],
)
def test_dry_run_process_worker_contract_failures_are_422_as_in_a_thread(
    project,
    failure: type[Exception],
) -> None:
    client, data_path = project
    remote = WorkerRemoteError(
        remote_type=failure.__name__,
        remote_module=failure.__module__,
        remote_message="Node 'out' is missing columns: premium",
        remote_traceback="private traceback",
        public_payload=None,
        is_memory=False,
    )

    async def _fail(*_args, **_kwargs):
        raise remote

    with (
        patch(
            "haute.routes.pipeline.resolve_interactive_execution_mode",
            return_value="process",
        ),
        patch("haute.routes.pipeline.run_in_interactive_worker", _fail),
    ):
        response = client.post(
            "/api/output-assemble/dry-run",
            json={
                "graph": _graph_json(_api_input_config(data_path)),
                "target": {"occurrence": None, "node_id": "out"},
                "output_mapping": [],
            },
        )

    assert response.status_code == 422
    assert response.json()["detail"] == "Node 'out' is missing columns: premium"


def test_dry_run_process_timeout_releases_parent_admission_immediately(project) -> None:
    client, data_path = project
    releases: list[bool] = []

    class _Context:
        def release_admission(self, *, preserve_primary_error: bool = False) -> None:
            releases.append(preserve_primary_error)

    budget = IsolatedExecutionBudget(
        operation="output_assemble_dry_run",
        profile=ExecutionProfile.PREVIEW_EAGER,
        memory_limit_bytes=1,
        config_key="test",
        budget_policy="fixed_default",
    )

    async def _timeout(*args, **kwargs):
        del args, kwargs
        raise WorkerTimeoutError(1)

    with (
        patch(
            "haute.routes.pipeline.create_admitted_execution_context",
            return_value=_Context(),
        ),
        patch("haute.routes.pipeline.isolated_execution_budget", return_value=budget),
        patch(
            "haute.routes.pipeline.resolve_interactive_execution_mode",
            return_value="process",
        ),
        patch("haute.routes.pipeline.run_in_interactive_worker", _timeout),
        patch("haute.routes.pipeline.run_blocking_with_response_timeout") as thread_run,
    ):
        resp = client.post(
            "/api/output-assemble/dry-run",
            json={
                "graph": _graph_json(_api_input_config(data_path)),
                "target": {"occurrence": None, "node_id": "out"},
                "output_mapping": [],
            },
        )

    assert resp.status_code == 504
    assert releases == [True]
    thread_run.assert_not_called()


def test_dry_run_process_failure_does_not_fall_back_to_thread(project) -> None:
    client, data_path = project

    class _Context:
        def release_admission(self, **kwargs) -> None:
            del kwargs

    budget = IsolatedExecutionBudget(
        operation="output_assemble_dry_run",
        profile=ExecutionProfile.PREVIEW_EAGER,
        memory_limit_bytes=1,
        config_key="test",
        budget_policy="fixed_default",
    )

    async def _fail(*args, **kwargs):
        del args, kwargs
        raise RuntimeError("process failed")

    with (
        patch(
            "haute.routes.pipeline.create_admitted_execution_context",
            return_value=_Context(),
        ),
        patch("haute.routes.pipeline.isolated_execution_budget", return_value=budget),
        patch(
            "haute.routes.pipeline.resolve_interactive_execution_mode",
            return_value="process",
        ),
        patch("haute.routes.pipeline.run_in_interactive_worker", _fail),
        patch("haute.routes.pipeline.run_blocking_with_response_timeout") as thread_run,
    ):
        resp = client.post(
            "/api/output-assemble/dry-run",
            json={
                "graph": _graph_json(_api_input_config(data_path)),
                "target": {"occurrence": None, "node_id": "out"},
                "output_mapping": [],
            },
        )

    assert resp.status_code == 500
    thread_run.assert_not_called()
