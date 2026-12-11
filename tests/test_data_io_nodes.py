"""Node-level tests for the dataInput / dataOutput node types.

Covers the executor path (write_data_output dispatch, preview empty-source
behaviour), the codegen → parse round trip through the config sidecar, and
sidecar persistence key filtering — the change-class obligations for a new
node type (schema-mapping round-trips; struct capability end to end).
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest
from polars.testing import assert_frame_equal

import haute.executor as executor_module
from haute._builders import NodeBuildContext
from haute._config_io import config_path_for_node, load_node_config
from haute._execution_context import ExecutionAdmission, ExecutionContext, ExecutionProfile
from haute._native_memory_limit import native_memory_backend_scope
from haute._node_specs import NODE_TYPE_TO_FOLDER
from haute._polars_io_registry import PolarsIoConfigError
from haute._registry import NODE_REGISTRY, ensure_registry_ready
from haute._types import GraphEdge, GraphNode, NodeData, NodeType, PipelineGraph
from haute._worker_failures import exitcode_looks_memory_limited, worker_memory_detail
from haute.errors import (
    ExecutionError,
    GroupByExecutionUnsupportedError,
    SchemaMismatchError,
    failing_node,
)
from haute.executor import (
    DataOutputDestinationExistsError,
    DataOutputDurabilityError,
    DataOutputPublicationError,
    PreparedDataOutput,
    commit_prepared_data_output,
    discard_prepared_data_output,
    execute_graph,
    prepare_data_output,
    resolve_data_output_path,
    validate_prepared_data_output_identity,
    write_data_output,
)
from haute.projection import ExecutionStrategy, ExecutionStrategyStatus
from haute.routes._isolated_worker_async import WorkerCancellationGate
from haute.schemas import ExecutionMetricsPayload, WriteOutputResponse
from tests._failure_assertions import assert_unnamed
from tests._project import use_project, work_elsewhere
from tests._unportable_destinations import UNPORTABLE_DESTINATIONS, files_in, prepare_exports
from tests.conftest import build_test_input_snapshot

ensure_registry_ready()


def _edge(src: str, tgt: str) -> GraphEdge:
    return GraphEdge(id=f"e_{src}_{tgt}", source=src, target=tgt)


def _data_input_node(nid: str, config: dict) -> GraphNode:
    return GraphNode(id=nid, data=NodeData(label=nid, nodeType=NodeType.DATA_INPUT, config=config))


def _ready_data_input_node(nid: str, config: dict) -> GraphNode:
    """Create a source node after explicitly publishing its test snapshot."""
    build_test_input_snapshot(config)
    return _data_input_node(nid, config)


def _data_output_node(nid: str, config: dict) -> GraphNode:
    return GraphNode(id=nid, data=NodeData(label=nid, nodeType=NodeType.DATA_OUTPUT, config=config))


@pytest.fixture
def struct_frame() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "id": [1, 2, 3],
            "name": ["a", "b", None],
            "tags": [["x", "y"], [], ["z"]],
            "nested": [{"k": 1}, {"k": 2}, {"k": 3}],
        }
    )


class _StubPlan:
    """The seed plan of a write transaction whose graph a unit test never executes."""

    def __enter__(self) -> _StubPlan:
        return self

    def __exit__(self, *exc_info: object) -> None:
        return None

    def handoff(self) -> str:
        return "stub-handoff"


def _stub_plans(monkeypatch: pytest.MonkeyPatch) -> None:
    from haute.routes import pipeline as pipeline_route

    monkeypatch.setattr(pipeline_route, "data_output_seed_plan_request", lambda *_a, **_k: None)
    monkeypatch.setattr(pipeline_route, "open_seed_plan", lambda *_a, **_k: _StubPlan())


def _transaction_context() -> ExecutionContext:
    return ExecutionContext(operation="pipeline_write_output", profile=ExecutionProfile.LAZY_SINK)


class TestExecuteSinkDataOutput:
    @pytest.mark.parametrize(
        ("failure_kind", "expected_kind"),
        [
            (None, None),
            ("contract", "contract"),
            ("bounded", "bounded"),
            ("destination", "destination_exists"),
            ("memory", "memory"),
        ],
    )
    def test_output_worker_closes_admission_and_classifies_expected_failures(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        failure_kind: str | None,
        expected_kind: str | None,
    ) -> None:
        from haute._execution_admission import IsolatedExecutionBudget
        from haute._execution_context import (
            ExecutionMemoryLimitExceededError,
            ExecutionProfile,
        )
        from haute.errors import BoundedMemoryUnsupportedError, PreambleError
        from haute.routes import pipeline as pipeline_route

        releases: list[bool] = []

        class _Context:
            def release_admission(self, *, preserve_primary_error: bool = False) -> None:
                releases.append(preserve_primary_error)

        prepared = PreparedDataOutput(
            response=WriteOutputResponse(status="ok", path="result.parquet"),
            project_root=str(tmp_path),
            display_path="result.parquet",
            final_path=None,
            staging_path=None,
            overwrite=False,
            transactional=True,
        )
        failure: BaseException | None
        if failure_kind == "contract":
            failure = PreambleError("preamble failed")
        elif failure_kind == "bounded":
            failure = BoundedMemoryUnsupportedError("bounded execution unavailable")
        elif failure_kind == "destination":
            failure = DataOutputDestinationExistsError("result.parquet")
        elif failure_kind == "memory":
            failure = ExecutionMemoryLimitExceededError(
                "pipeline_write_output",
                rss_bytes=2,
                limit_bytes=1,
            )
        else:
            failure = None

        def _prepare(*_args, **_kwargs):
            if failure is not None:
                raise failure
            return prepared

        monkeypatch.setattr(
            pipeline_route,
            "create_isolated_execution_context",
            lambda _budget: _Context(),
        )
        monkeypatch.setattr(pipeline_route, "prepare_data_output", _prepare)
        budget = IsolatedExecutionBudget(
            operation="pipeline_write_output",
            profile=ExecutionProfile.LAZY_SINK,
            memory_limit_bytes=1024,
            config_key="test",
            budget_policy="fixed_default",
        )

        outcome = pipeline_route._prepare_data_output_worker(
            PipelineGraph(),
            "sink",
            "batch",
            False,
            None,
            None,
            budget,
        )

        assert outcome.failure_kind == expected_kind
        if failure is None:
            assert outcome.prepared is prepared
        else:
            assert outcome.detail == str(failure)
        assert releases == [True]

    def test_output_worker_does_not_release_when_context_creation_fails(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from haute.routes import pipeline as pipeline_route

        monkeypatch.setattr(
            pipeline_route,
            "create_isolated_execution_context",
            lambda _budget: (_ for _ in ()).throw(RuntimeError("context failed")),
        )
        with pytest.raises(RuntimeError, match="context failed"):
            pipeline_route._prepare_data_output_worker(
                PipelineGraph(),
                "sink",
                "batch",
                False,
                None,
                None,
                SimpleNamespace(),  # type: ignore[arg-type]
            )

    @pytest.mark.parametrize("primary_failure", [False, True])
    def test_output_transaction_cleanup_failure_preserves_primary_error(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        primary_failure: bool,
    ) -> None:
        from haute.routes import pipeline as pipeline_route

        _stub_plans(monkeypatch)

        final = tmp_path / "result.parquet"
        staging = tmp_path / ".result.haute-stage-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.parquet"
        prepared = PreparedDataOutput(
            response=WriteOutputResponse(status="ok", path="result.parquet"),
            project_root=str(tmp_path),
            display_path="result.parquet",
            final_path=str(final),
            staging_path=str(staging),
            overwrite=False,
            transactional=False,
        )
        outcome: object = (
            object()
            if primary_failure
            else pipeline_route._OutputWriteWorkerOutcome(prepared=prepared)
        )
        monkeypatch.setattr(
            pipeline_route,
            "run_isolated_worker",
            lambda *_args, **_kwargs: outcome,
        )
        monkeypatch.setattr(
            pipeline_route,
            "validate_prepared_data_output_identity",
            lambda *_args, **_kwargs: None,
        )
        monkeypatch.setattr(
            pipeline_route,
            "commit_prepared_data_output",
            lambda *_args, **_kwargs: prepared.response,
        )
        cleanup_failure = OSError("cleanup failed")
        monkeypatch.setattr(
            pipeline_route,
            "discard_prepared_data_output",
            lambda _prepared: (_ for _ in ()).throw(cleanup_failure),
        )
        monkeypatch.setattr(
            pipeline_route,
            "discard_data_output_staging_path",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(cleanup_failure),
        )

        with pytest.raises((RuntimeError, OSError)) as raised:
            pipeline_route._output_write_transaction(
                PipelineGraph(),
                "sink",
                "batch",
                tmp_path,
                False,
                final,
                staging,
                SimpleNamespace(memory_limit_bytes=1024),  # type: ignore[arg-type]
                WorkerCancellationGate(),
                display_path="result.parquet",
                execution_context=_transaction_context(),
            )

        if primary_failure:
            assert "invalid outcome" in str(raised.value)
            assert "cleanup failed" in "\n".join(raised.value.__notes__)
        else:
            assert raised.value is cleanup_failure

    def test_output_transaction_rejects_cancelled_and_incomplete_worker_outcomes(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from haute._worker_failures import WorkerStoppedError
        from haute.routes import pipeline as pipeline_route

        _stub_plans(monkeypatch)

        gate = WorkerCancellationGate()
        gate.request()
        with pytest.raises(WorkerStoppedError):
            pipeline_route._output_write_transaction(
                PipelineGraph(),
                "sink",
                "batch",
                tmp_path,
                False,
                None,
                None,
                SimpleNamespace(memory_limit_bytes=1024),  # type: ignore[arg-type]
                gate,
                display_path="database",
                execution_context=_transaction_context(),
            )

        monkeypatch.setattr(
            pipeline_route,
            "run_isolated_worker",
            lambda *_args, **_kwargs: pipeline_route._OutputWriteWorkerOutcome(),
        )
        with pytest.raises(RuntimeError, match="omitted its prepared result"):
            pipeline_route._output_write_transaction(
                PipelineGraph(),
                "sink",
                "batch",
                tmp_path,
                False,
                None,
                None,
                SimpleNamespace(memory_limit_bytes=1024),  # type: ignore[arg-type]
                WorkerCancellationGate(),
                display_path="database",
                execution_context=_transaction_context(),
            )

        monkeypatch.setattr(
            pipeline_route,
            "run_isolated_worker",
            lambda *_args, **_kwargs: pipeline_route._OutputWriteWorkerOutcome(
                failure_kind="bounded",
                detail="bounded failure",
            ),
        )
        with pytest.raises(pipeline_route._OutputWriteWorkerError, match="bounded failure"):
            pipeline_route._output_write_transaction(
                PipelineGraph(),
                "sink",
                "batch",
                tmp_path,
                False,
                None,
                None,
                SimpleNamespace(memory_limit_bytes=1024),  # type: ignore[arg-type]
                WorkerCancellationGate(),
                display_path="database",
                execution_context=_transaction_context(),
            )

    @pytest.mark.parametrize(
        ("failure_kind", "expected_reason"),
        [
            ("rss", "worker_rss_limit_exceeded"),
            ("unsupported", "native_memory_cap_unavailable"),
            ("remote_native", "native_memory_cap_unavailable"),
            ("crashed", "worker_may_have_exceeded_memory_limit"),
            ("generic", "worker_memory_limit"),
        ],
    )
    def test_output_memory_detail_preserves_only_parent_verified_evidence(
        self,
        failure_kind: str,
        expected_reason: str,
    ) -> None:
        from haute._worker_failures import (
            WorkerCrashedError,
            WorkerMemoryLimitError,
            WorkerMemoryLimitUnsupportedError,
            WorkerRemoteError,
        )

        if failure_kind == "rss":
            failure: BaseException = WorkerMemoryLimitError(
                rss_bytes=200,
                rss_limit_bytes=100,
            )
        elif failure_kind == "unsupported":
            failure = WorkerMemoryLimitUnsupportedError(memory_limit_bytes=100)
        elif failure_kind == "remote_native":
            failure = WorkerRemoteError(
                remote_type="NativeMemoryLimitUnsupportedError",
                remote_message="unsupported",
                remote_traceback="traceback",
                is_memory=False,
            )
        elif failure_kind == "crashed":
            failure = WorkerCrashedError(1, memory_limited=exitcode_looks_memory_limited(1, 100))
        else:
            failure = RuntimeError("generic")

        payload = worker_memory_detail(
            failure,
            operation="pipeline_write_output",
            memory_limit_bytes=None if failure_kind == "generic" else 100,
        )

        assert payload["reason"] == expected_reason
        assert ("memory_limit_bytes" in payload) is (failure_kind != "generic")
        if failure_kind == "rss":
            assert payload["rss_bytes"] == 200
            assert payload["rss_limit_bytes"] == 100

    def test_parent_manifest_identity_validator_rejects_altered_worker_fields(
        self, tmp_path: Path
    ) -> None:
        final = tmp_path / "result.parquet"
        staging = tmp_path / ".result.haute-stage-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.parquet"
        prepared = PreparedDataOutput(
            response=WriteOutputResponse(status="ok", path="result.parquet"),
            project_root=str(tmp_path),
            display_path="result.parquet",
            final_path=str(final),
            staging_path=str(staging),
            overwrite=False,
            transactional=False,
        )
        expected = dict(
            project_root=str(tmp_path),
            display_path="result.parquet",
            final_path=final,
            staging_path=staging,
            overwrite=False,
            transactional=False,
        )

        for changed in (
            {"project_root": str(tmp_path / "other")},
            {"display_path": "other.parquet"},
            {"final_path": str(tmp_path / "other.parquet")},
            {
                "staging_path": str(
                    tmp_path / ".other.haute-stage-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.parquet"
                )
            },
            {"overwrite": True},
            {"transactional": True},
            {"overwrite": 0},
        ):
            with pytest.raises((TypeError, ValueError), match="parent request|PreparedDataOutput"):
                validate_prepared_data_output_identity(replace(prepared, **changed), **expected)

        with pytest.raises(TypeError, match="PreparedDataOutput"):
            validate_prepared_data_output_identity(object(), **expected)  # type: ignore[arg-type]

        transactional = replace(
            prepared,
            final_path=None,
            staging_path=None,
            transactional=True,
        )
        validate_prepared_data_output_identity(
            transactional,
            project_root=tmp_path,
            display_path="result.parquet",
            final_path=None,
            staging_path=None,
            overwrite=False,
            transactional=True,
        )

    def test_parent_transaction_cleanup_ignores_child_named_decoy(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from haute.routes import pipeline as pipeline_route

        _stub_plans(monkeypatch)

        final = tmp_path / "result.parquet"
        staging = tmp_path / ".result.haute-stage-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.parquet"
        decoy = tmp_path / ".decoy.haute-stage-bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb.parquet"
        staging.write_bytes(b"known parent stage")
        decoy.write_bytes(b"child decoy")
        child_prepared = PreparedDataOutput(
            response=WriteOutputResponse(status="ok", path="result.parquet"),
            project_root=str(tmp_path),
            display_path="result.parquet",
            final_path=str(final),
            staging_path=str(decoy),
            overwrite=False,
            transactional=False,
        )
        outcome = pipeline_route._OutputWriteWorkerOutcome(prepared=child_prepared)
        monkeypatch.setattr(
            pipeline_route,
            "run_isolated_worker",
            lambda *_args, **_kwargs: outcome,
        )

        with pytest.raises(ValueError, match="staging_path.*parent request"):
            pipeline_route._output_write_transaction(
                graph=None,  # type: ignore[arg-type]
                output_node_id="sink",
                source="batch",
                project_root=tmp_path,
                overwrite=False,
                final_path=final,
                staging_path=staging,
                budget=SimpleNamespace(memory_limit_bytes=1),  # type: ignore[arg-type]
                cancellation_requested=WorkerCancellationGate(),
                display_path="result.parquet",
                execution_context=_transaction_context(),
            )

        assert not staging.exists()
        assert decoy.read_bytes() == b"child decoy"

    def test_parent_does_not_publish_file_after_request_cancellation(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import hashlib

        from haute._worker_failures import WorkerStoppedError
        from haute.routes import pipeline as pipeline_route

        _stub_plans(monkeypatch)

        final = tmp_path / "result.parquet"
        staging = tmp_path / ".result.haute-stage-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.parquet"
        payload = b"completed child output"
        staging.write_bytes(payload)
        prepared = PreparedDataOutput(
            response=WriteOutputResponse(status="ok", path="result.parquet"),
            project_root=str(tmp_path),
            display_path="result.parquet",
            final_path=str(final),
            staging_path=str(staging),
            overwrite=False,
            size_bytes=len(payload),
            sha256=hashlib.sha256(payload).hexdigest(),
            transactional=False,
        )
        outcome = pipeline_route._OutputWriteWorkerOutcome(prepared=prepared)
        cancellation_requested = WorkerCancellationGate()

        def return_after_cancellation(*_args, **_kwargs):
            cancellation_requested.request()
            return outcome

        monkeypatch.setattr(
            pipeline_route,
            "run_isolated_worker",
            return_after_cancellation,
        )

        with pytest.raises(WorkerStoppedError):
            pipeline_route._output_write_transaction(
                graph=None,  # type: ignore[arg-type]
                output_node_id="sink",
                source="batch",
                project_root=tmp_path,
                overwrite=False,
                final_path=final,
                staging_path=staging,
                budget=SimpleNamespace(memory_limit_bytes=1),  # type: ignore[arg-type]
                cancellation_requested=cancellation_requested,
                display_path="result.parquet",
                execution_context=_transaction_context(),
            )

        assert not final.exists()
        assert not staging.exists()

    def test_transactional_manifest_rejects_empty_sha256(self, tmp_path: Path) -> None:
        prepared = PreparedDataOutput(
            response=WriteOutputResponse(status="ok", path="database"),
            project_root=str(tmp_path),
            display_path="database",
            final_path=None,
            staging_path=None,
            overwrite=False,
            sha256="",
            transactional=True,
        )

        with pytest.raises(ValueError, match="unexpected file manifest"):
            commit_prepared_data_output(prepared)

    def test_cancelled_parent_cannot_accept_transactional_output_result(
        self,
        tmp_path: Path,
    ) -> None:
        from haute._worker_failures import WorkerStoppedError

        prepared = PreparedDataOutput(
            response=WriteOutputResponse(status="ok", path="database"),
            project_root=str(tmp_path),
            display_path="database",
            final_path=None,
            staging_path=None,
            overwrite=False,
            transactional=True,
        )
        gate = WorkerCancellationGate()
        gate.request()

        with pytest.raises(WorkerStoppedError):
            commit_prepared_data_output(
                prepared,
                publication_guard=gate.publication_guard(),
            )

    """write_data_output dispatches dataOutput nodes through the format registry."""

    def test_file_output_is_invisible_until_parent_commit(self, haute_scratch) -> None:
        source = haute_scratch / "input.parquet"
        pl.DataFrame({"value": [1, 2]}).write_parquet(source)
        destination = haute_scratch / "result.parquet"
        staging = haute_scratch / ".result.haute-stage-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.parquet"
        graph = PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "din",
                    {"input_type": "file", "format": "parquet", "path": str(source)},
                ),
                _data_output_node(
                    "dout",
                    {"output_type": "file", "format": "parquet", "path": str(destination)},
                ),
            ],
            edges=[_edge("din", "dout")],
        )

        prepared = prepare_data_output(graph, "dout", staging_path=staging)
        try:
            assert staging.is_file()
            assert not destination.exists()
            result = commit_prepared_data_output(prepared)
        finally:
            discard_prepared_data_output(prepared)

        assert result.row_count == 2
        assert destination.is_file()
        assert not staging.exists()

    @pytest.mark.parametrize("caller_supplies_context", [False, True])
    def test_lazy_sink_writes_group_by_pipeline_with_or_without_caller_context(
        self,
        haute_scratch: Path,
        caller_supplies_context: bool,
    ) -> None:
        source = haute_scratch / "claims.parquet"
        pl.DataFrame(
            {
                "quote_id": ["q1", "q1", "q2"],
                "amount_paid": [10.0, 20.0, 30.0],
            }
        ).write_parquet(source)
        destination = haute_scratch / "claims_agg.parquet"
        graph = PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "claims",
                    {"input_type": "file", "format": "parquet", "path": str(source)},
                ),
                GraphNode(
                    id="claims_agg",
                    data=NodeData(
                        label="claims_agg",
                        nodeType=NodeType.POLARS,
                        config={
                            "contract": "opaque",
                            "code": (
                                "df = claims.group_by('quote_id').agg("
                                "pl.col('amount_paid').sum().alias('total_incurred'))"
                            ),
                        },
                    ),
                ),
                _data_output_node(
                    "batch_output",
                    {
                        "output_type": "file",
                        "format": "parquet",
                        "path": str(destination),
                    },
                ),
            ],
            edges=[
                _edge("claims", "claims_agg"),
                _edge("claims_agg", "batch_output"),
            ],
        )
        memory_limit = 1024**3
        admission = ExecutionAdmission(
            operation="pipeline_write_output",
            profile=ExecutionProfile.LAZY_SINK,
            memory_limit_bytes=memory_limit,
            rss_at_admission_bytes=0,
            rss_limit_bytes=memory_limit,
            headroom_bytes=memory_limit,
            config_key="test",
        )
        context = ExecutionContext(
            operation="pipeline_write_output",
            profile=ExecutionProfile.LAZY_SINK,
            memory_limit_bytes=memory_limit,
            memory_baseline_bytes=0,
            rss_limit_bytes=memory_limit,
            admission=admission,
            memory_sampler=lambda: 0,
        )

        result = write_data_output(
            graph,
            "batch_output",
            source="batch",
            execution_context=context if caller_supplies_context else None,
            project_root=haute_scratch,
        )

        assert result.row_count == 2
        if caller_supplies_context:
            assert context.projection_plan is not None
            assert context.projection_plan.strategy.value == "materialisation-boundary"
            assert context.projection_plan.projection_plan.materialisation_boundaries == frozenset(
                {"claims_agg"}
            )
        assert_frame_equal(
            pl.read_parquet(destination).sort("quote_id"),
            pl.DataFrame(
                {
                    "quote_id": ["q1", "q2"],
                    "total_incurred": [30.0, 30.0],
                }
            ),
        )

    def test_lazy_sink_runs_an_unprovable_group_by_conservatively_under_a_native_cap(
        self,
        haute_scratch: Path,
    ) -> None:
        source = haute_scratch / "claims.parquet"
        pl.DataFrame(
            {
                "quote_id": ["q1", "q1", "q2"],
                "amount_paid": [10.0, 20.0, 30.0],
            }
        ).write_parquet(source)
        destination = haute_scratch / "claims_agg.parquet"
        graph = PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "claims",
                    {"input_type": "file", "format": "parquet", "path": str(source)},
                ),
                GraphNode(
                    id="claims_agg",
                    data=NodeData(
                        label="claims_agg",
                        nodeType=NodeType.POLARS,
                        config={
                            "contract": "opaque",
                            "code": (
                                "df = claims.unpivot(index=['quote_id'])\n"
                                "df = df.group_by('quote_id').agg("
                                "pl.col('value').sum().alias('total'))"
                            ),
                        },
                    ),
                ),
                _data_output_node(
                    "batch_output",
                    {
                        "output_type": "file",
                        "format": "parquet",
                        "path": str(destination),
                    },
                ),
            ],
            edges=[
                _edge("claims", "claims_agg"),
                _edge("claims_agg", "batch_output"),
            ],
        )

        def _context() -> ExecutionContext:
            memory_limit = 1024**3
            admission = ExecutionAdmission(
                operation="pipeline_write_output",
                profile=ExecutionProfile.LAZY_SINK,
                memory_limit_bytes=memory_limit,
                rss_at_admission_bytes=0,
                rss_limit_bytes=memory_limit,
                headroom_bytes=memory_limit,
                config_key="test",
            )
            return ExecutionContext(
                operation="pipeline_write_output",
                profile=ExecutionProfile.LAZY_SINK,
                memory_limit_bytes=memory_limit,
                memory_baseline_bytes=0,
                rss_limit_bytes=memory_limit,
                admission=admission,
                memory_sampler=lambda: 0,
            )

        # Without a native cap, the unprovable group-by is refused.
        with pytest.raises(GroupByExecutionUnsupportedError):
            write_data_output(
                graph,
                "batch_output",
                source="batch",
                execution_context=_context(),
                project_root=haute_scratch,
            )
        assert not destination.exists()

        context = _context()
        with native_memory_backend_scope("windows_job"):
            write_data_output(
                graph,
                "batch_output",
                source="batch",
                execution_context=context,
                project_root=haute_scratch,
            )

        assert context.projection_plan is not None
        assert context.projection_plan.strategy is ExecutionStrategy.FULL_WIDTH_CONSERVATIVE
        assert context.projection_plan.status is ExecutionStrategyStatus.WARNED
        expected = (
            pl.read_parquet(source)
            .unpivot(index=["quote_id"])
            .group_by("quote_id")
            .agg(pl.col("value").sum().alias("total"))
        )
        assert_frame_equal(
            pl.read_parquet(destination).sort("quote_id"),
            expected.sort("quote_id"),
        )
        payload = context.metrics_payload(status="completed")
        assert payload["execution_strategy"]["status"] == "warned"
        ExecutionMetricsPayload.model_validate(payload)

        # The capped run captured the aggregate, so a later uncapped write
        # reads that snapshot and runs no group-by at all.
        destination.unlink()
        uncapped = _context()
        write_data_output(
            graph,
            "batch_output",
            source="batch",
            execution_context=uncapped,
            project_root=haute_scratch,
        )
        assert [
            seed["node_id"]
            for seed in uncapped.metrics_payload(status="completed")["shared_snapshot_seeds"]
        ] == ["claims_agg"]
        assert_frame_equal(
            pl.read_parquet(destination).sort("quote_id"),
            expected.sort("quote_id"),
        )

    def test_parent_rejects_tampered_output_stage_without_replacing_target(
        self, haute_scratch
    ) -> None:
        source = haute_scratch / "input.parquet"
        pl.DataFrame({"value": [1]}).write_parquet(source)
        destination = haute_scratch / "result.parquet"
        destination.write_bytes(b"previous")
        staging = haute_scratch / ".result.haute-stage-bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb.parquet"
        graph = PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "din",
                    {"input_type": "file", "format": "parquet", "path": str(source)},
                ),
                _data_output_node(
                    "dout",
                    {"output_type": "file", "format": "parquet", "path": str(destination)},
                ),
            ],
            edges=[_edge("din", "dout")],
        )

        prepared = prepare_data_output(
            graph,
            "dout",
            staging_path=staging,
            overwrite=True,
        )
        staging.write_bytes(b"tampered")
        try:
            with pytest.raises(RuntimeError, match="signature"):
                commit_prepared_data_output(prepared)
        finally:
            discard_prepared_data_output(prepared)

        assert destination.read_bytes() == b"previous"

    def test_parent_rejects_hard_linked_output_stage(self, tmp_path: Path) -> None:
        import hashlib
        import os

        destination = tmp_path / "result.parquet"
        staging = tmp_path / ".result.haute-stage-cccccccccccccccccccccccccccccccc.parquet"
        external = tmp_path / "external.parquet"
        payload = b"completed output"
        external.write_bytes(payload)
        try:
            os.link(external, staging)
        except OSError:
            pytest.skip("hard links are unavailable on this filesystem")
        prepared = PreparedDataOutput(
            response=WriteOutputResponse(status="ok", path="result.parquet"),
            project_root=str(tmp_path),
            display_path="result.parquet",
            final_path=str(destination),
            staging_path=str(staging),
            overwrite=False,
            size_bytes=len(payload),
            sha256=hashlib.sha256(payload).hexdigest(),
            transactional=False,
        )

        with pytest.raises(RuntimeError, match="hard-linked"):
            commit_prepared_data_output(prepared)

        assert not destination.exists()
        assert external.read_bytes() == payload

    def test_data_input_to_data_output_ndjson_round_trip(self, haute_scratch, struct_frame) -> None:
        src_path = haute_scratch / "in.parquet"
        struct_frame.write_parquet(src_path)
        out_path = haute_scratch / "out" / "result.jsonl"

        graph = PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "din",
                    {
                        "input_type": "file",
                        "format": "parquet",
                        "path": str(src_path),
                    },
                ),
                _data_output_node(
                    "dout",
                    {
                        "output_type": "file",
                        "format": "ndjson",
                        "path": str(out_path),
                    },
                ),
            ],
            edges=[_edge("din", "dout")],
        )
        result = write_data_output(graph, "dout")

        assert result.status == "ok"
        assert result.row_count == 3  # streaming sink → re-scanned via scan_ndjson
        assert result.format == "ndjson"
        read_back = pl.read_ndjson(out_path)
        # NDJSON carries lists and structs natively; full-frame equality holds
        # for this fixture (the research's byte-identity leg is ported in the
        # round-trip suite; this asserts the node-level path preserves values).
        assert_frame_equal(read_back, struct_frame)

    def test_a_write_removes_the_staged_copies_an_earlier_write_cut_short_left(
        self, haute_scratch: Path, struct_frame: pl.DataFrame
    ) -> None:
        """SRV-05: a Write killed as it published its file left its staged copy beside the
        output; the next Write to that destination removes it, however recent, since it
        holds the destination's lock and no other Write of it can be live. Another
        destination's copy stays."""

        src_path = haute_scratch / "in.parquet"
        struct_frame.write_parquet(src_path)
        outputs = haute_scratch / "outputs"
        outputs.mkdir()
        left = outputs / f".result.haute-stage-{'a' * 32}.parquet"
        other = outputs / f".other.haute-stage-{'c' * 32}.parquet"
        left.write_bytes(b"a cut-short Write's copy")
        other.write_bytes(b"a cut-short Write's copy")
        recent = outputs / f".result.haute-stage-{'b' * 32}.parquet"
        recent.write_bytes(b"a copy left a moment ago")
        graph = PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "din", {"input_type": "file", "format": "parquet", "path": str(src_path)}
                ),
                _data_output_node(
                    "dout",
                    {
                        "output_type": "file",
                        "format": "parquet",
                        "path": str(outputs / "result.parquet"),
                    },
                ),
            ],
            edges=[_edge("din", "dout")],
        )

        write_data_output(graph, "dout")

        assert sorted(path.name for path in outputs.iterdir()) == sorted(
            ["result.parquet", other.name]
        )

    def test_a_write_s_staged_copies_are_removed_only_under_its_destination_s_lock(
        self, tmp_path: Path
    ) -> None:
        from haute.executor import (
            data_output_destination_lock,
            remove_leftover_data_output_staging,
        )

        final = tmp_path / "result.parquet"
        left = tmp_path / f".result.haute-stage-{'a' * 32}.parquet"
        left.write_bytes(b"a dead Write's copy")

        with pytest.raises(RuntimeError, match="only under its destination's lock"):
            remove_leftover_data_output_staging(final)
        assert left.exists()
        with data_output_destination_lock(final):
            remove_leftover_data_output_staging(final)
        assert not left.exists()

    def test_eager_write_format_reports_row_count(self, haute_scratch, struct_frame) -> None:
        src_path = haute_scratch / "in.parquet"
        struct_frame.write_parquet(src_path)
        out_path = haute_scratch / "out.json"

        graph = PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "din",
                    {
                        "input_type": "file",
                        "format": "parquet",
                        "path": str(src_path),
                    },
                ),
                _data_output_node(
                    "dout",
                    {
                        "output_type": "file",
                        "format": "json",
                        "path": str(out_path),
                        "mode": "write",
                    },
                ),
            ],
            edges=[_edge("din", "dout")],
        )
        result = write_data_output(graph, "dout")

        assert result.row_count == 3  # eager write → df.height, no re-scan
        parsed = json.loads(out_path.read_text(encoding="utf-8"))
        assert len(parsed) == 3

    def test_missing_output_path_raises(self, haute_scratch, struct_frame) -> None:
        src_path = haute_scratch / "in.parquet"
        struct_frame.write_parquet(src_path)
        graph = PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "din",
                    {
                        "input_type": "file",
                        "format": "parquet",
                        "path": str(src_path),
                    },
                ),
                _data_output_node(
                    "dout",
                    {"output_type": "file", "format": "parquet"},
                ),
            ],
            edges=[_edge("din", "dout")],
        )
        with pytest.raises(ValueError, match="requires a non-empty 'path'"):
            write_data_output(graph, "dout")

    def test_unknown_format_fails_loudly(self, haute_scratch, struct_frame) -> None:
        src_path = haute_scratch / "in.parquet"
        struct_frame.write_parquet(src_path)
        graph = PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "din",
                    {
                        "input_type": "file",
                        "format": "parquet",
                        "path": str(src_path),
                    },
                ),
                _data_output_node(
                    "dout",
                    {"output_type": "file", "format": "sas", "path": "x"},
                ),
            ],
            edges=[_edge("din", "dout")],
        )
        with pytest.raises(PolarsIoConfigError, match="Supported formats"):
            write_data_output(graph, "dout")

    def test_a_failure_surfacing_at_the_write_names_the_data_output(self, haute_scratch) -> None:
        """A cast fails on the data only when the write collects the plan, so no node was
        running when Polars raised: the write names the Data Output it was writing."""
        src_path = haute_scratch / "in.parquet"
        pl.DataFrame({"code": ["1", "2", "x"]}).write_parquet(src_path)
        graph = PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "din", {"input_type": "file", "format": "parquet", "path": str(src_path)}
                ),
                GraphNode(
                    id="cast",
                    data=NodeData(
                        label="cast",
                        nodeType=NodeType.POLARS,
                        config={"code": "df = din.with_columns(pl.col('code').cast(pl.Int64))"},
                    ),
                ),
                GraphNode(
                    id="dout",
                    data=NodeData(
                        label="Monthly extract",
                        nodeType=NodeType.DATA_OUTPUT,
                        config={
                            "output_type": "file",
                            "format": "parquet",
                            "path": str(haute_scratch / "out.parquet"),
                        },
                    ),
                ),
            ],
            edges=[_edge("din", "cast"), _edge("cast", "dout")],
        )

        with pytest.raises(ExecutionError, match="'Monthly extract'") as raised:
            write_data_output(graph, "dout")
        assert failing_node(raised.value) == "dout"
        assert isinstance(raised.value.__cause__, pl.exceptions.PolarsError)

    def test_non_output_node_is_rejected_before_execution(self) -> None:
        graph = PipelineGraph(
            nodes=[_data_input_node("din", {})],
            edges=[],
        )

        with pytest.raises(ValueError, match="is not a Data Output"):
            write_data_output(graph, "din")

    @pytest.mark.parametrize(
        ("selected_columns", "message"),
        [
            ("id", "setting 'selected_columns': Input should be a valid list"),
            (["id", ""], "must contain non-empty string names"),
        ],
    )
    def test_selected_columns_shape_is_validated_before_execution(
        self,
        haute_scratch: Path,
        selected_columns: object,
        message: str,
    ) -> None:
        graph = PipelineGraph(
            nodes=[
                _data_output_node(
                    "dout",
                    {
                        "output_type": "file",
                        "format": "parquet",
                        "path": str(haute_scratch / "out.parquet"),
                        "arguments": {},
                        "selected_columns": selected_columns,
                    },
                )
            ],
            edges=[],
        )

        with pytest.raises(ValueError, match=message):
            write_data_output(graph, "dout")

    def test_failed_file_write_preserves_existing_target(
        self,
        haute_scratch,
        monkeypatch: pytest.MonkeyPatch,
        struct_frame,
    ) -> None:
        src_path = haute_scratch / "in.parquet"
        struct_frame.write_parquet(src_path)
        out_path = haute_scratch / "result.parquet"
        original = b"existing-complete-output"
        out_path.write_bytes(original)
        graph = PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "din",
                    {
                        "input_type": "file",
                        "format": "parquet",
                        "path": str(src_path),
                    },
                ),
                _data_output_node(
                    "dout",
                    {
                        "output_type": "file",
                        "format": "parquet",
                        "path": str(out_path),
                    },
                ),
            ],
            edges=[_edge("din", "dout")],
        )

        def fail_after_partial_write(_frame, _config, *, resolved_path, **_kwargs):
            resolved_path.write_bytes(b"partial")
            raise RuntimeError("writer failed")

        monkeypatch.setattr(
            "haute._polars_io_registry.write_polars_output",
            fail_after_partial_write,
        )
        with pytest.raises(RuntimeError, match="writer failed"):
            write_data_output(graph, "dout", overwrite=True)

        assert out_path.read_bytes() == original
        assert list(haute_scratch.glob(".*.haute-stage-*")) == []

    def test_failed_streaming_row_count_preserves_existing_target(
        self,
        haute_scratch,
        monkeypatch: pytest.MonkeyPatch,
        struct_frame,
    ) -> None:
        src_path = haute_scratch / "in.parquet"
        struct_frame.write_parquet(src_path)
        out_path = haute_scratch / "result.jsonl"
        original = b"existing-complete-output"
        out_path.write_bytes(original)
        graph = PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "din",
                    {
                        "input_type": "file",
                        "format": "parquet",
                        "path": str(src_path),
                    },
                ),
                _data_output_node(
                    "dout",
                    {
                        "output_type": "file",
                        "format": "ndjson",
                        "path": str(out_path),
                    },
                ),
            ],
            edges=[_edge("din", "dout")],
        )

        def fail_row_count(_path):
            raise RuntimeError("row count failed")

        monkeypatch.setattr(pl, "scan_ndjson", fail_row_count)
        with pytest.raises(RuntimeError, match="row count failed"):
            write_data_output(graph, "dout", overwrite=True)

        assert out_path.read_bytes() == original
        assert list(haute_scratch.glob(".*.haute-stage-*")) == []

    def test_containment_is_rechecked_before_atomic_publish(
        self,
        haute_scratch,
        monkeypatch: pytest.MonkeyPatch,
        struct_frame,
    ) -> None:
        src_path = haute_scratch / "in.parquet"
        struct_frame.write_parquet(src_path)
        out_path = haute_scratch / "result.parquet"
        original = b"existing-complete-output"
        out_path.write_bytes(original)
        graph = PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "din",
                    {
                        "input_type": "file",
                        "format": "parquet",
                        "path": str(src_path),
                    },
                ),
                _data_output_node(
                    "dout",
                    {
                        "output_type": "file",
                        "format": "parquet",
                        "path": str(out_path),
                    },
                ),
            ],
            edges=[_edge("din", "dout")],
        )
        original_validator = executor_module._validate_output_publish_paths
        validation_count = 0

        def reject_publish_after_write(final_path, staging_path, *, project_root):
            nonlocal validation_count
            validation_count += 1
            if validation_count == 2:
                raise ValueError("Data output path resolves outside the project root")
            return original_validator(final_path, staging_path, project_root=project_root)

        monkeypatch.setattr(
            executor_module,
            "_validate_output_publish_paths",
            reject_publish_after_write,
        )

        with pytest.raises(ValueError, match="outside the project root"):
            write_data_output(
                graph,
                "dout",
                project_root=haute_scratch,
                overwrite=True,
            )

        assert validation_count == 2
        assert out_path.read_bytes() == original
        assert list(haute_scratch.glob(".*.haute-stage-*")) == []

    def test_existing_destination_is_rejected_before_graph_execution(
        self,
        haute_scratch: Path,
        monkeypatch: pytest.MonkeyPatch,
        struct_frame: pl.DataFrame,
    ) -> None:
        src_path = haute_scratch / "in.parquet"
        struct_frame.write_parquet(src_path)
        out_path = haute_scratch / "result.parquet"
        original = b"existing-complete-output"
        out_path.write_bytes(original)
        graph = PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "din",
                    {
                        "input_type": "file",
                        "format": "parquet",
                        "path": str(src_path),
                    },
                ),
                _data_output_node(
                    "dout",
                    {
                        "output_type": "file",
                        "format": "parquet",
                        "path": str(out_path),
                    },
                ),
            ],
            edges=[_edge("din", "dout")],
        )

        def unexpected_execution(*_args, **_kwargs):
            raise AssertionError("graph execution started before collision preflight")

        monkeypatch.setattr(executor_module, "walk_graph", unexpected_execution)

        with pytest.raises(DataOutputDestinationExistsError) as exc:
            write_data_output(graph, "dout")

        assert exc.value.display_path == str(out_path)
        assert out_path.read_bytes() == original

    def test_overwrite_true_replaces_existing_destination(
        self, haute_scratch: Path, struct_frame: pl.DataFrame
    ) -> None:
        src_path = haute_scratch / "in.parquet"
        struct_frame.write_parquet(src_path)
        out_path = haute_scratch / "result.parquet"
        out_path.write_bytes(b"old")
        graph = PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "din",
                    {
                        "input_type": "file",
                        "format": "parquet",
                        "path": str(src_path),
                    },
                ),
                _data_output_node(
                    "dout",
                    {
                        "output_type": "file",
                        "format": "parquet",
                        "path": str(out_path),
                    },
                ),
            ],
            edges=[_edge("din", "dout")],
        )

        result = write_data_output(graph, "dout", overwrite=True)

        assert result.row_count == 3
        assert_frame_equal(pl.read_parquet(out_path), struct_frame)

    def test_no_overwrite_publication_race_preserves_competing_file(
        self,
        haute_scratch: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        src_path = haute_scratch / "in.parquet"
        pl.DataFrame({"x": [1]}).write_parquet(src_path)
        out_path = haute_scratch / "result.parquet"
        graph = PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "din",
                    {
                        "input_type": "file",
                        "format": "parquet",
                        "path": str(src_path),
                    },
                ),
                _data_output_node(
                    "dout",
                    {
                        "output_type": "file",
                        "format": "parquet",
                        "path": str(out_path),
                    },
                ),
            ],
            edges=[_edge("din", "dout")],
        )

        def write_then_race(_frame, _config, *, resolved_path, **_kwargs):
            pl.DataFrame({"x": [1]}).write_parquet(resolved_path)
            out_path.write_bytes(b"competing-publisher")
            return 1

        monkeypatch.setattr(
            "haute._polars_io_registry.write_polars_output",
            write_then_race,
        )

        with pytest.raises(DataOutputDestinationExistsError):
            write_data_output(graph, "dout")

        assert out_path.read_bytes() == b"competing-publisher"
        assert list(haute_scratch.glob(".*.haute-stage-*")) == []

    def test_windows_create_only_publication_uses_rename_not_link(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        stage = tmp_path / "stage.parquet"
        target = tmp_path / "result.parquet"
        stage.write_bytes(b"output")
        calls: list[tuple[Path, Path]] = []
        cleanup_calls: list[Path] = []
        original_rename = executor_module.os.rename

        def record_rename(source: Path, destination: Path) -> None:
            calls.append((source, destination))
            original_rename(source, destination)

        def unexpected_link(*_args: object, **_kwargs: object) -> None:
            raise AssertionError("Windows publication must not use hard links")

        def record_cleanup(path: Path, *, project_root: str | Path | None) -> None:
            cleanup_calls.append(path)

        monkeypatch.setattr(executor_module, "_IS_WINDOWS", True)
        monkeypatch.setattr(executor_module.os, "rename", record_rename)
        monkeypatch.setattr(executor_module.os, "link", unexpected_link)
        monkeypatch.setattr(executor_module, "_cleanup_output_staging_path", record_cleanup)

        executor_module._publish_output_create_only(
            stage,
            target,
            "result.parquet",
            project_root=tmp_path,
        )

        assert calls == [(stage, target)]
        assert cleanup_calls == []
        assert target.read_bytes() == b"output"

    def test_non_windows_unsupported_link_raises_safe_publication_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        stage = tmp_path / "stage.parquet"
        target = tmp_path / "result.parquet"
        stage.write_bytes(b"output")

        def unsupported_link(*_args: object, **_kwargs: object) -> None:
            raise OSError("hard links are unsupported on this filesystem")

        monkeypatch.setattr(executor_module, "_IS_WINDOWS", False)
        monkeypatch.setattr(executor_module.os, "link", unsupported_link)

        with pytest.raises(DataOutputPublicationError) as exc:
            executor_module._publish_output_create_only(
                stage,
                target,
                "result.parquet",
                project_root=tmp_path,
            )

        assert "result.parquet" in str(exc.value)
        assert "hard links are unsupported" not in str(exc.value)
        assert isinstance(exc.value.__cause__, OSError)

    def test_non_windows_stage_unlink_failure_does_not_turn_publication_into_failure(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        stage = tmp_path / "stage.parquet"
        target = tmp_path / "result.parquet"
        stage.write_bytes(b"output")
        original_unlink = Path.unlink

        def blocked_stage_unlink(path: Path, *args: object, **kwargs: object) -> None:
            if path == stage:
                raise PermissionError("temporarily locked")
            original_unlink(path, *args, **kwargs)

        monkeypatch.setattr(executor_module, "_IS_WINDOWS", False)
        monkeypatch.setattr(Path, "unlink", blocked_stage_unlink)

        executor_module._publish_output_create_only(
            stage,
            target,
            "result.parquet",
            project_root=tmp_path,
        )

        assert target.read_bytes() == b"output"
        assert stage.exists()

    def test_windows_artifact_sync_retries_transient_permission_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        artifact = tmp_path / "stage.parquet"
        artifact.write_bytes(b"output")
        attempts = 0
        sleeps: list[float] = []
        original_fsync = executor_module.os.fsync

        def transient_fsync(descriptor: int) -> None:
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise PermissionError("temporarily locked")
            original_fsync(descriptor)

        monkeypatch.setattr(executor_module, "_IS_WINDOWS", True)
        monkeypatch.setattr(executor_module.os, "fsync", transient_fsync)
        monkeypatch.setattr(executor_module.time, "sleep", sleeps.append)

        executor_module._sync_output_artifact(artifact)

        assert attempts == 3
        assert sleeps == list(executor_module._WINDOWS_OUTPUT_SYNC_RETRY_DELAYS[:2])

    def test_windows_artifact_sync_raises_after_permission_retry_exhaustion(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        artifact = tmp_path / "stage.parquet"
        artifact.write_bytes(b"output")
        attempts = 0

        def blocked_fsync(_descriptor: int) -> None:
            nonlocal attempts
            attempts += 1
            raise PermissionError("locked")

        monkeypatch.setattr(executor_module, "_IS_WINDOWS", True)
        monkeypatch.setattr(executor_module, "_WINDOWS_OUTPUT_SYNC_RETRY_DELAYS", (0.0, 0.0))
        monkeypatch.setattr(executor_module.os, "fsync", blocked_fsync)
        monkeypatch.setattr(executor_module.time, "sleep", lambda _delay: None)

        with pytest.raises(PermissionError, match="locked"):
            executor_module._sync_output_artifact(artifact)

        assert attempts == 3

    @pytest.mark.parametrize(
        ("is_windows", "expected_mode"),
        [(False, "rb"), (True, "rb+")],
    )
    def test_artifact_sync_uses_platform_appropriate_open_mode(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        is_windows: bool,
        expected_mode: str,
    ) -> None:
        artifact = tmp_path / "stage.parquet"
        artifact.write_bytes(b"output")
        opened_modes: list[str] = []
        original_open = Path.open

        def record_open(path: Path, mode: str):
            opened_modes.append(mode)
            return original_open(path, "rb+")

        monkeypatch.setattr(executor_module, "_IS_WINDOWS", is_windows)
        monkeypatch.setattr(Path, "open", record_open)
        monkeypatch.setattr(executor_module.os, "fsync", lambda _descriptor: None)

        executor_module._sync_output_artifact(artifact)

        assert opened_modes == [expected_mode]

    def test_windows_directory_sync_is_a_noop(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def unexpected_open(*_args: object, **_kwargs: object) -> int:
            raise AssertionError("Windows directory sync must not open a directory descriptor")

        monkeypatch.setattr(executor_module, "_IS_WINDOWS", True)
        monkeypatch.setattr(executor_module.os, "open", unexpected_open)

        executor_module._sync_output_directory(tmp_path)

    def test_posix_directory_sync_uses_directory_descriptor_flags(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        descriptor = 123
        opened: list[tuple[Path, int]] = []
        synced: list[int] = []
        closed: list[int] = []

        def record_open(path: Path, flags: int) -> int:
            opened.append((path, flags))
            return descriptor

        monkeypatch.setattr(executor_module, "_IS_WINDOWS", False)
        monkeypatch.setattr(executor_module.os, "open", record_open)
        monkeypatch.setattr(executor_module.os, "fsync", synced.append)
        monkeypatch.setattr(executor_module.os, "close", closed.append)

        executor_module._sync_output_directory(tmp_path)

        expected_flags = executor_module.os.O_RDONLY | getattr(
            executor_module.os,
            "O_DIRECTORY",
            0,
        )
        assert opened == [(tmp_path, expected_flags)]
        assert synced == [descriptor]
        assert closed == [descriptor]

    def test_directory_sync_failure_reports_published_but_unconfirmed_durability(
        self, haute_scratch: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        src_path = haute_scratch / "in.parquet"
        out_path = haute_scratch / "result.parquet"
        pl.DataFrame({"x": [1]}).write_parquet(src_path)
        graph = PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "din",
                    {
                        "input_type": "file",
                        "format": "parquet",
                        "path": str(src_path),
                    },
                ),
                _data_output_node(
                    "dout",
                    {
                        "output_type": "file",
                        "format": "parquet",
                        "path": str(out_path),
                    },
                ),
            ],
            edges=[_edge("din", "dout")],
        )

        def failed_directory_sync(_path: Path) -> None:
            assert out_path.exists()
            raise OSError("directory fsync failed")

        monkeypatch.setattr(executor_module, "_sync_output_directory", failed_directory_sync)

        with pytest.raises(DataOutputDurabilityError, match="was published") as exc:
            write_data_output(graph, "dout")

        assert exc.value.display_path == str(out_path)
        assert isinstance(exc.value.__cause__, OSError)
        assert out_path.exists()

    @pytest.mark.parametrize(
        ("arguments", "has_bom"),
        [
            ({}, False),
            ({"include_bom": True}, True),
        ],
    )
    def test_csv_bom_policy_is_explicit_and_opt_in(
        self,
        haute_scratch: Path,
        arguments: dict[str, object],
        has_bom: bool,
    ) -> None:
        src_path = haute_scratch / f"in-{has_bom}.parquet"
        pl.DataFrame({"city": ["Zürich"]}).write_parquet(src_path)
        out_path = haute_scratch / f"out-{has_bom}.csv"
        graph = PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "din",
                    {
                        "input_type": "file",
                        "format": "parquet",
                        "path": str(src_path),
                    },
                ),
                _data_output_node(
                    "dout",
                    {
                        "output_type": "file",
                        "format": "csv",
                        "path": str(out_path),
                        "arguments": arguments,
                    },
                ),
            ],
            edges=[_edge("din", "dout")],
        )

        write_data_output(graph, "dout")

        assert out_path.read_bytes().startswith(b"\xef\xbb\xbf") is has_bom
        assert pl.read_csv(out_path)["city"].to_list() == ["Zürich"]

    def test_csv_streaming_row_count_handles_embedded_newlines(self, haute_scratch: Path) -> None:
        src_path = haute_scratch / "in.parquet"
        pl.DataFrame({"text": ["alpha\nbeta", "gamma"]}).write_parquet(src_path)
        out_path = haute_scratch / "out.csv"
        graph = PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "din",
                    {
                        "input_type": "file",
                        "format": "parquet",
                        "path": str(src_path),
                    },
                ),
                _data_output_node(
                    "dout",
                    {
                        "output_type": "file",
                        "format": "csv",
                        "path": str(out_path),
                    },
                ),
            ],
            edges=[_edge("din", "dout")],
        )

        result = write_data_output(graph, "dout")

        assert result.row_count == 2
        assert pl.read_csv(out_path)["text"].to_list() == ["alpha\nbeta", "gamma"]

    def test_csv_streaming_row_count_respects_header_and_dialect_arguments(
        self, haute_scratch: Path
    ) -> None:
        src_path = haute_scratch / "in.parquet"
        pl.DataFrame({"id": [1, 2, 3], "text": ["alpha", "beta", "gamma"]}).write_parquet(src_path)
        out_path = haute_scratch / "out.csv"
        graph = PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "din",
                    {
                        "input_type": "file",
                        "format": "parquet",
                        "path": str(src_path),
                    },
                ),
                _data_output_node(
                    "dout",
                    {
                        "output_type": "file",
                        "format": "csv",
                        "path": str(out_path),
                        "arguments": {
                            "include_header": False,
                            "line_terminator": "\r\n",
                            "separator": ";",
                            "quote_char": "'",
                        },
                    },
                ),
            ],
            edges=[_edge("din", "dout")],
        )

        result = write_data_output(graph, "dout")

        assert result.row_count == 3
        assert (
            pl.read_csv(
                out_path,
                has_header=False,
                separator=";",
                quote_char="'",
                new_columns=["id", "text"],
            ).height
            == 3
        )

    def test_csv_row_count_scan_kwargs_preserve_writer_dialect(self) -> None:
        scanner_name = "".join(("scan_", "csv"))
        config = {
            "arguments": {
                "decimal_comma": True,
                "quote_char": "'",
                "separator": ";",
                "include_header": False,
                "line_terminator": "\r\n",
            }
        }

        assert executor_module._output_row_count_scan_kwargs(config, scanner_name) == {
            "raise_if_empty": False,
            "decimal_comma": True,
            "quote_char": "'",
            "separator": ";",
            "has_header": False,
            "eol_char": "\n",
        }

    def test_non_csv_row_count_scan_does_not_receive_csv_options(self) -> None:
        config = {"arguments": {"separator": ";", "include_header": False}}

        assert executor_module._output_row_count_scan_kwargs(config, "scan_avro") == {}

    @pytest.mark.parametrize("line_terminator", ["\t", "|"])
    def test_csv_row_count_scan_preserves_single_byte_line_terminators(
        self, line_terminator: str
    ) -> None:
        config = {"arguments": {"line_terminator": line_terminator}}

        assert executor_module._output_row_count_scan_kwargs(config, "scan_csv") == {
            "raise_if_empty": False,
            "eol_char": line_terminator,
        }

    @pytest.mark.parametrize("include_header", [True, False])
    def test_csv_streaming_row_count_handles_empty_output(
        self, haute_scratch: Path, include_header: bool
    ) -> None:
        src_path = haute_scratch / f"empty-{include_header}.parquet"
        pl.DataFrame({"id": pl.Series([], dtype=pl.Int64)}).write_parquet(src_path)
        out_path = haute_scratch / f"empty-{include_header}.csv"
        graph = PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "din",
                    {
                        "input_type": "file",
                        "format": "parquet",
                        "path": str(src_path),
                    },
                ),
                _data_output_node(
                    "dout",
                    {
                        "output_type": "file",
                        "format": "csv",
                        "path": str(out_path),
                        "arguments": {"include_header": include_header},
                    },
                ),
            ],
            edges=[_edge("din", "dout")],
        )

        result = write_data_output(graph, "dout")

        assert result.row_count == 0
        assert out_path.exists()

    def test_file_publication_syncs_artifact_and_parent_directory(
        self,
        haute_scratch: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        src_path = haute_scratch / "in.parquet"
        pl.DataFrame({"x": [1]}).write_parquet(src_path)
        out_path = haute_scratch / "result.parquet"
        graph = PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "din",
                    {
                        "input_type": "file",
                        "format": "parquet",
                        "path": str(src_path),
                    },
                ),
                _data_output_node(
                    "dout",
                    {
                        "output_type": "file",
                        "format": "parquet",
                        "path": str(out_path),
                    },
                ),
            ],
            edges=[_edge("din", "dout")],
        )
        calls: list[tuple[str, Path]] = []
        original_artifact_sync = executor_module._sync_output_artifact
        original_directory_sync = executor_module._sync_output_directory

        def record_artifact(path: Path) -> None:
            calls.append(("artifact", path))
            original_artifact_sync(path)

        def record_directory(path: Path) -> None:
            calls.append(("directory", path))
            original_directory_sync(path)

        monkeypatch.setattr(executor_module, "_sync_output_artifact", record_artifact)
        monkeypatch.setattr(executor_module, "_sync_output_directory", record_directory)

        write_data_output(graph, "dout")

        assert calls[0][0] == "artifact"
        assert calls[0][1].name.startswith(".result.haute-stage-")
        assert calls[-1] == ("directory", out_path.parent)


class TestPreviewNeverWrites:
    """Output publication is explicit and contained.

    dataOutput is preview pass-through; only write_data_output persists.
    """

    def test_preview_of_a_data_output_node_writes_nothing_and_passes_rows_through(
        self,
        haute_scratch: Path,
        struct_frame: pl.DataFrame,
    ) -> None:
        src_path = haute_scratch / "in.parquet"
        struct_frame.write_parquet(src_path)

        # Variant 1: destination path does NOT exist yet
        out_path_new = haute_scratch / "out_new.parquet"
        assert not out_path_new.exists()

        graph_new = PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "din",
                    {
                        "input_type": "file",
                        "format": "parquet",
                        "path": str(src_path),
                    },
                ),
                _data_output_node(
                    "dout",
                    {
                        "output_type": "file",
                        "format": "parquet",
                        "path": str(out_path_new),
                    },
                ),
            ],
            edges=[_edge("din", "dout")],
        )

        # Run the PREVIEW path
        preview_results = execute_graph(graph_new, target_node_id="dout")
        node_result = preview_results["dout"]
        assert node_result.status == "ok"
        assert node_result.preview == preview_results["din"].preview
        assert node_result.preview == struct_frame.to_dicts()
        assert not out_path_new.exists()
        assert list(haute_scratch.glob(".*.haute-stage-*")) == []
        assert list(haute_scratch.glob("*tmp*")) == []

        # Explicit write path persists the rows
        write_result = write_data_output(graph_new, "dout")
        assert write_result.status == "ok"
        assert out_path_new.exists()
        assert_frame_equal(pl.read_parquet(out_path_new), struct_frame)

        # Variant 2: destination path already exists with known bytes
        out_path_existing = haute_scratch / "out_existing.parquet"
        original_bytes = b"persisted-destination-original-content"
        out_path_existing.write_bytes(original_bytes)
        assert out_path_existing.read_bytes() == original_bytes

        graph_existing = PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "din",
                    {
                        "input_type": "file",
                        "format": "parquet",
                        "path": str(src_path),
                    },
                ),
                _data_output_node(
                    "dout",
                    {
                        "output_type": "file",
                        "format": "parquet",
                        "path": str(out_path_existing),
                    },
                ),
            ],
            edges=[_edge("din", "dout")],
        )

        # Run the PREVIEW path
        preview_existing = execute_graph(graph_existing, target_node_id="dout")
        node_result_existing = preview_existing["dout"]
        assert node_result_existing.status == "ok"
        assert node_result_existing.preview == preview_existing["din"].preview
        assert node_result_existing.preview == struct_frame.to_dicts()
        assert out_path_existing.read_bytes() == original_bytes
        assert list(haute_scratch.glob(".*.haute-stage-*")) == []
        assert list(haute_scratch.glob("*tmp*")) == []

        # Explicit write path with overwrite=True persists the rows
        write_existing = write_data_output(graph_existing, "dout", overwrite=True)
        assert write_existing.status == "ok"
        assert out_path_existing.read_bytes() != original_bytes
        assert_frame_equal(pl.read_parquet(out_path_existing), struct_frame)


class TestResolveDataOutputPath:
    def test_nested_pipeline_writes_bare_filename_to_project_outputs(
        self, haute_scratch: Path, struct_frame: pl.DataFrame
    ) -> None:
        source = haute_scratch / "input.parquet"
        struct_frame.write_parquet(source)
        graph = PipelineGraph(
            source_file=str(haute_scratch / "rating" / "main.py"),
            nodes=[
                _ready_data_input_node(
                    "din", {"input_type": "file", "format": "parquet", "path": str(source)}
                ),
                _data_output_node(
                    "dout", {"output_type": "file", "format": "parquet", "path": "output"}
                ),
            ],
            edges=[_edge("din", "dout")],
        )

        result = write_data_output(graph, "dout", project_root=haute_scratch)

        assert result.path == "files/outputs/output.parquet"
        assert_frame_equal(pl.read_parquet(haute_scratch / result.path), struct_frame)
        assert not (haute_scratch / "rating" / "files").exists()
        assert not (haute_scratch / "output.parquet").exists()

    @pytest.mark.parametrize(
        ("path", "expected"),
        [
            ("output", "files/outputs/output.parquet"),
            ("output.parquet", "files/outputs/output.parquet"),
            ("exports/output", "exports/output.parquet"),
            ("exports\\output.parquet", "exports/output.parquet"),
        ],
    )
    def test_file_destinations_use_project_root_for_nested_pipeline(
        self, haute_scratch: Path, monkeypatch: pytest.MonkeyPatch, path: str, expected: str
    ) -> None:
        nested = haute_scratch / "rating"
        nested.mkdir()
        use_project(nested)
        graph = PipelineGraph(nodes=[], edges=[], source_file="rating/main.py")

        resolved, display = resolve_data_output_path(
            graph,
            {"output_type": "file", "format": "parquet", "path": path},
            project_root=haute_scratch,
        )

        assert resolved == haute_scratch / expected
        assert display.replace("\\", "/") == expected
        assert not (haute_scratch / "files").exists()

    @pytest.mark.parametrize("fmt", ["delta", "iceberg"])
    @pytest.mark.parametrize(
        ("path", "expected"),
        [
            ("scored_table", "files/outputs/scored_table"),
            ("exports/scored_table", "exports/scored_table"),
        ],
    )
    def test_lakehouse_destinations_use_project_root_for_nested_pipeline(
        self, haute_scratch: Path, fmt: str, path: str, expected: str
    ) -> None:
        """The panel showed `files/outputs/scored_table` and the table was written under
        the pipeline's folder, `rating/files/outputs/scored_table`, which is the folder of
        the pipeline's versioned files: found on 2026-12-12 answering what an analyst types
        in TABLE LOCATOR. A table's folder resolves as a file's does."""
        nested = haute_scratch / "rating"
        nested.mkdir()
        use_project(nested)
        graph = PipelineGraph(nodes=[], edges=[], source_file="rating/main.py")

        resolved, display = resolve_data_output_path(
            graph,
            {"output_type": "lakehouse", "format": fmt, "path": path},
            project_root=haute_scratch,
        )

        assert resolved == haute_scratch / expected
        # What the panel shows as the destination is the folder written.
        assert haute_scratch / display == resolved

    def test_a_lakehouse_destination_stays_inside_the_project(self, haute_scratch: Path) -> None:
        graph = PipelineGraph(nodes=[], edges=[], source_file="rating/main.py")

        with pytest.raises(ValueError, match="outside the project root"):
            resolve_data_output_path(
                graph,
                {"output_type": "lakehouse", "format": "delta", "path": "../scored_table"},
                project_root=haute_scratch,
            )

    def test_bare_filename_lands_under_outputs_with_format_extension(self) -> None:
        graph = PipelineGraph(nodes=[], edges=[])
        resolved, display = resolve_data_output_path(
            graph,
            {"output_type": "file", "format": "ndjson", "path": "result"},
        )
        assert display == "files/outputs/result.jsonl"
        assert resolved is not None and resolved.name == "result.jsonl"

    def test_explicit_extension_is_never_rewritten(self) -> None:
        graph = PipelineGraph(nodes=[], edges=[])
        _resolved, display = resolve_data_output_path(
            graph,
            {"output_type": "file", "format": "ndjson", "path": "out/result.ndjson"},
        )
        assert display == "out/result.ndjson"

    def test_database_target_has_no_filesystem_path(self) -> None:
        graph = PipelineGraph(nodes=[], edges=[])
        resolved, display = resolve_data_output_path(
            graph,
            {
                "output_type": "database",
                "format": "database",
                "table": "prices",
                "uri": "sqlite:///x.db",
            },
        )
        assert resolved is None
        assert display == "prices"

    def test_raw_sqlite_database_target_cannot_escape_project_root(
        self,
        haute_scratch: Path,
    ) -> None:
        graph = PipelineGraph(nodes=[], edges=[])

        with pytest.raises(ValueError, match="outside the project root"):
            resolve_data_output_path(
                graph,
                {
                    "output_type": "database",
                    "format": "database",
                    "table": "prices",
                    "uri": "sqlite:///../outside.sqlite",
                },
                project_root=haute_scratch,
            )

    @pytest.mark.parametrize("path", ["/somewhere/else/out.parquet", "../out.parquet"])
    def test_project_root_containment_is_enforced(self, haute_scratch, path: str) -> None:
        graph = PipelineGraph(nodes=[], edges=[], source_file="rating/main.py")
        with pytest.raises(ValueError, match="outside the project root"):
            resolve_data_output_path(
                graph,
                {
                    "output_type": "file",
                    "format": "parquet",
                    "path": path,
                },
                project_root=haute_scratch,
            )

    def test_empty_file_path_is_rejected_by_low_level_resolver(self) -> None:
        graph = PipelineGraph(nodes=[], edges=[])

        with pytest.raises(ValueError, match="no output path configured"):
            resolve_data_output_path(
                graph,
                {"output_type": "file", "format": "parquet", "path": ""},
            )

    def test_staging_path_must_be_a_contained_sibling(
        self,
        haute_scratch: Path,
        tmp_path: Path,
    ) -> None:
        final_path = haute_scratch / "result.parquet"
        outside_stage = tmp_path / "outside" / ".result.haute-stage-token.parquet"

        with pytest.raises(ValueError, match="must be a sibling"):
            executor_module._validate_output_publish_paths(
                final_path,
                outside_stage,
                project_root=haute_scratch,
            )

    def test_staging_path_must_preserve_final_extension(self, tmp_path: Path) -> None:
        final_path = tmp_path / "result.parquet"
        wrong_extension = tmp_path / ".result.haute-stage-token.csv"

        with pytest.raises(ValueError, match="preserve the final target extension"):
            executor_module._validate_output_publish_paths(
                final_path,
                wrong_extension,
                project_root=tmp_path,
            )

    def test_publish_paths_must_remain_inside_project_root(self, tmp_path: Path) -> None:
        project_root = tmp_path / "project"
        outside = tmp_path / "outside"
        project_root.mkdir()
        outside.mkdir()
        final_path = outside / "result.parquet"
        outside_stage = outside / ".result.haute-stage-token.parquet"

        with pytest.raises(ValueError, match="outside the project root"):
            executor_module._validate_output_publish_paths(
                final_path,
                outside_stage,
                project_root=project_root,
            )

    def test_cleanup_refuses_staging_path_outside_project_root(self, tmp_path: Path) -> None:
        project_root = tmp_path / "project"
        outside = tmp_path / "outside"
        project_root.mkdir()
        outside.mkdir()
        outside_stage = outside / ".result.haute-stage-token.parquet"
        outside_stage.write_bytes(b"preserve")

        executor_module._cleanup_output_staging_path(
            outside_stage,
            project_root=project_root,
        )

        assert outside_stage.read_bytes() == b"preserve"

    def test_cleanup_of_missing_staging_path_is_silent(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        warnings: list[tuple[str, dict[str, object]]] = []

        def record_warning(event: str, **details: object) -> None:
            warnings.append((event, details))

        monkeypatch.setattr(executor_module.logger, "warning", record_warning)

        executor_module._cleanup_output_staging_path(
            tmp_path / ".missing.haute-stage-token.parquet",
            project_root=tmp_path,
        )

        assert warnings == []


class TestDataInputBuilder:
    """The exec builder's preview affordances and profile plumbing."""

    def _build(
        self,
        config: dict,
        profile: str | None = None,
        *,
        required_output_columns: frozenset[str] | None = None,
    ):
        if config:
            build_test_input_snapshot(config)
        node = _data_input_node("din", config)
        ctx = NodeBuildContext(
            node=node,
            source_names=[],
            source_ids=[],
            target_handles=None,
            row_limit=None,
            node_map=None,
            orig_source_names=None,
            preamble_ns=None,
            source=None,
            required_output_columns=required_output_columns,
            execution_profile=profile,
        )
        entry = NODE_REGISTRY[NodeType.DATA_INPUT]
        assert entry.exec is not None
        _name, fn, is_source = entry.exec(ctx)
        assert is_source
        return fn

    def test_a_config_without_a_provider_is_refused_when_built(self) -> None:
        """The palette gives every Data Input its ``input_type``: a config without one is
        refused when the node is built, naming the setting."""
        from haute.errors import NodeConfigError
        from haute.executor import _build_node_fn

        with pytest.raises(NodeConfigError, match="setting 'input_type'"):
            _build_node_fn(_data_input_node("din", {}), source_names=[])

    def test_configured_node_reads_through_registry(self, haute_scratch, struct_frame) -> None:
        path = haute_scratch / "t.parquet"
        struct_frame.write_parquet(path)
        fn = self._build(
            {
                "input_type": "file",
                "format": "parquet",
                "path": str(path),
            }
        )
        assert_frame_equal(fn().collect(), struct_frame)

    def test_optional_polars_code_runs_after_input_resolution(
        self, haute_scratch, struct_frame
    ) -> None:
        path = haute_scratch / "t.parquet"
        struct_frame.write_parquet(path)
        fn = self._build(
            {
                "input_type": "file",
                "format": "parquet",
                "path": str(path),
                "code": "df = df.filter(pl.col('id') > 1).select('id')",
            }
        )
        assert fn().collect().to_dicts() == [{"id": 2}, {"id": 3}]

    def test_missing_projected_column_raises_schema_mismatch_before_polars_plan(
        self,
        haute_scratch,
    ) -> None:
        path = haute_scratch / "t.parquet"
        pl.DataFrame({"present": [1]}).write_parquet(path)
        fn = self._build(
            {
                "input_type": "file",
                "format": "parquet",
                "mode": "scan",
                "path": str(path),
                "arguments": {},
            },
            ExecutionProfile.OPTIMISER_SETUP.value,
            required_output_columns=frozenset({"missing"}),
        )

        with pytest.raises(
            SchemaMismatchError,
            match="Source projection references columns missing",
        ) as exc_info:
            fn()

        assert exc_info.value.context["missing"] == ["missing"]
        assert exc_info.value.context["available"] == ["present"]


class TestDataInputSelectedColumnsAcrossProfiles:
    """A Data Input's post-load code may produce a selected column."""

    @staticmethod
    def _context(profile: ExecutionProfile) -> ExecutionContext:
        memory_limit = 1024**3
        admission = ExecutionAdmission(
            operation="test_selected_columns",
            profile=profile,
            memory_limit_bytes=memory_limit,
            rss_at_admission_bytes=0,
            rss_limit_bytes=memory_limit,
            headroom_bytes=memory_limit,
            config_key="test",
        )
        return ExecutionContext(
            operation="test_selected_columns",
            profile=profile,
            memory_limit_bytes=memory_limit,
            memory_baseline_bytes=0,
            rss_limit_bytes=memory_limit,
            admission=admission,
            memory_sampler=lambda: 0,
        )

    @staticmethod
    def _graph(source: Path) -> PipelineGraph:
        return PipelineGraph(
            nodes=[
                _ready_data_input_node(
                    "din",
                    {
                        "input_type": "file",
                        "format": "parquet",
                        "mode": "scan",
                        "path": str(source),
                        "arguments": {},
                        "code": "df = df.with_columns(SaleFlag = pl.lit(1))",
                        "selected_columns": ["quote_id", "SaleFlag"],
                    },
                ),
                GraphNode(
                    id="shaped",
                    data=NodeData(
                        label="shaped",
                        nodeType=NodeType.POLARS,
                        config={"code": "df = din.filter(pl.col('SaleFlag') == 1)"},
                    ),
                ),
            ],
            edges=[_edge("din", "shaped")],
        )

    def _columns_for_profile(self, source: Path, profile: ExecutionProfile) -> list[str]:
        from haute.execution import execute_lazy_graph
        from haute.executor import _build_node_fn

        frames, *_ = execute_lazy_graph(
            self._graph(source),
            _build_node_fn,
            target_node_id="shaped",
            required_columns_by_node={"shaped": {"quote_id", "SaleFlag"}},
            execution_context=self._context(profile),
        )
        return frames["shaped"].collect_schema().names()

    def test_code_produced_selection_survives_a_bounded_profile(self, haute_scratch: Path) -> None:
        source = haute_scratch / "quotes.parquet"
        pl.DataFrame(
            {"quote_id": ["q1", "q2"], "sale_date": ["2024-01-01", "2024-02-01"]}
        ).write_parquet(source)

        assert self._columns_for_profile(source, ExecutionProfile.TRAINING_PREP) == [
            "quote_id",
            "SaleFlag",
        ]

    def test_bounded_and_preview_profiles_agree_on_the_selection(self, haute_scratch: Path) -> None:
        source = haute_scratch / "quotes.parquet"
        pl.DataFrame(
            {"quote_id": ["q1", "q2"], "sale_date": ["2024-01-01", "2024-02-01"]}
        ).write_parquet(source)

        assert self._columns_for_profile(
            source, ExecutionProfile.TRAINING_PREP
        ) == self._columns_for_profile(source, ExecutionProfile.PREVIEW_EAGER)


class TestCodegenAndParseRoundTrip:
    """Generated code carries a config= sidecar reference and parses back."""

    def test_data_input_codegen_shape(self) -> None:
        from haute.codegen import _node_to_code
        from tests.conftest import compile_node_code

        node = _data_input_node(
            "quotes_in",
            {
                "input_type": "file",
                "format": "csv",
                "path": "data/q.csv",
                "code": "df = df.filter(pl.col('id') > 0)",
            },
        )
        code = _node_to_code(node, [])
        # A hook: the decorator reads the source and hands the frame over as df.
        assert code.startswith(
            '@pipeline.data_input(config="config/data_input/quotes_in.json")\n'
            "def quotes_in(df: pl.LazyFrame) -> pl.LazyFrame:\n"
        )
        assert "resolve_data_input_from_config" not in code
        assert "    df = df.filter(pl.col('id') > 0)\n    return df" in code
        compile_node_code(code)

    def test_data_output_codegen_shape(self) -> None:
        from haute.codegen import _node_to_code
        from tests.conftest import compile_node_code

        node = _data_output_node(
            "prices_out",
            {"output_type": "file", "format": "ndjson", "path": "out.jsonl"},
        )
        code = _node_to_code(node, ["scored"])
        assert code == (
            '@pipeline.data_output(config="config/data_output/prices_out.json")\n'
            "def prices_out(scored): ...\n"
        )
        compile_node_code(code)

    def test_full_graph_to_code_to_graph_round_trip(self, haute_scratch) -> None:
        from haute.codegen import graph_to_code
        from haute.parser import parse_pipeline_source

        din_config = {
            "input_type": "file",
            "format": "csv",
            "path": "data/q.csv",
            "arguments": {"separator": ";", "schema_overrides": {"id": "int64"}},
        }
        dout_config = {
            "output_type": "file",
            "format": "parquet",
            "path": "outputs/result.parquet",
        }

        graph = PipelineGraph(
            nodes=[
                _data_input_node("quotes_in", din_config),
                _data_output_node("prices_out", dout_config),
            ],
            edges=[_edge("quotes_in", "prices_out")],
        )
        code = graph_to_code(graph)

        # Materialise the sidecars the generated decorators reference (paths
        # derived from haute_scratch; asserted equal to the canonical helper).
        for name, folder, node_type, cfg in (
            ("quotes_in", "data_input", NodeType.DATA_INPUT, din_config),
            ("prices_out", "data_output", NodeType.DATA_OUTPUT, dout_config),
        ):
            sidecar = haute_scratch / "config" / folder / f"{name}.json"
            assert sidecar == config_path_for_node(node_type, name, base_dir=haute_scratch)
            sidecar.parent.mkdir(parents=True, exist_ok=True)
            sidecar.write_text(json.dumps(cfg), encoding="utf-8")

        parsed = parse_pipeline_source(code, _base_dir=haute_scratch)
        by_label = {n.data.label: n for n in parsed.nodes}

        din = by_label["quotes_in"]
        assert din.data.nodeType == NodeType.DATA_INPUT
        assert {k: din.data.config[k] for k in din_config} == din_config

        dout = by_label["prices_out"]
        assert dout.data.nodeType == NodeType.DATA_OUTPUT
        assert {k: dout.data.config[k] for k in dout_config} == dout_config

        # The graph edge survives the round trip.
        assert any(
            parsed.node_map[e.source].data.label == "quotes_in"
            and parsed.node_map[e.target].data.label == "prices_out"
            for e in parsed.edges
        )


class TestSidecarPersistence:
    def test_config_folders_registered(self) -> None:
        assert NODE_TYPE_TO_FOLDER[NodeType.DATA_INPUT] == "data_input"
        assert NODE_TYPE_TO_FOLDER[NodeType.DATA_OUTPUT] == "data_output"

    def test_prepare_config_keeps_spec_keys_and_refuses_editor_state(self) -> None:
        from haute._config_io import _prepare_config_for_sidecar
        from haute.errors import ConfigError

        config = {
            "input_type": "file",
            "format": "csv",
            "mode": "scan",
            "path": "data/q.csv",
            "arguments": {"separator": ";"},
        }
        assert (
            _prepare_config_for_sidecar(NodeType.DATA_INPUT, config, node_label="source") == config
        )
        with pytest.raises(ConfigError, match="_editorOnly"):
            _prepare_config_for_sidecar(
                NodeType.DATA_INPUT,
                {**config, "_editorOnly": {"open": True}},
                node_label="source",
            )

    def test_sidecar_save_load_exact_shape(self, haute_scratch) -> None:
        config = {
            "input_type": "inline",
            "format": "records",
            "records": [{"a": 1, "s": {"k": "v"}}],
            "arguments": {
                "schema": {"a": "int64", "s": {"type": "Struct", "fields": {"k": "str"}}}
            },
        }
        sidecar = haute_scratch / "config" / "data_input" / "inline_in.json"
        assert sidecar == config_path_for_node(
            NodeType.DATA_INPUT, "inline_in", base_dir=haute_scratch
        )
        sidecar.parent.mkdir(parents=True, exist_ok=True)
        sidecar.write_text(json.dumps(config), encoding="utf-8")
        loaded = load_node_config(sidecar, base_dir=haute_scratch)
        assert loaded == config


def test_generated_data_input_resolves_project_relative_dataset_from_nested_pipeline(
    tmp_path: Path,
) -> None:
    import json

    from haute.graph_utils import resolve_data_input_from_config

    project_root = tmp_path / "project"
    pipeline_root = project_root / "rating"
    config_dir = pipeline_root / "config" / "data_input"
    data_dir = project_root / "data"
    config_dir.mkdir(parents=True)
    data_dir.mkdir(parents=True)
    pl.DataFrame({"quote_id": [1, 2]}).write_parquet(data_dir / "quotes.parquet")
    (config_dir / "quotes.json").write_text(
        json.dumps(
            {
                "input_type": "file",
                "format": "parquet",
                "mode": "scan",
                "path": "data/quotes.parquet",
            }
        ),
        encoding="utf-8",
    )

    frame = resolve_data_input_from_config(
        "config/data_input/quotes.json",
        base_dir=pipeline_root,
        project_root=project_root,
    )

    assert frame.collect().to_dicts() == [{"quote_id": 1}, {"quote_id": 2}]


@pytest.mark.no_project
def test_standalone_data_input_declaration_reads_from_the_discovered_project_root(
    tmp_path: Path,
) -> None:
    """A nested pipeline's declaration resolves its dataset against the project root."""
    project_root = tmp_path / "project"
    pipeline_root = project_root / "rating"
    config_dir = pipeline_root / "config" / "data_input"
    data_dir = project_root / "data"
    config_dir.mkdir(parents=True)
    data_dir.mkdir(parents=True)
    (project_root / ".git").mkdir()
    (project_root / "haute.toml").write_text('[project]\nname = "nested"\n', encoding="utf-8")
    pl.DataFrame({"quote_id": [1, 2]}).write_parquet(data_dir / "quotes.parquet")
    (config_dir / "quotes.json").write_text(
        json.dumps({"input_type": "file", "format": "parquet", "path": "data/quotes.parquet"}),
        encoding="utf-8",
    )
    source = (
        "import haute\n\n"
        'pipeline = haute.Pipeline("nested")\n\n\n'
        '@pipeline.data_input(config="config/data_input/quotes.json")\n'
        "def quotes(): ...\n"
    )
    main = pipeline_root / "main.py"
    main.write_text(source, encoding="utf-8")
    namespace: dict[str, object] = {"__file__": str(main)}
    exec(compile(source, str(main), "exec"), namespace)

    frame = namespace["pipeline"].run(source="batch")  # type: ignore[attr-defined]

    assert frame.lazy().collect().to_dicts() == [{"quote_id": 1}, {"quote_id": 2}]


def test_staging_identity_and_manifest_guards_reject_untrusted_artifacts(tmp_path: Path) -> None:
    final = tmp_path / "result.parquet"
    malformed = tmp_path / ".result.haute-stage-not-a-token.parquet"
    with pytest.raises(ValueError, match="exact private generation"):
        executor_module._validate_output_staging_identity(final, malformed)

    prepared = PreparedDataOutput(
        response=WriteOutputResponse(status="ok", path="result.parquet"),
        project_root=str(tmp_path),
        display_path="result.parquet",
        final_path=str(final),
        staging_path=str(tmp_path / ".result.haute-stage-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.parquet"),
        overwrite=False,
        transactional=False,
    )
    with pytest.raises(ValueError, match="invalid content signature"):
        commit_prepared_data_output(prepared)


def test_prepared_output_paths_and_discard_require_a_file_stage(tmp_path: Path) -> None:
    transactional = PreparedDataOutput(
        response=WriteOutputResponse(status="ok", path="database"),
        project_root=str(tmp_path),
        display_path="database",
        final_path=None,
        staging_path=None,
        overwrite=False,
        transactional=True,
    )

    with pytest.raises(ValueError, match="does not have a staged file"):
        executor_module._prepared_output_paths(transactional)
    discard_prepared_data_output(transactional)


def test_commit_rejects_response_mismatch_and_accepts_transactional_manifest(
    tmp_path: Path,
) -> None:
    transactional = PreparedDataOutput(
        response=WriteOutputResponse(status="ok", path="database"),
        project_root=str(tmp_path),
        display_path="database",
        final_path=None,
        staging_path=None,
        overwrite=False,
        transactional=True,
    )
    assert commit_prepared_data_output(transactional).path == "database"

    mismatched = replace(transactional, display_path="other")
    with pytest.raises(ValueError, match="response does not match"):
        commit_prepared_data_output(mismatched)


def test_discard_and_parent_cleanup_are_idempotent_for_missing_stages(tmp_path: Path) -> None:
    final = tmp_path / "result.parquet"
    staging = tmp_path / ".result.haute-stage-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.parquet"
    prepared = PreparedDataOutput(
        response=WriteOutputResponse(status="ok", path="result.parquet"),
        project_root=str(tmp_path),
        display_path="result.parquet",
        final_path=str(final),
        staging_path=str(staging),
        overwrite=False,
        transactional=False,
    )
    discard_prepared_data_output(prepared)
    executor_module.discard_data_output_staging_path(final, staging, project_root=tmp_path)


def test_executor_manifest_helpers_reject_invalid_states_and_cleanup_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    final = tmp_path / "result.parquet"
    staging = tmp_path / ".result.haute-stage-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.parquet"
    staged = PreparedDataOutput(
        response=WriteOutputResponse(status="ok", path="result.parquet"),
        project_root=str(tmp_path),
        display_path="result.parquet",
        final_path=str(final),
        staging_path=str(staging),
        overwrite=False,
        transactional=False,
    )
    with pytest.raises(TypeError, match="PreparedDataOutput"):
        executor_module._prepared_output_paths(object())
    with pytest.raises(ValueError, match="omitted"):
        executor_module._prepared_output_paths(replace(staged, final_path=None))

    class ChangingArtifact:
        def __init__(self) -> None:
            self.calls = 0

        def stat(self):
            self.calls += 1
            return SimpleNamespace(st_dev=1, st_ino=1, st_size=self.calls, st_mtime_ns=1)

        def open(self, *_args):
            from io import BytesIO

            return BytesIO(b"payload")

        def __str__(self) -> str:
            return "changing-stage"

    with pytest.raises(OSError, match="changed while"):
        executor_module._output_artifact_signature(ChangingArtifact())  # type: ignore[arg-type]
    with pytest.raises(RuntimeError, match="plain regular"):
        executor_module._validate_plain_output_artifact(tmp_path)

    monkeypatch.setattr(executor_module, "prepare_data_output", lambda *_args, **_kwargs: staged)
    monkeypatch.setattr(executor_module, "data_output_file_destination", lambda *_a, **_k: None)
    monkeypatch.setattr(
        executor_module,
        "commit_prepared_data_output",
        lambda _prepared: (_ for _ in ()).throw(ValueError("publish failed")),
    )
    monkeypatch.setattr(
        executor_module,
        "discard_prepared_data_output",
        lambda _prepared: (_ for _ in ()).throw(OSError("cleanup failed")),
    )
    with pytest.raises(ValueError, match="publish failed") as failure:
        write_data_output(PipelineGraph(), "sink")
    assert "cleanup failed" in "\n".join(failure.value.__notes__)


def test_executor_rejects_unexpected_optional_manifest_fields_and_cleanup_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    transactional = PreparedDataOutput(
        response=WriteOutputResponse(status="ok", path="database"),
        project_root=str(tmp_path),
        display_path="database",
        final_path="unexpected",
        staging_path=None,
        overwrite=False,
        transactional=True,
    )
    with pytest.raises(ValueError, match="final_path"):
        validate_prepared_data_output_identity(
            transactional,
            project_root=tmp_path,
            display_path="database",
            final_path=None,
            staging_path=None,
            overwrite=False,
            transactional=True,
        )
    with pytest.raises(TypeError, match="PreparedDataOutput"):
        commit_prepared_data_output(object())  # type: ignore[arg-type]

    clean = replace(transactional, final_path=None)
    monkeypatch.setattr(executor_module, "prepare_data_output", lambda *_args, **_kwargs: clean)
    monkeypatch.setattr(executor_module, "data_output_file_destination", lambda *_a, **_k: None)
    monkeypatch.setattr(
        executor_module, "commit_prepared_data_output", lambda _prepared: clean.response
    )
    monkeypatch.setattr(
        executor_module,
        "discard_prepared_data_output",
        lambda _prepared: (_ for _ in ()).throw(OSError("cleanup failed")),
    )
    with pytest.raises(OSError, match="cleanup failed"):
        write_data_output(PipelineGraph(), "sink")


def test_prepare_rejects_preexisting_parent_staging_path(haute_scratch: Path) -> None:
    source = haute_scratch / "input.parquet"
    pl.DataFrame({"value": [1]}).write_parquet(source)
    destination = haute_scratch / "result.parquet"
    staging = haute_scratch / ".result.haute-stage-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.parquet"
    staging.write_bytes(b"pre-existing")
    graph = PipelineGraph(
        nodes=[
            _ready_data_input_node(
                "din", {"input_type": "file", "format": "parquet", "path": str(source)}
            ),
            _data_output_node(
                "dout", {"output_type": "file", "format": "parquet", "path": str(destination)}
            ),
        ],
        edges=[_edge("din", "dout")],
    )

    with pytest.raises(FileExistsError, match="already exists"):
        prepare_data_output(graph, "dout", staging_path=staging)


def test_prepare_rejects_a_staging_path_for_non_atomic_lakehouse_output(tmp_path: Path) -> None:
    graph = PipelineGraph(
        nodes=[
            _data_output_node(
                "dout",
                {
                    "output_type": "lakehouse",
                    "format": "iceberg",
                    "mode": "sink",
                    "path": "lake/results",
                },
            )
        ]
    )

    with pytest.raises(ValueError, match="Only atomic file outputs"):
        prepare_data_output(graph, "dout", project_root=tmp_path, staging_path=tmp_path / "stage")


def test_prepare_database_output_without_staging_path_is_transactional(
    haute_scratch: Path,
) -> None:
    """Database targets have no filesystem output and therefore no stage."""
    source = haute_scratch / "input.parquet"
    database = haute_scratch / "results.sqlite"
    pl.DataFrame({"value": [1]}).write_parquet(source)
    graph = PipelineGraph(
        nodes=[
            _ready_data_input_node(
                "din", {"input_type": "file", "format": "parquet", "path": str(source)}
            ),
            _data_output_node(
                "dout",
                {
                    "output_type": "database",
                    "format": "database",
                    "table": "results",
                    "uri": f"sqlite:///{database}",
                },
            ),
        ],
        edges=[_edge("din", "dout")],
    )

    prepared = prepare_data_output(graph, "dout", project_root=haute_scratch)

    assert prepared.final_path is None
    assert prepared.staging_path is None
    assert prepared.transactional is True
    assert prepared.response.row_count == 1


def test_a_database_output_writes_a_relative_sqlite_address_where_a_data_input_reads_one(
    haute_scratch: Path,
) -> None:
    """A Data Input reads `sqlite:///results.sqlite` from the pipeline file's folder. A
    Data Output checked the same address against that folder and then handed it to the
    writer as written, which the driver opens from the working directory: one address,
    read from one folder and written to another (found on 2026-12-12 with a run)."""
    import sqlite3

    nested = haute_scratch / "rating"
    nested.mkdir()
    # The working directory a server is usually started in, the project's root: the
    # address is the pipeline's, never the working directory's.
    work_elsewhere(haute_scratch)
    source = haute_scratch / "input.parquet"
    pl.DataFrame({"value": [1, 2]}).write_parquet(source)
    graph = PipelineGraph(
        nodes=[
            _ready_data_input_node(
                "din", {"input_type": "file", "format": "parquet", "path": str(source)}
            ),
            _data_output_node(
                "dout",
                {
                    "output_type": "database",
                    "format": "database",
                    "table": "results",
                    "uri": "sqlite:///results.sqlite",
                },
            ),
        ],
        edges=[_edge("din", "dout")],
        source_file="rating/main.py",
    )

    prepared = prepare_data_output(graph, "dout", project_root=haute_scratch)

    assert prepared.response.row_count == 2
    assert not (haute_scratch / "results.sqlite").exists()
    with sqlite3.connect(nested / "results.sqlite") as written:
        assert written.execute("SELECT COUNT(*) FROM results").fetchone() == (2,)


def _sink_route_graph() -> PipelineGraph:
    return PipelineGraph(
        nodes=[
            GraphNode(id="s", data=NodeData(label="s", nodeType=NodeType.DATA_INPUT)),
            GraphNode(
                id="sink",
                data=NodeData(
                    label="sink",
                    nodeType=NodeType.DATA_OUTPUT,
                    config={
                        "output_type": "file",
                        "format": "parquet",
                        "mode": "sink",
                        "path": "sink_failure.parquet",
                        "arguments": {},
                    },
                ),
            ),
        ],
        edges=[GraphEdge(id="e_s_sink", source="s", target="sink")],
    )


@pytest.mark.usefixtures("_widen_sandbox_root")
@pytest.mark.parametrize(
    ("failure_kind", "expected_status"),
    [
        ("contract", 422),
        ("bounded", 422),
        ("destination", 409),
        ("databricks_config", 400),
        ("databricks_write", 502),
        ("memory", 507),
        ("unknown_envelope", 500),
        ("native_rss", 507),
        ("native_unsupported", 507),
        ("crashed_memory", 507),
        ("crashed", 500),
        ("remote_memory", 507),
        ("remote", 500),
    ],
)
def test_isolated_sink_failures_map_to_stable_http_contracts(
    client,
    monkeypatch: pytest.MonkeyPatch,
    failure_kind: str,
    expected_status: int,
) -> None:
    """Each output-worker failure maps to one status, and a 500 never leaks
    the child's private message or traceback."""
    from haute._worker_failures import (
        WorkerCrashedError,
        WorkerMemoryLimitError,
        WorkerMemoryLimitUnsupportedError,
        WorkerRemoteError,
    )
    from haute.routes import pipeline as pipeline_route

    failure: BaseException
    if failure_kind in {
        "contract",
        "bounded",
        "destination",
        "databricks_config",
        "databricks_write",
        "memory",
    }:
        payload = {"error_code": "test"} if failure_kind in {"contract", "memory"} else None
        failure = pipeline_route._OutputWriteWorkerError(
            {
                "contract": "contract",
                "bounded": "bounded",
                "destination": "destination_exists",
                "databricks_config": "databricks_config",
                "databricks_write": "databricks_write",
                "memory": "memory",
            }[failure_kind],
            f"{failure_kind} failure",
            payload,
        )
    elif failure_kind == "unknown_envelope":
        failure = pipeline_route._OutputWriteWorkerError("unknown", "unknown failure")
    elif failure_kind == "native_rss":
        failure = WorkerMemoryLimitError(rss_bytes=200, rss_limit_bytes=100)
    elif failure_kind == "native_unsupported":
        failure = WorkerMemoryLimitUnsupportedError(memory_limit_bytes=100)
    elif failure_kind == "crashed_memory":
        failure = WorkerCrashedError(-9, memory_limited=exitcode_looks_memory_limited(-9, 100))
    elif failure_kind == "crashed":
        failure = WorkerCrashedError(1, memory_limited=exitcode_looks_memory_limited(1, 100))
    elif failure_kind == "remote_memory":
        failure = WorkerRemoteError(
            remote_type="MemoryError",
            remote_message="private memory detail",
            remote_traceback="private traceback",
            is_memory=True,
        )
    else:
        failure = WorkerRemoteError(
            remote_type="RuntimeError",
            remote_message="private child detail",
            remote_traceback="private traceback",
            is_memory=False,
        )

    def _fail(*_args: object, **_kwargs: object) -> None:
        raise failure

    monkeypatch.setattr(pipeline_route, "_output_write_transaction", _fail)
    response = client.post(
        "/api/pipeline/write-output",
        json={
            "graph": _sink_route_graph().model_dump(),
            "target": {"occurrence": None, "node_id": "sink"},
        },
    )

    assert response.status_code == expected_status
    if failure_kind.startswith("databricks"):
        # The warehouse's (already redacted) message is what the user can act on.
        assert response.json()["detail"] == f"{failure_kind} failure"
    if expected_status == 500:
        assert_unnamed(response.json()["detail"])
        assert "private" not in response.text


def test_the_write_route_removes_the_staged_copies_an_earlier_write_left(
    client, haute_scratch: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SRV-05: the route's Write removes its destination's leftover staged copies before it
    stages its own, whatever then becomes of it."""

    import haute.routes.pipeline as pipeline_route

    use_project(haute_scratch)
    # A bare file name is written under files/outputs/.
    (haute_scratch / "files" / "outputs").mkdir(parents=True)
    left = haute_scratch / "files" / "outputs" / f".sink_failure.haute-stage-{'a' * 32}.parquet"
    left.write_bytes(b"a cut-short Write's copy")

    def _stop(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("stopped after the cleanup")

    monkeypatch.setattr(pipeline_route, "open_seed_plan", _stop)
    response = client.post(
        "/api/pipeline/write-output",
        json={
            "graph": _sink_route_graph().model_dump(),
            "target": {"occurrence": None, "node_id": "sink"},
        },
    )

    assert response.status_code == 500, response.text
    assert not left.exists()


@pytest.mark.parametrize(("typed", "rule"), UNPORTABLE_DESTINATIONS)
def test_a_write_refuses_a_name_windows_cannot_hold_by_name_and_writes_nothing(
    client, haute_scratch: Path, typed: str, rule: str
) -> None:
    """SRV-07: a Data Output's Write refuses a typed name a file cannot have, naming the
    path and the rule, before anything is written."""
    use_project(haute_scratch)
    before = prepare_exports(haute_scratch)
    path = typed.format(ext=".parquet")
    graph = _sink_route_graph()
    graph.nodes[1].data.config["path"] = path

    response = client.post(
        "/api/pipeline/write-output",
        json={"graph": graph.model_dump(), "target": {"occurrence": None, "node_id": "sink"}},
    )

    assert response.status_code == 400, response.text
    assert repr(path) in response.json()["detail"]
    assert rule in response.json()["detail"]
    assert files_in(haute_scratch) == before


@pytest.mark.parametrize("why", ["cancelled", "timed_out"])
def test_a_write_waiting_for_another_write_of_its_file_stops_when_it_is_no_longer_wanted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    """Codex review: a Write waits for another Write of the same file only while it is
    still wanted and within its time limit, so a cancelled one gives up its admission."""
    import threading

    from haute._worker_failures import WorkerStoppedError, WorkerTimeoutError
    from haute.executor import data_output_destination_lock
    from haute.routes import pipeline as pipeline_route

    final = tmp_path / "result.parquet"
    staging = tmp_path / f".result.haute-stage-{'a' * 32}.parquet"
    holding, release = threading.Event(), threading.Event()

    def _other_write() -> None:
        with data_output_destination_lock(final):
            holding.set()
            release.wait(10)

    other = threading.Thread(target=_other_write)
    other.start()
    assert holding.wait(10)
    gate = WorkerCancellationGate()
    if why == "cancelled":
        gate.request()
    else:
        monkeypatch.setattr(pipeline_route, "_pipeline_time_limit", lambda: 0.2)
    expected = WorkerStoppedError if why == "cancelled" else WorkerTimeoutError
    try:
        with pytest.raises(expected):
            pipeline_route._output_write_transaction(
                graph=None,  # type: ignore[arg-type]
                output_node_id="sink",
                source="batch",
                project_root=tmp_path,
                overwrite=False,
                final_path=final,
                staging_path=staging,
                budget=None,  # type: ignore[arg-type]
                cancellation_requested=gate,
                display_path="result.parquet",
                execution_context=None,  # type: ignore[arg-type]
            )
    finally:
        release.set()
        other.join(10)
