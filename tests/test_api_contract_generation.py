"""Generation contracts for the cross-stack API schema pilots."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from haute._estimate_calibration import CALIBRATION_MAX_BASIS_POINTS
from haute._execution_schemas import MAX_JSON_SAFE_INTEGER
from haute.schemas import TrainEstimateResponse, UtilityWriteResponse
from scripts.generate_api_contracts import (
    GENERATED_SCHEMA_PATH,
    REQUEST_CONTRACT_GROUPS,
    REQUEST_GROUPS_KEYWORD,
    RESPONSE_CONTRACT_GROUPS,
    RESPONSE_GROUPS_KEYWORD,
    SHARED_RESPONSE_GROUPS_KEYWORD,
    _ResponseJsonSchema,
    _serialized_definitions,
    build_contract_bundle,
    main,
    render_contract_bundle,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _non_null_branch(schema: dict[str, object]) -> dict[str, object]:
    alternatives = schema["anyOf"]
    assert isinstance(alternatives, list)
    branches = [
        branch
        for branch in alternatives
        if isinstance(branch, dict) and branch.get("type") != "null"
    ]
    assert len(branches) == 1
    return branches[0]


def _reachable_definitions(bundle: dict[str, Any]) -> set[str]:
    definitions = bundle["$defs"]
    reached: set[str] = set()
    pending: list[object] = list(bundle["properties"].values())
    while pending:
        node = pending.pop()
        if isinstance(node, dict):
            reference = node.get("$ref")
            if isinstance(reference, str) and reference.startswith("#/$defs/"):
                name = reference.removeprefix("#/$defs/")
                if name not in reached:
                    reached.add(name)
                    pending.append(definitions[name])
            pending.extend(value for key, value in node.items() if key != "$ref")
        elif isinstance(node, list):
            pending.extend(node)
    return reached


def test_committed_contract_bundle_is_current_and_byte_stable() -> None:
    first = render_contract_bundle()
    second = render_contract_bundle()

    assert first == second
    assert first.endswith("\n")
    assert GENERATED_SCHEMA_PATH.read_text(encoding="utf-8") == first
    assert json.loads(first) == build_contract_bundle()


def test_contract_bundle_contains_closed_contract_roots() -> None:
    bundle = build_contract_bundle()

    assert bundle["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert bundle["type"] == "object"
    assert bundle["additionalProperties"] is False
    request_roots = [
        model.__name__ for models in REQUEST_CONTRACT_GROUPS.values() for model in models
    ]
    response_roots = [
        model.__name__ for models in RESPONSE_CONTRACT_GROUPS.values() for model in models
    ]
    assert bundle["required"] == [
        "execution_strategy_diagnostic",
        "explore_charts",
        *request_roots,
        *response_roots,
    ]
    assert bundle["properties"] == {
        "execution_strategy_diagnostic": {"$ref": "#/$defs/ExecutionStrategyDiagnosticPayload"},
        "explore_charts": {"$ref": "#/$defs/ExploreChartsConfig"},
        **{name: {"$ref": f"#/$defs/{name}"} for name in request_roots},
        **{name: {"$ref": f"#/$defs/{name}"} for name in response_roots},
    }
    assert bundle[REQUEST_GROUPS_KEYWORD] == {
        group: [model.__name__ for model in models]
        for group, models in REQUEST_CONTRACT_GROUPS.items()
    }
    assert bundle[RESPONSE_GROUPS_KEYWORD] == {
        group: [model.__name__ for model in models]
        for group, models in RESPONSE_CONTRACT_GROUPS.items()
    }
    assert bundle[SHARED_RESPONSE_GROUPS_KEYWORD] == ["execution-metrics", "pipeline-graph"]
    assert bundle[RESPONSE_GROUPS_KEYWORD]["execution-metrics"] == ["ExecutionMetricsPayload"]
    assert bundle[RESPONSE_GROUPS_KEYWORD]["pipeline-graph"] == ["PipelineGraph"]
    # One validator module per group, so no name is both a request and a response group.
    assert not set(REQUEST_CONTRACT_GROUPS) & set(RESPONSE_CONTRACT_GROUPS)

    definitions = bundle["$defs"]
    assert set(definitions) >= set(request_roots) | set(response_roots)
    # Every definition belongs to some contract root: nothing is orphaned.
    assert _reachable_definitions(bundle) == set(definitions)
    assert set(definitions) >= {
        "ChartAxes",
        "ChartAxisConfig",
        "ChartCategory",
        "ChartLegend",
        "ChartSecondaryAxisConfig",
        "ChartSeriesOverride",
        "ChartValueEncoding",
        "ExecutionStrategyBoundaryCollectionPayload",
        "ExecutionStrategyBoundaryPayload",
        "ExecutionStrategyDiagnosticPayload",
        "ExecutionStrategyProvenanceCollectionPayload",
        "ExecutionStrategyProvenancePayload",
        "ExecutionStrategyReasonCollectionPayload",
        "ExecutionStrategyReasonPayload",
        "ExploreChartConfig",
        "ExploreChartsConfig",
    }

    diagnostic = definitions["ExecutionStrategyDiagnosticPayload"]
    assert diagnostic["properties"]["schema_version"]["const"] == 1
    assert diagnostic["properties"]["boundaries"]["$ref"] == (
        "#/$defs/ExecutionStrategyBoundaryCollectionPayload"
    )
    chart = definitions["ExploreChartConfig"]
    assert chart["properties"]["version"]["const"] == 1
    assert set(chart["required"]) == {
        "version",
        "id",
        "name",
        "enabled",
        "pivot_id",
        "kind",
        "orientation",
        "category",
        "value_encodings",
        "series_overrides",
        "axes",
        "legend",
    }


def test_contract_bundle_preserves_browser_safe_bounds_and_closes_chart_models() -> None:
    definitions = build_contract_bundle()["$defs"]

    boundary_rank = definitions["ExecutionStrategyBoundaryPayload"]["properties"][
        "topological_rank"
    ]
    assert boundary_rank == {
        "maximum": MAX_JSON_SAFE_INTEGER,
        "minimum": 0,
        "title": "Topological Rank",
        "type": "integer",
    }

    for collection_name, cap in (
        ("ExecutionStrategyBoundaryCollectionPayload", 32),
        ("ExecutionStrategyReasonCollectionPayload", 32),
        ("ExecutionStrategyProvenanceCollectionPayload", 128),
    ):
        properties = definitions[collection_name]["properties"]
        assert properties["items"]["maxItems"] == cap
        count = _non_null_branch(properties["total_count"])
        assert count["minimum"] == 0
        assert count["maximum"] == MAX_JSON_SAFE_INTEGER

    diagnostic_properties = definitions["ExecutionStrategyDiagnosticPayload"]["properties"]
    for field in (
        "estimated_peak_bytes",
        "raw_estimated_peak_bytes",
        "headroom_bytes",
    ):
        value = _non_null_branch(diagnostic_properties[field])
        assert value["minimum"] == 0
        assert value["maximum"] == MAX_JSON_SAFE_INTEGER
    calibration = _non_null_branch(
        diagnostic_properties["estimate_calibration_factor_basis_points"]
    )
    assert calibration["maximum"] == CALIBRATION_MAX_BASIS_POINTS

    # Chart configs take no field their models do not declare, so no
    # open JSON grammar remains in the bundle.
    assert "JsonValue" not in definitions
    for name in (
        "ExploreChartConfig",
        "ChartCategory",
        "ChartValueEncoding",
        "ChartSeriesOverride",
        "ChartAxes",
        "ChartAxisConfig",
        "ChartSecondaryAxisConfig",
        "ChartLegend",
    ):
        assert definitions[name]["additionalProperties"] is False, name


def test_response_contracts_require_every_field_the_server_sends() -> None:
    utility_write = build_contract_bundle()["$defs"]["UtilityWriteResponse"]

    # Defaulted fields are always serialized, so the browser requires them.
    assert set(utility_write["required"]) == {
        "status",
        "name",
        "module",
        "import_line",
        "content",
        "revision",
        "warnings",
        "git_sha",
        "identity_required",
        "uncaptured",
    }
    assert set(utility_write["required"]) == set(UtilityWriteResponse.model_fields)

    # A field the model drops from its output stays optional.
    estimate = TrainEstimateResponse.model_json_schema(
        mode="serialization",
        schema_generator=_ResponseJsonSchema,
    )
    assert "evaluation_preview" in estimate["properties"]
    assert "evaluation_preview" not in estimate["required"]
    assert "was_downsampled" in estimate["required"]


def test_request_contracts_read_a_body_as_its_route_does() -> None:
    definitions = build_contract_bundle()["$defs"]
    create = definitions["WorkbenchAppQuoteCreateRequest"]

    # A defaulted field may be left out of a body the route reads, unlike a response's.
    assert set(create["required"]) == {"operation", "form_revision", "release", "values"}
    assert {"source", "reference"} <= set(create["properties"])
    assert create["properties"]["operation"] == {
        "maxLength": 64,
        "minLength": 8,
        "title": "Operation",
        "type": "string",
    }
    assert set(definitions["WorkbenchAppQuoteReopen"]["required"]) == {"version", "reason"}
    assert set(definitions["WorkbenchAppQuoteOutcome"]["required"]) == {"version", "reason"}


def test_a_field_omitted_when_none_admits_no_null() -> None:
    definitions = build_contract_bundle()["$defs"]
    preview = definitions["EvaluationPreviewPayload"]

    # exclude_if drops these whenever they are None, so null is never sent.
    assert preview["properties"]["min_selection_train_rows"] == {
        "minimum": 1,
        "title": "Min Selection Train Rows",
        "type": "integer",
    }
    assert preview["properties"]["development_date_range"] == {
        "$ref": "#/$defs/EvaluationDateRangePayload"
    }
    assert "min_selection_train_rows" not in preview["required"]
    assert definitions["TrainEstimateResponse"]["properties"]["evaluation_preview"] == {
        "$ref": "#/$defs/EvaluationPreviewPayload"
    }
    # A nullable field the server always sends keeps its null branch.
    assert {"type": "null"} in definitions["TrainEstimateResponse"]["properties"]["unavailable"][
        "anyOf"
    ]


def test_serialized_copies_of_a_validation_definition_are_renamed_once() -> None:
    leaf = {"type": "object", "properties": {"a": {"type": "integer"}}}
    bundle: dict[str, Any] = {"Leaf": leaf}
    response = {
        "Leaf": {**leaf, "required": ["a"], "title": "Leaf"},
        "Mid": {"type": "object", "properties": {"leaf": {"$ref": "#/$defs/Leaf"}}},
    }

    first = _serialized_definitions({**response, "One": {"$ref": "#/$defs/Mid"}}, bundle)
    assert set(first) == {"LeafOutput", "Mid", "One"}
    assert first["LeafOutput"]["title"] == "LeafOutput"
    assert first["Mid"]["properties"]["leaf"] == {"$ref": "#/$defs/LeafOutput"}
    bundle.update(first)

    # A second response reaching the same definitions reuses them rather than
    # renaming the one an earlier response stored with renamed references.
    second = _serialized_definitions({**response, "Two": {"$ref": "#/$defs/Mid"}}, bundle)
    assert set(second) == {"LeafOutput", "Mid", "Two"}
    assert second["Mid"] == bundle["Mid"]


def test_responses_share_one_serialized_execution_metrics_definition() -> None:
    definitions = build_contract_bundle()["$defs"]

    # The pilot keeps its validation-mode diagnostic; responses use the
    # serialized one, through a single execution-metrics definition.
    assert "ExecutionStrategyDiagnosticPayloadOutput" in definitions
    assert not [name for name in definitions if name.endswith("OutputOutput")]
    assert "ExecutionMetricsPayloadOutput" not in definitions
    assert "ExplorePivotResultOutput" not in definitions
    metrics = {"$ref": "#/$defs/ExecutionMetricsPayload"}
    assert metrics in definitions["TrainStatusResponse"]["properties"]["execution_metrics"]["anyOf"]
    assert (
        metrics
        in definitions["ExplorePivotStatusResponse"]["properties"]["execution_metrics"]["anyOf"]
    )


@pytest.mark.meta
def test_frontend_contract_generators_are_direct_exact_pins() -> None:
    package = json.loads((REPO_ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))

    assert {
        name: package["devDependencies"].get(name)
        for name in ("ajv", "esbuild", "json-schema-to-typescript")
    } == {
        "ajv": "8.20.0",
        "esbuild": "0.25.12",
        "json-schema-to-typescript": "16.0.0",
    }


def test_check_mode_rejects_stale_output_without_rewriting_it(
    tmp_path: Path,
) -> None:
    stale = tmp_path / "api-contracts.schema.json"
    stale.write_text("{}\n", encoding="utf-8")

    assert main(["--check", "--output", str(stale)]) == 1
    assert stale.read_text(encoding="utf-8") == "{}\n"


def test_write_mode_creates_then_check_mode_accepts_exact_output(
    tmp_path: Path,
) -> None:
    output = tmp_path / "nested" / "api-contracts.schema.json"

    assert main(["--output", str(output)]) == 0
    assert output.read_text(encoding="utf-8") == render_contract_bundle()
    assert main(["--check", "--output", str(output)]) == 0
