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

import pytest
from fastapi.testclient import TestClient

from haute._json_shred._shred import shred_request
from haute._types import PipelineGraph
from haute.deploy._container import _generate_app_source
from haute.deploy._request_rows import request_rows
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


def _graph(sample: Path, *, age: bool = False) -> PipelineGraph:
    """Each quote answered with its premium, what arrived empty, and its items under it;
    with *age*, the quote's whole-number ``age`` read and answered as well. The request
    input's sample is named from the project root, where each target ships it."""
    tables = TABLES
    mapping = [
        _entry("priced", "quote_id", "$[:].quote_id"),
        *(_entry("priced", flag, f"$[:].{flag}") for flag in FLAGS),
        _entry("items", "quote_id", "$[:].quote_id"),
        _entry("items", "value", "$[:].items[:].value"),
    ]
    if age:
        quote_table = {
            **TABLES[0],
            "columns": [*TABLES[0]["columns"], _column("age", "$[:].age", "int")],
        }
        tables = [quote_table, *TABLES[1:]]
        mapping.append(_entry("priced", "age", "$[:].age"))
    return PipelineGraph.model_validate(
        {
            "nodes": [
                _node("request", "apiInput", {"path": sample.name, "tables": tables}),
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


def _manifest(graph: PipelineGraph) -> dict[str, Any]:
    """*graph*'s deploy manifest, as either target reads it."""
    import polars as pl

    return {
        "pruned_graph": graph.model_dump(mode="json"),
        "input_node_ids": ["request"],
        "output_node_id": "out",
        "request_rows": request_rows(graph, ["request"], "out", {}).to_manifest(),
        "artifacts": {},
        "output_fields": None,
        "polars_version": pl.__version__,
    }


def _load_app(root: Path, graph: PipelineGraph) -> Any:
    (root / "deploy_manifest.json").write_text(json.dumps(_manifest(graph)), encoding="utf-8")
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


def _served_model(sample: Path, graph: PipelineGraph) -> TestClient:
    """*graph*'s Databricks model as Model Serving runs it: saved from ``_model_code.py`` as
    a deploy logs it, its request input's *sample* beside its manifest in the model's
    project, loaded, and served by MLflow's own scoring server, which holds a request to the
    signature ``predict``'s type hints give before the model reads it."""
    import mlflow.pyfunc
    from mlflow.pyfunc import scoring_server

    from haute.deploy._mlflow import _MODEL_CODE_PATH

    build = sample.parent / "databricks_build"
    build.mkdir()
    manifest_path = build / "deploy_manifest.json"
    manifest_path.write_text(json.dumps(_manifest(graph)), encoding="utf-8")
    model_dir = sample.parent / "databricks_model"
    mlflow.pyfunc.save_model(
        path=str(model_dir),
        python_model=_MODEL_CODE_PATH,
        artifacts={"deploy_manifest": str(manifest_path), "request_sample": str(sample)},
        pip_requirements=[],
    )
    return TestClient(scoring_server.init(mlflow.pyfunc.load_model(str(model_dir))))


@pytest.fixture
def databricks(sample: Path) -> TestClient:
    """The home pipeline's Databricks model, served as Model Serving serves it."""
    return _served_model(sample, _graph(sample))


@pytest.mark.parametrize(
    "quote",
    [BOTH, BUILDINGS_ONLY, CONTENTS_ONLY, NO_POSTCODE],
    ids=["both sections", "buildings only", "contents only", "no postcode"],
)
def test_the_databricks_model_prices_a_quote_whatever_it_leaves_out(
    databricks: TestClient, quote: dict[str, Any]
) -> None:
    response = databricks.post("/invocations", json={"inputs": [quote]})

    assert response.status_code == 200, response.text
    assert response.json()["predictions"] == [ANSWERS[quote["quote_id"]]]


def test_a_databricks_batch_prices_each_quote_with_the_sections_it_gives(
    databricks: TestClient,
) -> None:
    """The quotes reach the model as they were sent, never as one pandas frame typed by the
    whole batch, which refused a batch where one quote left out a section another gave."""
    quotes = [BOTH, BUILDINGS_ONLY, CONTENTS_ONLY, NO_POSTCODE]

    response = databricks.post("/invocations", json={"inputs": quotes})

    assert response.status_code == 200, response.text
    assert response.json()["predictions"] == [ANSWERS[quote["quote_id"]] for quote in quotes]


def test_a_databricks_batch_reads_a_whole_number_one_quote_leaves_out_as_empty(
    sample: Path, haute_scratch: Path
) -> None:
    """A whole number one quote gives and another leaves out: the first is read as the whole
    number it is and the other's is empty, where a pandas frame made the column decimals and
    MLflow refused the batch."""
    aged = {**BOTH, "age": 40}
    sample.write_text(json.dumps([aged]), encoding="utf-8")
    model = _served_model(sample, _graph(sample, age=True))

    response = model.post("/invocations", json={"inputs": [aged, BUILDINGS_ONLY]})

    assert response.status_code == 200, response.text
    first, second = response.json()["predictions"]
    assert first == {**ANSWERS[1], "age": 40}
    assert type(first["age"]) is int
    # An empty value is left out of the answer, as the container leaves it out.
    assert second == ANSWERS[2]


@pytest.mark.parametrize("quotes", [[{}], [{}, {}]], ids=["one quote", "two quotes"])
def test_quotes_that_give_no_field_reach_the_databricks_model_as_quotes(
    databricks: TestClient, client: TestClient, quotes: list[dict[str, Any]]
) -> None:
    """Each quote that gives no field reaches the model as a quote, as it reaches the
    container, and is refused as the container refuses it, by its empty ``quote_id``, the key
    its items are nested under; a pandas frame of rows and no columns held no quotes, and the
    model answered none. MLflow answers a refusal with its own error, the model's exception in
    its stack trace."""
    from haute._output_assembler import OutputNestingKeyError

    container = client.post("/quote", json=quotes)
    assert container.status_code == 422, container.text
    assert container.json()["error_code"] == OutputNestingKeyError.code

    response = databricks.post("/invocations", json={"inputs": quotes})

    assert response.status_code == 400, response.text
    assert f"OutputNestingKeyError: {container.json()['message']}" in response.json()["stack_trace"]


def test_the_databricks_model_takes_its_quotes_as_inputs_never_as_a_table(
    databricks: TestClient,
) -> None:
    """``predict`` declares its quotes as a list, so MLflow builds no pandas frame from a
    request: one sent as ``dataframe_records`` is refused, naming ``inputs``."""
    response = databricks.post("/invocations", json={"dataframe_records": [BOTH]})

    assert response.status_code == 400, response.text
    assert "'inputs' key" in response.json()["message"]
