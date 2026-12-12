"""A value a quote leaves out reaches the pipeline empty (specs/deploy).

A Quote Input reads a request through its tables, and not every caller sends every
field: a home quote for buildings alone has no contents section. Nothing is refused for
being left out. A left-out value is a null in its column, a left-out one-to-one section
gives each of its columns a null, and a left-out many-row section gives its table no
rows for that quote; what to do with an empty value is the pipeline's choice. The
served app, its batch worker and the Databricks model read a request alike.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from haute._json_shred._shred import shred_request
from haute._types import PipelineGraph
from haute.deploy._container import _generate_app_source
from haute.deploy._request_rows import request_rows
from haute.deploy._scorer import QuoteRequest, score_graph
from tests._project import use_project


def _column(name: str, path: str, type_: str) -> dict[str, Any]:
    return {"name": name, "path": path, "type": type_, "status": "Confirmed", "selected": True}


#: A home quote: a postcode, a buildings section and a contents section, each one-to-one
#: with the quote, and the contents' specified items, many to a quote.
TABLES = [
    {
        "path": "$[:]",
        "label": "quote",
        "emit": True,
        "columns": [
            _column("quote_id", "$[:].quote_id", "int"),
            _column("postcode", "$[:].postcode", "str"),
            _column("buildings_sum", "$[:].buildings.sum_insured", "float"),
            _column("contents_sum", "$[:].contents.sum_insured", "float"),
        ],
    },
    {
        "path": "$[:].contents.items[:]",
        "label": "items",
        "emit": True,
        "columns": [
            _column("quote_id", "$[:].quote_id", "int"),
            _column("value", "$[:].contents.items[:].value", "float"),
        ],
    },
]

BOTH: dict[str, Any] = {
    "quote_id": 1,
    "postcode": "AB1",
    "buildings": {"sum_insured": 250000.0},
    "contents": {"sum_insured": 40000.0, "items": [{"value": 1500.0}, {"value": 900.0}]},
}
BUILDINGS_ONLY: dict[str, Any] = {
    "quote_id": 2,
    "postcode": "CD2",
    "buildings": {"sum_insured": 300000.0},
}
CONTENTS_ONLY: dict[str, Any] = {
    "quote_id": 3,
    "postcode": "EF3",
    "contents": {"sum_insured": 20000.0},
}
NO_POSTCODE: dict[str, Any] = {key: value for key, value in BOTH.items() if key != "postcode"} | {
    "quote_id": 4
}

#: The analyst's choice for an empty value, made in the pipeline: a section a quote does
#: not have adds nothing to its premium, and each empty value is reported as it arrived.
PRICED = (
    "df = quote.with_columns("
    "postcode_empty=pl.col('postcode').is_null(),"
    " buildings_empty=pl.col('buildings_sum').is_null(),"
    " contents_empty=pl.col('contents_sum').is_null(),"
    " premium=pl.col('buildings_sum').fill_null(0.0) * 0.001"
    " + pl.col('contents_sum').fill_null(0.0) * 0.002)"
)
FLAGS = ("postcode_empty", "buildings_empty", "contents_empty", "premium")


def _entry(port: str, column: str, path: str) -> dict[str, Any]:
    return {"source_port": port, "source_column": column, "output_path": path, "enabled": True}


def _node(node_id: str, node_type: str, config: dict[str, Any]) -> dict[str, Any]:
    return {"id": node_id, "data": {"label": node_id, "nodeType": node_type, "config": config}}


def _graph(sample: Path) -> PipelineGraph:
    """Each quote answered with its premium, what arrived empty, and its items under it."""
    mapping = [
        _entry("priced", "quote_id", "$[:].quote_id"),
        *(_entry("priced", flag, f"$[:].{flag}") for flag in FLAGS),
        _entry("items", "quote_id", "$[:].quote_id"),
        _entry("items", "value", "$[:].items[:].value"),
    ]
    return PipelineGraph.model_validate(
        {
            "nodes": [
                _node("request", "apiInput", {"path": str(sample), "tables": TABLES}),
                _node("priced", "polars", {"code": PRICED}),
                _node("out", "output", {"output_mapping": mapping}),
            ],
            "edges": [
                {"id": "q", "source": "request", "target": "priced", "sourceHandle": "quote"},
                {"id": "p", "source": "priced", "target": "out"},
                {"id": "i", "source": "request", "target": "out", "sourceHandle": "items"},
            ],
        }
    )


def _answer(quote_id: int, premium: float, *, items: list[float] = (), **empty: bool) -> dict:
    flags = {"postcode_empty": False, "buildings_empty": False, "contents_empty": False}
    answer: dict[str, Any] = {"quote_id": quote_id, **flags, **empty, "premium": premium}
    if items:
        # A quote with no items has no items table: a rendered answer leaves it out.
        answer["items"] = [{"value": value} for value in items]
    return answer


ANSWERS = {
    1: _answer(1, 330.0, items=[1500.0, 900.0]),
    2: _answer(2, 300.0, contents_empty=True),
    3: _answer(3, 40.0, buildings_empty=True),
    4: _answer(4, 330.0, items=[1500.0, 900.0], postcode_empty=True),
}


@pytest.fixture
def sample(haute_scratch: Path) -> Path:
    use_project(haute_scratch)
    path = haute_scratch / "request.json"
    path.write_text(json.dumps([BOTH]), encoding="utf-8")
    return path


def test_a_left_out_value_is_empty_in_the_tables_the_pipeline_receives() -> None:
    """The frames the request input hands the pipeline: a left-out column is a null, a
    left-out one-to-one section a null in each of its columns, and a left-out many-row
    section no rows of its table for that quote."""
    tables = shred_request(
        [BOTH, BUILDINGS_ONLY, CONTENTS_ONLY, NO_POSTCODE], {"path": "", "tables": TABLES}
    )

    assert tables["quote"].to_dicts() == [
        {"quote_id": 1, "postcode": "AB1", "buildings_sum": 250000.0, "contents_sum": 40000.0},
        {"quote_id": 2, "postcode": "CD2", "buildings_sum": 300000.0, "contents_sum": None},
        {"quote_id": 3, "postcode": "EF3", "buildings_sum": None, "contents_sum": 20000.0},
        {"quote_id": 4, "postcode": None, "buildings_sum": 250000.0, "contents_sum": 40000.0},
    ]
    # The quotes without a contents section, and the one whose contents list no items,
    # have no rows here; the others keep theirs.
    assert tables["items"].to_dicts() == [
        {"quote_id": 1, "value": 1500.0},
        {"quote_id": 1, "value": 900.0},
        {"quote_id": 4, "value": 1500.0},
        {"quote_id": 4, "value": 900.0},
    ]


def _load_app(root: Path, graph: PipelineGraph) -> Any:
    rows = request_rows(graph, ["request"], "out", {})
    manifest = {
        "pruned_graph": graph.model_dump(mode="json"),
        "input_node_ids": ["request"],
        "output_node_id": "out",
        "request_rows": rows.to_manifest(),
        "artifacts": {},
        "output_fields": None,
    }
    (root / "deploy_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    app_path = root / "app.py"
    app_path.write_text(_generate_app_source("home", 8080), encoding="utf-8")
    module_name = f"_haute_left_out_app_{root.name}"
    spec = importlib.util.spec_from_file_location(module_name, app_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
        return module
    finally:
        sys.modules.pop(module_name, None)


@pytest.fixture
def client(sample: Path, haute_scratch: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """The served app of the home pipeline, its batch worker run in this process."""
    module = _load_app(haute_scratch, _graph(sample))

    async def in_process(function, *args, config):  # type: ignore[no-untyped-def]
        del config
        return function(*args)

    monkeypatch.setattr(module, "run_isolated_worker_async", in_process)
    return TestClient(module.app)


@pytest.mark.parametrize(
    "quote",
    [BOTH, BUILDINGS_ONLY, CONTENTS_ONLY, NO_POSTCODE],
    ids=["both sections", "buildings only", "contents only", "no postcode"],
)
def test_the_served_app_prices_a_quote_whatever_it_leaves_out(
    client: TestClient, quote: dict[str, Any]
) -> None:
    """A quote with one section and not the other is priced, never refused: the section it
    leaves out arrives empty, and the pipeline's own rule prices it without."""
    response = client.post("/quote", json=quote)

    assert response.status_code == 200, response.text
    assert response.json()["rows"] == [ANSWERS[quote["quote_id"]]]


def test_a_batch_prices_each_quote_with_the_sections_it_gives(client: TestClient) -> None:
    quotes = [BOTH, BUILDINGS_ONLY, CONTENTS_ONLY, NO_POSTCODE]

    response = client.post("/quote", json=quotes)

    assert response.status_code == 200, response.text
    assert response.json()["rows"] == [ANSWERS[quote["quote_id"]] for quote in quotes]


def _signature(graph: PipelineGraph) -> Any:
    from haute.deploy._mlflow import _build_signature
    from haute.deploy._schema import infer_input_schema
    from tests._deploy_helpers import make_resolved_deploy

    return _build_signature(
        make_resolved_deploy(
            pruned_graph=graph,
            input_node_ids=["request"],
            input_schema=infer_input_schema(graph, "request"),
            output_schema={"premium": "Float64"},
        )
    )


def _databricks(graph: PipelineGraph, quotes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """*quotes* as the Databricks model prices them: one pandas frame, held to the logged
    signature by MLflow's own enforcement, then read as ``HauteModel.predict`` reads it."""
    from mlflow.models.utils import _enforce_schema

    from haute._output_assembler import render_output_document
    from haute.deploy._model_code import _request

    enforced = _enforce_schema(pd.DataFrame(quotes), _signature(graph).inputs)
    request = _request(enforced)
    assert isinstance(request, QuoteRequest)
    rows = request_rows(graph, ["request"], "out", {})
    answer = score_graph(
        graph=graph,
        input_df=request,
        input_node_ids=["request"],
        output_node_id="out",
        request_rows=rows,
    )
    return render_output_document(answer)


@pytest.mark.parametrize(
    "quote",
    [BOTH, BUILDINGS_ONLY, CONTENTS_ONLY, NO_POSTCODE],
    ids=["both sections", "buildings only", "contents only", "no postcode"],
)
def test_the_databricks_model_prices_a_quote_whatever_it_leaves_out(
    sample: Path, quote: dict[str, Any]
) -> None:
    """The logged signature requires no column of a Quote Input, so MLflow passes a quote
    that leaves one out, and it is answered as the container answers it."""
    assert _databricks(_graph(sample), [quote]) == [ANSWERS[quote["quote_id"]]]


@pytest.mark.parametrize("quotes", [[{}], [{}, {}]], ids=["one quote", "two quotes"])
def test_quotes_that_give_no_field_reach_a_databricks_model_as_no_quotes(
    sample: Path, client: TestClient, quotes: list[dict[str, Any]]
) -> None:
    """The limit the Requests page states for Databricks (Codex review R1-4): a request
    whose every quote gives no field is a frame of rows and no columns, which MLflow's own
    enforcement of the signature turns into no rows before ``predict`` runs, so the model
    answers no quotes; the container reads each quote, here refusing its empty
    ``quote_id``, the key its items are nested under. The signature requires no column of a
    Quote Input (Ralph, 2026-12-10), so nothing in the model can tell these quotes apart from
    none."""
    from haute._output_assembler import OutputNestingKeyError

    response = client.post("/quote", json=quotes)
    assert response.status_code == 422, response.text
    assert response.json()["error_code"] == OutputNestingKeyError.code

    assert _databricks(_graph(sample), quotes) == []


def test_the_databricks_model_reads_a_value_one_quote_of_several_leaves_out_as_empty(
    sample: Path,
) -> None:
    """MLflow hands ``predict`` one pandas frame for the whole request, where a value one
    quote leaves out and another gives is a missing value (``NaN``): it reaches the
    pipeline empty, as it does in a request of that quote alone."""
    assert _databricks(_graph(sample), [BOTH, NO_POSTCODE]) == [ANSWERS[1], ANSWERS[4]]


@pytest.mark.parametrize(
    ("quotes", "refusal"),
    [
        ([BOTH, BUILDINGS_ONLY], "Expected data to be a dict, got float"),
        (
            [{**BOTH, "age": 40}, BOTH],
            "Can not safely convert float64 to int64",
        ),
    ],
    ids=["a section", "a whole number"],
)
def test_mlflow_refuses_a_batch_where_one_quote_leaves_out_what_its_frame_cannot_hold(
    sample: Path, quotes: list[dict[str, Any]], refusal: str
) -> None:
    """The limit the docs state for Databricks: in one request of several quotes, a
    section or a whole-number column that one quote leaves out and another gives has no
    missing value a pandas frame can hold in its type, so MLflow's enforcement refuses
    the request before ``predict`` runs. Sent one quote per request, each is priced."""
    from mlflow.exceptions import MlflowException

    graph = _graph(sample)
    if "age" in quotes[0]:
        tables = [
            {**TABLES[0], "columns": [*TABLES[0]["columns"], _column("age", "$[:].age", "int")]},
            TABLES[1],
        ]
        sample.write_text(json.dumps([quotes[0]]), encoding="utf-8")
        graph = PipelineGraph.model_validate(
            {
                **graph.model_dump(mode="json"),
                "nodes": [
                    _node("request", "apiInput", {"path": str(sample), "tables": tables}),
                    *(n.model_dump(mode="json") for n in graph.nodes if n.id != "request"),
                ],
            }
        )

    with pytest.raises(MlflowException, match=refusal):
        _databricks(graph, quotes)
