"""API contract fingerprints for backend/UI integration safety."""

from __future__ import annotations

from typing import Any

import pytest

from tests._project import project_app


def test_schema_warning_carries_input_and_unavailable_detail() -> None:
    from haute.schemas import SchemaWarning

    assert SchemaWarning(input="policy", column="region", status="missing").model_dump(
        exclude_none=True
    ) == {
        "input": "policy",
        "column": "region",
        "status": "missing",
    }
    assert SchemaWarning(
        input="rates", status="unavailable", detail="Missing rates file"
    ).model_dump(exclude_none=True) == {
        "input": "rates",
        "status": "unavailable",
        "detail": "Missing rates file",
    }


@pytest.mark.parametrize(
    "payload",
    [
        {"status": "missing"},
        {"status": "stale", "column": None},
        {"status": "unavailable", "input": "policy"},
        {"status": "unavailable", "input": "policy", "detail": "Cannot resolve", "column": "x"},
    ],
)
def test_schema_warning_rejects_incomplete_or_contradictory_payload(
    payload: dict[str, Any],
) -> None:
    from pydantic import ValidationError

    from haute.schemas import SchemaWarning

    with pytest.raises(ValidationError):
        SchemaWarning.model_validate(payload)


@pytest.mark.parametrize("outputs", [["premium"], ["premium", "audit"]])
def test_editor_identity_names_every_instance_output(outputs: list[str]) -> None:
    from fastapi.testclient import TestClient

    app = project_app()

    response = TestClient(app).post(
        "/api/pipeline/editor-identities",
        json={
            "nodes": [
                {
                    "node_id": "rating_ie",
                    "label": "rating_ie",
                    "node_type": "submodel",
                    "alias": "rating_ie",
                    "instance_of": "rating",
                    "source_handles": [f"out__{name}" for name in outputs],
                }
            ]
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["identities"][0]["source_handle_input_names"] == {
        f"out__{name}": "rating_ie" if len(outputs) == 1 else f"rating_ie_{name}"
        for name in outputs
    }


@pytest.mark.parametrize("field,value", [("instance_of", None), ("source_handles", [])])
def test_editor_identity_refuses_occurrence_facts_different_from_context(
    field: str, value: Any
) -> None:
    from fastapi.testclient import TestClient

    app = project_app()
    from tests.test_submodel_instances import _reuse_graph

    node = {
        "node_id": "rating_ie",
        "label": "rating_ie",
        "node_type": "submodel",
        "alias": "rating_ie",
        "instance_of": "rating",
        "source_handles": ["out__premium"],
    }
    node[field] = value
    response = TestClient(app).post(
        "/api/pipeline/editor-identities",
        json={
            "nodes": [node],
            "graph": _reuse_graph().model_dump(by_alias=True),
        },
    )
    assert response.status_code == 422, response.text
    assert field in response.text


def test_editor_identity_refuses_instance_of_on_ordinary_node() -> None:
    from fastapi.testclient import TestClient

    app = project_app()

    response = TestClient(app).post(
        "/api/pipeline/editor-identities",
        json={
            "nodes": [
                {
                    "node_id": "copy",
                    "label": "copy",
                    "node_type": "polars",
                    "instance_of": "owner",
                }
            ]
        },
    )
    assert response.status_code == 422
    assert "instance_of is only valid for a submodel identity" in response.text


def _normalise_schema(schema: dict[str, Any] | None) -> Any:
    if schema is None:
        return None
    if "$ref" in schema:
        return {"$ref": schema["$ref"]}
    if schema.get("type") == "array":
        return {
            "type": "array",
            "items": _normalise_schema(schema.get("items")),
        }
    return {key: schema[key] for key in ("type", "title") if key in schema}


def _api_contract_fingerprint() -> dict[str, dict[str, dict[str, Any]]]:
    app = project_app()

    openapi = app.openapi()
    fingerprint: dict[str, dict[str, dict[str, Any]]] = {}

    for path, methods in sorted(openapi["paths"].items()):
        if not path.startswith("/api/"):
            continue

        fingerprint[path] = {}
        for method, spec in sorted(methods.items()):
            success_schema = None
            for status_code in ("200", "201", "202"):
                response = spec.get("responses", {}).get(status_code)
                if response is None:
                    continue
                success_schema = (
                    response.get("content", {}).get("application/json", {}).get("schema")
                )
                break

            fingerprint[path][method.upper()] = {
                "request_ref": (
                    spec.get("requestBody", {})
                    .get("content", {})
                    .get("application/json", {})
                    .get("schema", {})
                    .get("$ref")
                ),
                "success_schema": _normalise_schema(success_schema),
            }

    return fingerprint


EXPECTED_API_CONTRACT_FINGERPRINT = {
    "/api/assistant/changes/undo": {
        "POST": {
            "request_ref": "#/components/schemas/AssistantUndoRequest",
            "success_schema": {"$ref": "#/components/schemas/AssistantUndoResponse"},
        }
    },
    "/api/assistant/message": {
        "POST": {
            "request_ref": "#/components/schemas/AssistantMessageRequest",
            # SSE StreamingResponse — an event stream, not a JSON body; the
            # per-event wire contract is the AssistantStreamEvent union.
            "success_schema": None,
        },
    },
    "/api/assistant/session": {
        "POST": {
            "request_ref": "#/components/schemas/AssistantSessionRequest",
            "success_schema": {"$ref": "#/components/schemas/AssistantSessionResponse"},
        },
    },
    "/api/assistant/sessions": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/AssistantSessionListResponse"},
        },
    },
    "/api/assistant/status": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/AssistantStatusResponse"},
        },
    },
    "/api/banding/stats": {
        "POST": {
            "request_ref": "#/components/schemas/BandingStatsRequest",
            "success_schema": {"$ref": "#/components/schemas/BandingStatsResponse"},
        },
    },
    "/api/databricks/catalogs": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/CatalogListResponse"},
        },
    },
    "/api/databricks/schemas": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/SchemaListResponse"},
        },
    },
    "/api/databricks/tables": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/TableListResponse"},
        },
    },
    "/api/databricks/warehouses": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/WarehouseListResponse"},
        },
    },
    "/api/explore/pivots/cancel/{job_id}": {
        "POST": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/ExplorePivotStatusResponse"},
        },
    },
    "/api/explore/pivots/members": {
        "POST": {
            "request_ref": "#/components/schemas/ExplorePivotMembersRequest",
            "success_schema": {"$ref": "#/components/schemas/ExplorePivotMembersResponse"},
        },
    },
    "/api/explore/pivots/run": {
        "POST": {
            "request_ref": "#/components/schemas/ExplorePivotRunRequest",
            "success_schema": {"$ref": "#/components/schemas/ExplorePivotRunResponse"},
        },
    },
    "/api/explore/pivots/status/{job_id}": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/ExplorePivotStatusResponse"},
        },
    },
    "/api/explore/relationships": {
        "POST": {
            "request_ref": "#/components/schemas/ExploreRelationshipsRequest",
            "success_schema": {"$ref": "#/components/schemas/ExploreRelationshipsResponse"},
        },
    },
    "/api/files": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/BrowseFilesResponse"},
        },
    },
    "/api/input-cache/build": {
        "POST": {
            "request_ref": "#/components/schemas/InputCacheBuildRequest",
            "success_schema": {"$ref": "#/components/schemas/InputCacheBuildResponse"},
        },
    },
    "/api/input-cache/clear": {
        "POST": {
            "request_ref": "#/components/schemas/InputCacheSourceRequest",
            "success_schema": {"$ref": "#/components/schemas/InputCacheSnapshotStatusResponse"},
        },
    },
    "/api/input-cache/jobs/{job_id}": {
        "DELETE": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/InputCacheCancelResponse"},
        },
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/InputCacheJobStatusResponse"},
        },
    },
    "/api/input-cache/status": {
        "POST": {
            "request_ref": "#/components/schemas/InputCacheSourceRequest",
            "success_schema": {"$ref": "#/components/schemas/InputCacheSnapshotStatusResponse"},
        },
    },
    "/api/io-capabilities": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/IoCapabilitiesResponse"},
        },
    },
    "/api/cache/nodes": {
        "POST": {
            "request_ref": "#/components/schemas/CacheNodesRequest",
            "success_schema": {"$ref": "#/components/schemas/CacheNodesResponse"},
        },
    },
    "/api/cache/clear": {
        "POST": {
            "request_ref": "#/components/schemas/CacheClearRequest",
            "success_schema": {"$ref": "#/components/schemas/CacheClearResponse"},
        },
    },
    "/api/cache/usage": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/CacheUsageResponse"},
        },
    },
    "/api/git/archive": {
        "POST": {
            "request_ref": "#/components/schemas/GitArchiveRequest",
            "success_schema": {"$ref": "#/components/schemas/GitArchiveResponse"},
        },
    },
    "/api/git/branches": {
        "DELETE": {
            "request_ref": "#/components/schemas/GitDeleteBranchRequest",
            "success_schema": {"$ref": "#/components/schemas/GitDeleteBranchResponse"},
        },
    },
    "/api/git/capture": {
        "POST": {
            "request_ref": "#/components/schemas/GitCaptureRequest",
            "success_schema": {"$ref": "#/components/schemas/SaveCapture"},
        },
    },
    "/api/git/commit": {
        "POST": {
            "request_ref": "#/components/schemas/GitCommitRequest",
            "success_schema": {"$ref": "#/components/schemas/GitCommitResponse"},
        },
    },
    "/api/git/commit-context/{sha}": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/GitCommitContext"},
        },
    },
    "/api/git/identity": {
        "POST": {
            "request_ref": "#/components/schemas/GitSetIdentityRequest",
            "success_schema": {"$ref": "#/components/schemas/GitSetIdentityResponse"},
        },
    },
    "/api/git/milestones": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/GitMilestonesResponse"},
        },
    },
    "/api/git/milestones/{sha}/saves": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/GitLedgerSavesResponse"},
        },
    },
    "/api/git/version-labels": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/GitVersionLabelsResponse"},
        },
    },
    "/api/git/branch-away": {
        "POST": {
            "request_ref": "#/components/schemas/GitBranchAwayRequest",
            "success_schema": {"$ref": "#/components/schemas/GitBranchAwayResponse"},
        },
    },
    "/api/git/interrupted/retry": {
        "POST": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/GitWorkingBranchResponse"},
        },
    },
    "/api/git/lock-notice/dismiss": {
        "POST": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/GitWorkingBranchResponse"},
        },
    },
    "/api/git/ci-lock": {
        "POST": {
            "request_ref": "#/components/schemas/GitCiLockRequest",
            "success_schema": {"$ref": "#/components/schemas/GitCiLockResponse"},
        },
    },
    "/api/git/ci-lock/dismiss": {
        "POST": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/GitWorkingBranchResponse"},
        },
    },
    "/api/git/fast-forward": {
        "POST": {
            "request_ref": "#/components/schemas/GitFastForwardRequest",
            "success_schema": {"$ref": "#/components/schemas/GitFastForwardResponse"},
        },
    },
    "/api/git/graph": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/GitGraphResponse"},
        },
    },
    "/api/git/pending-saves": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/GitLedgerSavesResponse"},
        },
    },
    "/api/git/push": {
        "POST": {
            "request_ref": "#/components/schemas/GitPushRequest",
            "success_schema": {"$ref": "#/components/schemas/GitPushResponse"},
        },
    },
    "/api/git/ci-secrets": {
        "POST": {
            "request_ref": "#/components/schemas/GitCiSecretsRequest",
            "success_schema": {"$ref": "#/components/schemas/GitCiSecrets"},
        },
    },
    "/api/git/bring-in": {
        "POST": {
            "request_ref": "#/components/schemas/GitBringInRequest",
            "success_schema": {"$ref": "#/components/schemas/GitBringInResponse"},
        },
    },
    "/api/git/bring-in/check": {
        "POST": {
            "request_ref": "#/components/schemas/GitBringInCheckRequest",
            "success_schema": {"$ref": "#/components/schemas/GitBringInCheck"},
        },
    },
    "/api/git/remote-branches/refresh": {
        "POST": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/GitRemoteRefreshResponse"},
        },
    },
    "/api/git/remotes": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/GitRemotesResponse"},
        },
    },
    "/api/git/remote-access": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/GitRemoteAccess"},
        },
    },
    "/api/git/sign-in": {
        "POST": {
            "request_ref": "#/components/schemas/GitSignInRequest",
            "success_schema": {"$ref": "#/components/schemas/GitRemoteAccess"},
        },
    },
    "/api/git/pipeline-sign-in": {
        "POST": {
            "request_ref": "#/components/schemas/GitSignInRequest",
            "success_schema": {"$ref": "#/components/schemas/GitRemotesResponse"},
        },
    },
    "/api/git/restore": {
        "POST": {
            "request_ref": "#/components/schemas/GitRestoreRequest",
            "success_schema": {"$ref": "#/components/schemas/GitRestoreResponse"},
        },
    },
    "/api/git/restore-version": {
        "POST": {
            "request_ref": "#/components/schemas/GitRestoreVersionRequest",
            "success_schema": {"$ref": "#/components/schemas/GitRestoreVersionResponse"},
        },
    },
    "/api/git/show/{sha}": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/PipelineGraph"},
        },
    },
    "/api/git/storage/bind": {
        "POST": {
            "request_ref": "#/components/schemas/GitBindStorageRequest",
            "success_schema": {"$ref": "#/components/schemas/GitBindStorageResponse"},
        },
    },
    "/api/git/storage/bind/ack": {
        "POST": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/GitWorkingBranchResponse"},
        },
    },
    "/api/git/storage/fork": {
        "POST": {
            "request_ref": "#/components/schemas/GitForkStorageRequest",
            "success_schema": {"$ref": "#/components/schemas/GitForkStorageResponse"},
        },
    },
    "/api/git/storage/retry": {
        "POST": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/GitWorkingBranchResponse"},
        },
    },
    "/api/git/storage/upstream/check": {
        "POST": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/GitUpstreamStatusResponse"},
        },
    },
    "/api/git/storage/upstream/pull": {
        "POST": {
            "request_ref": "#/components/schemas/GitUpstreamPullRequest",
            "success_schema": {"$ref": "#/components/schemas/GitFastForwardResponse"},
        },
    },
    "/api/git/undelete": {
        "POST": {
            "request_ref": "#/components/schemas/GitUndeleteRequest",
            "success_schema": {"$ref": "#/components/schemas/GitUndeleteResponse"},
        },
    },
    "/api/git/repair-pair": {
        "POST": {
            "request_ref": "#/components/schemas/GitRepairPairRequest",
            "success_schema": {"$ref": "#/components/schemas/GitRepairPairResponse"},
        },
    },
    "/api/git/working-branch": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/GitWorkingBranchResponse"},
        },
        "POST": {
            "request_ref": "#/components/schemas/GitSetWorkingBranchRequest",
            "success_schema": {"$ref": "#/components/schemas/GitSetWorkingBranchResponse"},
        },
    },
    "/api/git/working-branches": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/GitWorkingBranchesResponse"},
        },
        "POST": {
            "request_ref": "#/components/schemas/GitCreateWorkingBranchRequest",
            "success_schema": {"$ref": "#/components/schemas/GitCreateWorkingBranchResponse"},
        },
    },
    "/api/git/prefs": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/GitPrefs"},
        },
        "POST": {
            "request_ref": "#/components/schemas/GitPrefs",
            "success_schema": {"$ref": "#/components/schemas/GitPrefs"},
        },
    },
    "/api/json-cache/infer": {
        "POST": {
            "request_ref": "#/components/schemas/JsonCacheInferRequest",
            "success_schema": {"$ref": "#/components/schemas/JsonCacheInferResponse"},
        },
    },
    "/api/mlflow/experiments": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/MlflowExperimentList"},
        },
    },
    "/api/mlflow/model-versions": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/MlflowModelVersionList"},
        },
    },
    "/api/mlflow/models": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/MlflowModelList"},
        },
    },
    "/api/mlflow/runs": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/MlflowRunList"},
        },
    },
    "/api/model-file": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/ModelFileInspectionResponse"},
        },
    },
    "/api/modelling/dispersion/cancel/{job_id}": {
        "POST": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/DispersionEstimateStatusResponse"},
        },
    },
    "/api/modelling/dispersion/estimate": {
        "POST": {
            "request_ref": "#/components/schemas/DispersionEstimateRequest",
            "success_schema": {"$ref": "#/components/schemas/DispersionEstimateResponse"},
        },
    },
    "/api/modelling/dispersion/status/{job_id}": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/DispersionEstimateStatusResponse"},
        },
    },
    "/api/modelling/estimate": {
        "POST": {
            "request_ref": "#/components/schemas/TrainEstimateRequest",
            "success_schema": {"$ref": "#/components/schemas/TrainEstimateResponse"},
        },
    },
    "/api/modelling/export": {
        "POST": {
            "request_ref": "#/components/schemas/ExportScriptRequest",
            "success_schema": {"$ref": "#/components/schemas/ExportScriptResponse"},
        },
    },
    "/api/mlflow/destinations": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/MlflowDestinationsResponse"},
        },
    },
    "/api/mlflow/settings": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/MlflowSettingsResponse"},
        },
        "PUT": {
            "request_ref": "#/components/schemas/MlflowSettingsUpdateRequest",
            "success_schema": {"$ref": "#/components/schemas/MlflowSettingsResponse"},
        },
    },
    "/api/mlflow/test-connection": {
        "POST": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/MlflowTestConnectionResponse"},
        },
    },
    "/api/modelling/mlflow/log": {
        "POST": {
            "request_ref": "#/components/schemas/LogExperimentRequest",
            "success_schema": {"$ref": "#/components/schemas/LogExperimentResponse"},
        },
    },
    "/api/modelling/model-cache": {
        "DELETE": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/ModelCacheClearResponse"},
        },
    },
    "/api/modelling/save": {
        "POST": {
            "request_ref": "#/components/schemas/SaveModelRequest",
            "success_schema": {"$ref": "#/components/schemas/SaveModelResponse"},
        },
    },
    "/api/modelling/save/destination": {
        "POST": {
            "request_ref": "#/components/schemas/ModelSaveDestinationRequest",
            "success_schema": {"$ref": "#/components/schemas/ModelSaveDestinationResponse"},
        },
    },
    "/api/modelling/train": {
        "POST": {
            "request_ref": "#/components/schemas/TrainRequest",
            "success_schema": {"$ref": "#/components/schemas/TrainResponse"},
        },
    },
    "/api/modelling/train/cancel/{job_id}": {
        "POST": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/TrainStatusResponse"},
        },
    },
    "/api/modelling/gpu": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/ModellingGpuStatusResponse"},
        },
    },
    "/api/modelling/train/status/{job_id}": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/TrainStatusResponse"},
        },
    },
    "/api/node-data/cancel/{job_id}": {
        "POST": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/NodeDataStatusResponse"},
        },
    },
    "/api/node-data/clear": {
        "POST": {
            "request_ref": "#/components/schemas/NodeDataRequest",
            "success_schema": {"$ref": "#/components/schemas/NodeDataClearResponse"},
        },
    },
    "/api/node-data/point": {
        "POST": {
            "request_ref": "#/components/schemas/NodeDataRequest",
            "success_schema": {"$ref": "#/components/schemas/NodeDataPointResponse"},
        },
    },
    "/api/node-data/profile": {
        "POST": {
            "request_ref": "#/components/schemas/NodeDataRequest",
            "success_schema": {"$ref": "#/components/schemas/NodeDataProfileResponse"},
        },
    },
    "/api/node-data/run": {
        "POST": {
            "request_ref": "#/components/schemas/NodeDataRunRequest",
            "success_schema": {"$ref": "#/components/schemas/NodeDataRunResponse"},
        },
    },
    "/api/node-data/status/{job_id}": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/NodeDataStatusResponse"},
        },
    },
    "/api/optimiser/apply": {
        "POST": {
            "request_ref": "#/components/schemas/OptimiserApplyRequest",
            "success_schema": {"$ref": "#/components/schemas/OptimiserApplyResponse"},
        },
    },
    "/api/optimiser/estimate": {
        "POST": {
            "request_ref": "#/components/schemas/OptimiserEstimateRequest",
            "success_schema": {"$ref": "#/components/schemas/OptimiserEstimateResponse"},
        },
    },
    "/api/optimiser/frontier/auto-range/start": {
        "POST": {
            "request_ref": "#/components/schemas/OptimiserFrontierAutoRangeRequest",
            "success_schema": {
                "$ref": "#/components/schemas/OptimiserFrontierAutoRangeStartResponse"
            },
        },
    },
    "/api/optimiser/frontier/auto-range/cancel/{job_id}": {
        "POST": {
            "request_ref": None,
            "success_schema": {
                "$ref": "#/components/schemas/OptimiserFrontierAutoRangeStatusResponse"
            },
        },
    },
    "/api/optimiser/frontier/auto-range/status/{job_id}": {
        "GET": {
            "request_ref": None,
            "success_schema": {
                "$ref": "#/components/schemas/OptimiserFrontierAutoRangeStatusResponse"
            },
        },
    },
    "/api/optimiser/frontier/select": {
        "POST": {
            "request_ref": "#/components/schemas/OptimiserFrontierSelectRequest",
            "success_schema": {"$ref": "#/components/schemas/OptimiserFrontierSelectResponse"},
        },
    },
    "/api/optimiser/mlflow/log": {
        "POST": {
            "request_ref": "#/components/schemas/OptimiserMlflowLogRequest",
            "success_schema": {"$ref": "#/components/schemas/OptimiserMlflowLogResponse"},
        },
    },
    "/api/optimiser/save": {
        "POST": {
            "request_ref": "#/components/schemas/OptimiserSaveRequest",
            "success_schema": {"$ref": "#/components/schemas/OptimiserSaveResponse"},
        },
    },
    "/api/optimiser/segments": {
        "POST": {
            "request_ref": "#/components/schemas/OptimiserSegmentsRequest",
            "success_schema": {"$ref": "#/components/schemas/OptimiserSegmentsResponse"},
        },
    },
    "/api/optimiser/segments/index": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/OptimiserSegmentIndexResponse"},
        },
    },
    "/api/optimiser/solve": {
        "POST": {
            "request_ref": "#/components/schemas/OptimiserSolveRequest",
            "success_schema": {"$ref": "#/components/schemas/OptimiserSolveResponse"},
        },
    },
    "/api/optimiser/solve/cancel/{job_id}": {
        "POST": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/OptimiserStatusResponse"},
        },
    },
    "/api/optimiser/solve/status/{job_id}": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/OptimiserStatusResponse"},
        },
    },
    "/api/output-assemble/dry-run": {
        "POST": {
            "request_ref": "#/components/schemas/OutputAssembleDryRunRequest",
            "success_schema": {"$ref": "#/components/schemas/OutputAssembleDryRunResponse"},
        },
    },
    "/api/pipeline": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/PipelineEditorDocument"},
        },
    },
    "/api/pipeline-settings": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/PipelineSettingsResponse"},
        },
        "PATCH": {
            "request_ref": "#/components/schemas/PipelineSettingsValues",
            "success_schema": {"$ref": "#/components/schemas/PipelineSettingsResponse"},
        },
    },
    "/api/pipeline/editor-identities": {
        "POST": {
            "request_ref": "#/components/schemas/EditorIdentitiesRequest",
            "success_schema": {"$ref": "#/components/schemas/EditorIdentitiesResponse"},
        },
    },
    "/api/pipeline/polars-steps/free-code-columns": {
        "POST": {
            "request_ref": "#/components/schemas/PolarsFreeCodeColumnsRequest",
            "success_schema": {"$ref": "#/components/schemas/PolarsFreeCodeColumnsResponse"},
        },
    },
    "/api/pipeline/polars-steps/render": {
        "POST": {
            "request_ref": "#/components/schemas/PolarsStepsRenderRequest",
            "success_schema": {"$ref": "#/components/schemas/PolarsStepsRenderResponse"},
        },
    },
    "/api/pipeline/read-json": {
        "POST": {
            "request_ref": "#/components/schemas/ReadJsonRequest",
            "success_schema": {"$ref": "#/components/schemas/ReadJsonResponse"},
        },
    },
    "/api/pipeline/preview": {
        "POST": {
            "request_ref": "#/components/schemas/PreviewNodeRequest",
            "success_schema": {"$ref": "#/components/schemas/PreviewNodeResponse"},
        },
    },
    "/api/pipeline/preview/inputs": {
        "POST": {
            "request_ref": "#/components/schemas/PreviewInputsRequest",
            "success_schema": {"$ref": "#/components/schemas/PreviewInputsResponse"},
        },
    },
    "/api/pipeline/preview/progress/{request_id}": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/PreviewProgressResponse"},
        },
    },
    "/api/pipeline/recovery-preview": {
        "POST": {
            "request_ref": "#/components/schemas/RecoveryPreviewRequest",
            "success_schema": {"$ref": "#/components/schemas/PreviewNodeResponse"},
        },
    },
    "/api/pipeline/node/save": {
        "POST": {
            "request_ref": "#/components/schemas/PipelineNodeSaveRequest",
            "success_schema": {"$ref": "#/components/schemas/PipelineEditorDocument"},
        },
    },
    "/api/pipeline/repair/options": {
        "POST": {
            "request_ref": "#/components/schemas/PipelineRepairOptionsRequest",
            "success_schema": {"$ref": "#/components/schemas/PipelineRepairOptionsResponse"},
        },
    },
    "/api/pipeline/repair/recover/apply": {
        "POST": {
            "request_ref": "#/components/schemas/PipelineRepairRecoverRequest",
            "success_schema": {"$ref": "#/components/schemas/PipelineRepairApplyResponse"},
        },
    },
    "/api/pipeline/repair/remove/apply": {
        "POST": {
            "request_ref": "#/components/schemas/PipelineRepairRemoveRequest",
            "success_schema": {"$ref": "#/components/schemas/PipelineRepairApplyResponse"},
        },
    },
    "/api/pipeline/repair/connection/remove/apply": {
        "POST": {
            "request_ref": "#/components/schemas/PipelineRepairRemoveConnectionRequest",
            "success_schema": {"$ref": "#/components/schemas/PipelineRepairApplyResponse"},
        },
    },
    "/api/pipeline/output-destination": {
        "POST": {
            "request_ref": "#/components/schemas/OutputDestinationRequest",
            "success_schema": {"$ref": "#/components/schemas/OutputDestinationResponse"},
        },
    },
    "/api/pipeline/save": {
        "POST": {
            "request_ref": "#/components/schemas/SavePipelineRequest",
            "success_schema": {"$ref": "#/components/schemas/SavePipelineResponse"},
        },
    },
    "/api/pipeline/write-output": {
        "POST": {
            "request_ref": "#/components/schemas/WriteOutputRequest",
            "success_schema": {"$ref": "#/components/schemas/WriteOutputResponse"},
        },
    },
    "/api/pipeline/trace": {
        "POST": {
            "request_ref": "#/components/schemas/TraceRequest",
            "success_schema": {"$ref": "#/components/schemas/TraceResponse"},
        },
    },
    "/api/pipeline/{name}": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/PipelineEditorDocument"},
        },
    },
    "/api/pipelines": {
        "GET": {
            "request_ref": None,
            "success_schema": {
                "type": "array",
                "items": {"$ref": "#/components/schemas/PipelineSummary"},
            },
        },
    },
    "/api/project-files": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/ProjectFolderResponse"},
        },
    },
    "/api/project-files/content": {
        "DELETE": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/ProjectFileDeleteResponse"},
        },
        # The file itself, as an attachment: no JSON body.
        "GET": {"request_ref": None, "success_schema": {}},
        # The raw file is the body, read as a stream rather than a declared model.
        "PUT": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/ProjectFileWriteResponse"},
        },
    },
    "/api/rating/levels": {
        "POST": {
            "request_ref": "#/components/schemas/RatingLevelsRequest",
            "success_schema": {"$ref": "#/components/schemas/RatingLevelsResponse"},
        },
    },
    "/api/schema": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/SchemaResponse"},
        },
    },
    "/api/session": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/SessionStatusResponse"},
        },
    },
    "/api/session/bootstrap": {
        "POST": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/SessionStatusResponse"},
        },
    },
    "/api/submodel/create": {
        "POST": {
            "request_ref": "#/components/schemas/CreateSubmodelRequest",
            "success_schema": {"$ref": "#/components/schemas/CreateSubmodelResponse"},
        },
    },
    "/api/submodel/dissolve": {
        "POST": {
            "request_ref": "#/components/schemas/DissolveSubmodelRequest",
            "success_schema": {"$ref": "#/components/schemas/DissolveSubmodelResponse"},
        },
    },
    "/api/submodel/instance": {
        "POST": {
            "request_ref": "#/components/schemas/CreateNodeInstanceRequest",
            "success_schema": {"$ref": "#/components/schemas/CreateNodeInstanceResponse"},
        }
    },
    "/api/submodel/{definition_id}": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/SubmodelGraphResponse"},
        },
    },
    "/api/utility": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/UtilityListResponse"},
        },
        "POST": {
            "request_ref": "#/components/schemas/UtilityCreateRequest",
            "success_schema": {"$ref": "#/components/schemas/UtilityWriteResponse"},
        },
    },
    "/api/utility/{module}": {
        "DELETE": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/UtilityDeleteResponse"},
        },
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/UtilityReadResponse"},
        },
        "PUT": {
            "request_ref": "#/components/schemas/UtilityWriteRequest",
            "success_schema": {"$ref": "#/components/schemas/UtilityWriteResponse"},
        },
    },
    "/api/workbench": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/WorkbenchStatusResponse"},
        },
    },
    # The workbook's bytes, not JSON.
    "/api/workbench/export": {
        "POST": {
            "request_ref": "#/components/schemas/WorkbenchExportRequest",
            "success_schema": None,
        },
    },
    "/api/workbench/import": {
        "POST": {
            "request_ref": "#/components/schemas/WorkbenchImportRequest",
            "success_schema": {"$ref": "#/components/schemas/WorkbenchImportResponse"},
        },
    },
    "/api/workbench/form": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/WorkbenchFormResponse"},
        },
        "PUT": {
            "request_ref": "#/components/schemas/WorkbenchFormSaveRequest",
            "success_schema": {"$ref": "#/components/schemas/WorkbenchFormSaveResponse"},
        },
    },
    "/api/workbench/params": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/WorkbenchParamFileResponse"},
        },
    },
    "/api/workbench/price": {
        "POST": {
            "request_ref": "#/components/schemas/WorkbenchPriceRequest",
            "success_schema": {"$ref": "#/components/schemas/WorkbenchPriceResponse"},
        },
    },
    "/api/workbench/store-catalogue": {
        "POST": {
            "request_ref": "#/components/schemas/WorkbenchStoreCatalogueRequest",
            "success_schema": {"$ref": "#/components/schemas/WorkbenchStoreCatalogueResponse"},
        },
    },
    "/api/workbench/store-compare": {
        "POST": {
            "request_ref": "#/components/schemas/WorkbenchStoreCompareRequest",
            "success_schema": {"$ref": "#/components/schemas/WorkbenchStoreCompareResponse"},
        },
    },
    "/api/workbench/store-sql": {
        "POST": {
            "request_ref": "#/components/schemas/WorkbenchStoreSqlRequest",
            "success_schema": {"$ref": "#/components/schemas/WorkbenchStoreSqlResponse"},
        },
    },
    "/api/workbench/tables": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/WorkbenchTablesResponse"},
        },
    },
    "/api/workbench/test-quotes": {
        "GET": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/WorkbenchTestQuotesResponse"},
        },
        "POST": {
            "request_ref": "#/components/schemas/WorkbenchTestQuoteSaveRequest",
            "success_schema": {"$ref": "#/components/schemas/WorkbenchTestQuoteWriteResponse"},
        },
    },
    "/api/workbench/test-quotes/accept": {
        "POST": {
            "request_ref": "#/components/schemas/WorkbenchTestQuotesAcceptRequest",
            "success_schema": {"$ref": "#/components/schemas/WorkbenchTestQuotesAcceptResponse"},
        },
    },
    "/api/workbench/test-quotes/{file}": {
        "DELETE": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/WorkbenchTestQuoteWriteResponse"},
        },
    },
    "/api/workbench/test-quotes/{file}/open": {
        "POST": {
            "request_ref": "#/components/schemas/WorkbenchTestQuoteOpenRequest",
            "success_schema": {"$ref": "#/components/schemas/WorkbenchTestQuoteOpenResponse"},
        },
    },
    "/api/workbench/test-quotes/{file}/run": {
        "POST": {
            "request_ref": None,
            "success_schema": {"$ref": "#/components/schemas/WorkbenchTestQuoteRunResponse"},
        },
    },
}


# pydantic < 2.13 publishes separate "-Input"/"-Output" component schemas even when
# the two are identical; pydantic >= 2.13 merges such pairs back to the bare name.
# EXPECTED_API_CONTRACT_FINGERPRINT above uses the forward-looking (merged) refs;
# the retrospective (pydantic < 2.13) shape differs by exactly these renames.
# Delete this map and the failover below once the pydantic floor reaches 2.13.
_RETROSPECTIVE_REF_RENAMES = {
    "#/components/schemas/PipelineGraph": "#/components/schemas/PipelineGraph-Output",
}


def _retrospective_fingerprint(
    forward: dict[str, dict[str, dict[str, Any]]],
) -> dict[str, dict[str, dict[str, Any]]]:
    def rename(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: rename(inner) for key, inner in value.items()}
        if isinstance(value, str):
            return _RETROSPECTIVE_REF_RENAMES.get(value, value)
        return value

    return rename(forward)


def test_openapi_contract_fingerprint_matches_expected_snapshot() -> None:
    app = project_app()

    # Route refs alone cannot detect a changed warning payload.
    assert app.openapi()["components"]["schemas"]["SchemaWarning"] == {
        "type": "object",
        "title": "SchemaWarning",
        "required": ["status"],
        "properties": {
            "column": {"anyOf": [{"type": "string"}, {"type": "null"}], "title": "Column"},
            "status": {"type": "string", "title": "Status"},
            "input": {"anyOf": [{"type": "string"}, {"type": "null"}], "title": "Input"},
            "detail": {"anyOf": [{"type": "string"}, {"type": "null"}], "title": "Detail"},
        },
    }
    actual = _api_contract_fingerprint()
    if actual == EXPECTED_API_CONTRACT_FINGERPRINT:
        return
    # Failover for pydantic < 2.13 resolutions (the current lock): the only
    # tolerated difference from the forward-looking snapshot is the known ref
    # split above — any real contract drift fails fast on this delta.
    assert actual == _retrospective_fingerprint(EXPECTED_API_CONTRACT_FINGERPRINT)
