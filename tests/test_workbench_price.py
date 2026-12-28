"""Preview's pricing of the sample (specs/workbench, ``POST /api/workbench/price``): a new
quote and an MTA priced and charged on the pipeline open in the editor as the underwriter app
prices them, a cancellation charged with none, and what is said of a sample or a pipeline that
cannot be priced. The sums are
``tests/test_workbench_charge.py``'s and the requests ``tests/test_workbench_change.py``'s."""

from __future__ import annotations

import copy
import errno
import threading
from collections.abc import Iterator
from itertools import pairwise
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import polars as pl
import pytest
from fastapi.testclient import TestClient

from haute import _model_scorer
from haute._execution_context import ExecutionMemoryLimitExceededError
from haute._node_snapshots import NodeSnapshotStore
from haute._polars_utils import streaming_collect
from haute._project_context import current_project
from haute._types import GraphEdge, GraphNode, NodeData, NodeType, PipelineGraph
from haute._workbench_app import resolve_release
from haute._workbench_form import CHARGE_KEY, FormSpec
from haute._workbench_output import WorkbenchOutputError
from haute._workbench_test_quotes import effective_request, price_request
from haute.execution import execute_lazy_graph
from haute.routes import workbench_price
from tests._project import project_app, use_project
from tests._workbench_helpers import (
    form_table,
    on_sheets,
    tables_form,
    with_amounts,
    with_details,
    workbench_project,
)
from tests.test_run_parity import _model_file
from tests.test_workbench_output import _write

#: A vessel's owner by what the fleet is worth, and its voyages, a premium for each.
TABLES = [
    form_table("fleet", ("port", "str"), ("worth", "int"), outputs=[("factor", "int")]),
    form_table("voyages", ("days", "int"), outputs=[("voyage_premium", "float")], many=True),
]
YEAR = {"inception_date": "2026-01-01", "expiry_date": "2026-12-31"}
FLEET = [{"port": "Leith", "worth": "1,000"}]
NEW = {"quote_details": [YEAR], "fleet": FLEET, "voyages": [{"days": "10"}, {}, {"days": "30"}]}
#: What the pipeline charges for a fleet: 1.2 of what it is worth, a tenth dearer from July.
AMOUNTS = (
    "df = fleet_input.join(transaction_details_input, on=['quote_reference', 'quote_option'], "
    "how='left', validate='1:1').select("
    "full_term_premium=pl.col('worth') * 1.2 * "
    "pl.when(pl.col('rating_date') >= pl.date(2026, 7, 1)).then(1.1).otherwise(1.0), "
    "fee=pl.lit(25.0))"
)
#: In place of a tenth dearer, no rates from July.
LATE = ".then(pl.lit('dear')).otherwise(pl.lit('1')).cast(pl.Float64)"
#: A factor past what a browser's number holds, and a premium for each voyage of under 20 days.
FACTOR = "df = fleet_input.select(factor=pl.lit(2**53 + 1))"
VOYAGES = (
    "df = voyages_input.select('quote_reference', 'quote_option', 'row_number', "
    "voyage_premium=pl.when(pl.col('days') < 20).then(pl.col('days') * 2.0))"
)


def _node(nid: str, node_type: NodeType, config: dict[str, Any] | None = None) -> GraphNode:
    return GraphNode(id=nid, data=NodeData(label=nid, nodeType=node_type, config=config or {}))


def pipeline(
    *, amounts: str = AMOUNTS, factor: str = FACTOR, voyages: str = VOYAGES
) -> PipelineGraph:
    """The pipeline as the editor holds it: its workbench nodes without the form's tables."""
    graph = PipelineGraph(
        nodes=[
            _node("workbench_input", NodeType.WORKBENCH_INPUT),
            _node("factor", NodeType.POLARS, {"code": factor}),
            _node("priced_voyages", NodeType.POLARS, {"code": voyages}),
            _node("workbench_output", NodeType.WORKBENCH_OUTPUT, {"tables": []}),
        ],
        edges=[
            GraphEdge(
                id="e1", source="workbench_input", target="factor", sourceHandle="fleet_input"
            ),
            GraphEdge(
                id="e2",
                source="workbench_input",
                target="priced_voyages",
                sourceHandle="voyages_input",
            ),
            GraphEdge(
                id="e3", source="factor", target="workbench_output", targetHandle="fleet_output"
            ),
            GraphEdge(
                id="e4",
                source="priced_voyages",
                target="workbench_output",
                targetHandle="voyages_output",
            ),
        ],
    )
    return with_amounts(
        graph, "workbench_input", "fleet_input", "transaction_details_input", code=amounts
    )


@pytest.fixture
def project(tmp_path: Path) -> Iterator[Path]:
    original = current_project().root
    use_project(tmp_path)
    _write(pipeline(), tmp_path, "main")
    workbench_project(tmp_path, TABLES)
    yield tmp_path
    use_project(original)


def _price(
    form: FormSpec,
    graph: PipelineGraph | None = None,
    client: TestClient | None = None,
    **body: Any,
) -> Any:
    held = (graph or pipeline()).model_dump(mode="json")
    for node in held["nodes"]:
        node["data"]["config"].pop("tables", None)
    sent = {"graph": held, "form": form.model_dump(mode="json", by_alias=True), **body}
    return (client or TestClient(project_app())).post("/api/workbench/price", json=sent)


def _priced(form: FormSpec, graph: PipelineGraph | None = None, **body: Any) -> dict[str, Any]:
    answer = _price(form, graph, **body)
    assert answer.status_code == 200, answer.text
    body: dict[str, Any] = answer.json()
    return body


def _line(answer: dict[str, Any], field: str) -> dict[str, Any]:
    line: dict[str, Any] = answer["charge"][field]
    return line


#: The policy bound for 1,200 and its fee, as Preview makes a change of the new quote.
BOUND = {
    "inputs": {
        "quote_details": {**YEAR, "is_renewal": False},
        "transaction_details": {"transaction_type": "quote", "rating_date": "2026-01-01"},
        "fleet": {"port": "Leith", "worth": 1000},
        "voyages": [{"row_number": 1, "days": 10}, {"row_number": 3, "days": 30}],
    },
    "charges": [
        {
            "option": 1,
            "from": "2026-01-01",
            "full_term_before": None,
            "full_term_after": 1200.0,
            "premium_charged": 1200.0,
            "fee_charged": 25.0,
        }
    ],
}


def _changed(
    kind: str = "mta",
    previous: dict[str, Any] = BOUND,
    fleet: list[dict[str, Any]] | None = None,
    **typed: Any,
) -> FormSpec:
    """The sample made an MTA or a cancellation from 8 August with *typed* of it, an MTA worth
    twice as much."""
    entry = {"transaction_type": kind, "effective_date": "2026-08-08"}
    if kind == "mta":
        entry["rates_basis"] = "Inception"
        fleet = fleet or [{"port": "Leith", "worth": "2,000"}]
    sample = {**NEW, "transaction_details": [{**entry, **typed}], "fleet": fleet or FLEET}
    return tables_form(TABLES, sample, previous=previous)


@pytest.mark.usefixtures("project")
def test_a_new_quote_is_priced_whole_and_charged_what_it_is_priced_at() -> None:
    answer = _priced(tables_form(TABLES, NEW))

    assert answer["error"] is None
    assert answer["sample"]["fleet"] == {"port": "Leith", "worth": 1000}
    assert answer["sample"]["transaction_details"]["rating_date"] == "2026-01-01"
    stand_in = {"quote_reference": "12345", "quote_option": 1}
    assert answer["tables"]["fleet"] == [{**stand_in, "factor": str(2**53 + 1)}]
    # A row the pipeline gave nothing for is left out, as a deployed pipeline's answer is.
    assert answer["tables"]["voyages"] == [{**stand_in, "row_number": 1, "voyage_premium": 20.0}]
    # It was priced all the same, as the checks of it are made by.
    assert answer["row_numbers"] == {"voyages": [1, 3]}
    assert answer["tables"]["transaction_details"] == [
        {**stand_in, "full_term_premium": 1200.0, "fee": 25.0}
    ]
    assert (answer["charge"]["kind"], answer["charge"]["total"]) == ("quote", 1225.0)


@pytest.mark.usefixtures("project")
def test_an_mta_is_charged_for_what_it_changes_and_compared_on_the_other_rates() -> None:
    answer = _priced(_changed(fee="10"))

    # What its sheets send, whose rows are theirs, and what it was priced holding, with the version.
    assert answer["priced"] == {**answer["sample"], "haute_previous": BOUND}
    # 146 of 365 days left: 2,400 less 1,200 on both days' rates, and a tenth more on its own.
    premium = _line(answer, "premium")
    assert (premium["before"], premium["after"], premium["charged"]) == (1200.0, 2400.0, 480.0)
    assert (answer["charge"]["total"], answer["charge"]["days_left"]) == (490.0, 146)
    assert answer["charge"]["other"] == {
        "rates_basis": "Effective date",
        "total": 538.0,
        "why": None,
    }
    assert [each["column"] for each in answer["charge"]["changed"]] == ["worth"]
    # The tables are the MTA's own, for the full term.
    assert answer["tables"]["transaction_details"][0]["full_term_premium"] == 2400.0


@pytest.mark.usefixtures("project")
def test_the_total_on_the_other_rates_is_what_choosing_them_charges_whatever_they_show() -> None:
    """The port, which the policy is priced on, shows at inception's rates alone, and stays on the
    policy at the MTA's own; a loading of the MTA shows, and counts, at those alone."""
    at_inception = {"table": "transaction_details", "column": "rating_date", "op": "below"}
    at_its_day = {"table": "transaction_details", "column": "rates_basis", "op": "equals"}
    amounts = AMOUNTS.replace(
        "* 1.2",
        "* pl.when(pl.col('port') == 'Leith').then(1.2).otherwise(9.0) "
        "* (1 + pl.col('loading').fill_null(0))",
    )

    def charged(rates: str) -> dict[str, Any]:
        form = on_sheets(
            with_details(
                _changed(rates_basis=rates, loading="0.5"), {"name": "loading", "type": "float"}
            ),
            ("fleet", ["worth"], None),
            ("fleet", ["port"], {**at_inception, "values": ["2026-07-01"]}),
            ("voyages", ["days"], None),
            ("transaction_details", ["effective_date", "rates_basis", "rating_date"], None),
            ("transaction_details", ["loading"], {**at_its_day, "values": ["Effective date"]}),
        )
        charge: dict[str, Any] = _priced(form, pipeline(amounts=amounts))["charge"]
        return charge

    inceptions, days = charged("Inception"), charged("Effective date")

    # 1,200 more for a full term with 146 of its 365 days left; a tenth more from July, loaded.
    assert (inceptions["total"], days["total"]) == (480.0, 792.0)
    for asked, chosen in ((inceptions, days), (days, inceptions)):
        assert asked["other"] == {
            "rates_basis": chosen["rates_basis"],
            "total": chosen["total"],
            "why": None,
        }


@pytest.mark.usefixtures("project")
def test_the_two_prices_are_rounded_before_they_are_compared() -> None:
    """100.004 and 100.006 are 100.00 and 100.01, a penny apart, as they show and are kept."""
    amounts = (
        "df = fleet_input.select(full_term_premium=pl.when(pl.col('worth') > 1000).then(100.006)"
        ".otherwise(100.004), fee=pl.lit(0.0))"
    )

    answer = _priced(_changed(effective_date=YEAR["inception_date"]), pipeline(amounts=amounts))

    premium = _line(answer, "premium")
    assert (premium["before"], premium["after"], premium["charged"]) == (100.0, 100.01, 0.01)
    assert answer["tables"]["transaction_details"][0]["full_term_premium"] == 100.01


@pytest.mark.usefixtures("project")
def test_a_cancellation_refunds_what_is_unused_whatever_the_pipeline_is() -> None:
    broken = PipelineGraph(nodes=[_node("nothing", NodeType.POLARS, {"code": "df = ("})], edges=[])

    answer = _priced(_changed("cancellation"), broken)

    assert (answer["tables"], answer["error"]) == ({}, None)
    assert answer["charge"]["total"] == -480.0
    assert _line(answer, "fee")["charged"] == 0.0


def _numbered_since(voyage: str) -> FormSpec:
    """A cancellation of a policy with one voyage, kept under *voyage* when its index was typed in
    text, and numbered since."""
    tables = copy.deepcopy(TABLES)
    tables[1]["inputs"][0]["type"] = "str"
    previous = copy.deepcopy(BOUND)
    previous["inputs"]["voyages"] = [{"row_number": voyage, "days": 10}]
    form = _changed("cancellation", previous).model_dump(mode="json", by_alias=True)
    return tables_form(tables, form["sample"], previous=form["previous"])


@pytest.mark.usefixtures("project")
def test_a_policy_kept_before_its_rows_were_numbered_is_cancelled_as_the_app_cancels_it() -> None:
    answer = _priced(_numbered_since("Leith to Oslo"))

    assert answer["charge"]["total"] == -480.0
    assert answer["cells"]["voyages"] == [{"days": "10"}]

    # Numbered further apart than a sheet takes, it is not opened there, so nor is it here.
    refused = _price(_numbered_since("10002"))
    assert (refused.status_code, refused.json()["detail"]) == (
        422,
        "voyages.row_number would create 10,001 empty rows in its numbered grid (limit 10,000). "
        "Remove empty rows or use a Typed index.",
    )


@pytest.mark.usefixtures("project")
def test_old_details_and_other_rates_that_cannot_be_priced_say_why_beside_the_price() -> None:
    late = AMOUNTS.replace(".then(1.1).otherwise(1.0)", LATE)

    answer = _priced(_changed(), pipeline(amounts=late))

    assert (answer["error"], answer["charge"]["total"]) == (None, 480.0)
    other = answer["charge"]["other"]
    assert other["total"] is None and "dear" in other["why"]

    small = "pl.when(pl.col('worth') == 1000).then(pl.lit('small')).otherwise(pl.lit('1.2'))"
    unpriced = AMOUNTS.replace("* 1.2", f"* {small}.cast(pl.Float64)")
    answer = _priced(_changed(), pipeline(amounts=unpriced))
    assert answer["tables"]["transaction_details"][0]["full_term_premium"] == 2400.0
    premium = _line(answer, "premium")
    assert premium["charged"] is None and "small" in premium["why"]
    assert answer["charge"]["total"] is None


@pytest.mark.usefixtures("project")
def test_a_pipeline_that_cannot_price_the_sample_says_why_and_answers_nothing_else() -> None:
    failed = _priced(
        tables_form(TABLES, NEW), pipeline(factor="df = fleet_input.select(factor=pl.col('gone'))")
    )
    # A row of a many-row table's answer that is of no row typed.
    misfit = _priced(
        tables_form(TABLES, NEW),
        pipeline(voyages=VOYAGES.replace("'row_number'", "row_number=pl.col('row_number') + 5")),
    )

    # A table longer than any quote's.
    cut = _priced(
        tables_form(TABLES, NEW),
        pipeline(
            voyages="df = pl.LazyFrame({'row_number': range(10_001)}).with_columns("
            "quote_reference=pl.lit('12345'), quote_option=pl.lit(1), voyage_premium=pl.lit(1.0))"
        ),
    )

    for answer in (failed, misfit, cut):
        assert (answer["sample"], answer["priced"], answer["cells"]) == ({}, {}, {})
        assert (answer["tables"], answer["charge"]) == ({}, None)
    assert "gone" in failed["error"]
    assert "voyages" in misfit["error"]
    assert "voyages_output answers more than the 10,000 rows Preview shows" in cut["error"]


def _steps(*steps: GraphNode) -> PipelineGraph:
    """The pipeline with the fleet's factor worked out in *steps*, one after another."""
    held = pipeline()
    return held.model_copy(
        update={
            "nodes": [*(node for node in held.nodes if node.id != "factor"), *steps],
            "edges": [
                *(edge for edge in held.edges if edge.target != "factor"),
                GraphEdge(
                    id="s0",
                    source="workbench_input",
                    target=steps[0].id,
                    sourceHandle="fleet_input",
                ),
                *(
                    GraphEdge(id=f"s{place}", source=one.id, target=next_.id)
                    for place, (one, next_) in enumerate(pairwise(steps), 1)
                ),
            ],
        }
    )


def _scored(model: dict[str, Any]) -> PipelineGraph:
    """The pipeline with the fleet's factor scored by *model*, on what the fleet is worth."""
    keys = "'quote_reference', 'quote_option'"
    return _steps(
        _node(
            "aged",
            NodeType.POLARS,
            {"code": f"df = fleet_input.select({keys}, age=pl.col('worth') // 25)"},
        ),
        _node("scored", NodeType.MODEL_SCORE, model),
        _node(
            "factor",
            NodeType.POLARS,
            {"code": f"df = scored.select({keys}, factor=(pl.col('dear') * 100).cast(pl.Int64))"},
        ),
    )


@pytest.mark.usefixtures("project")
@pytest.mark.parametrize(
    ("factor", "why"),
    [
        # Refused when the step's columns are read, and only when its rows are.
        ("df = fleet_input.select(factor=pl.col('gone'))", 'Column "gone" does not exist.'),
        ("df = fleet_input.select(factor=pl.col('port').cast(pl.Int64))", "Leith"),
        ("df = fleet_input.select(factor=pl.lit(1 / 0))", "division by zero"),
    ],
)
def test_what_a_price_fails_on_is_said_with_the_step_it_is_in(factor: str, why: str) -> None:
    graph = _steps(
        _node("typed", NodeType.POLARS, {"code": factor}),
        _node("loaded", NodeType.POLARS, {"code": "df = typed.with_columns(load=pl.lit(1))"}),
        _node("factor", NodeType.POLARS, {"code": "df = loaded.select('factor')"}),
    )

    answer = _priced(tables_form(TABLES, NEW), graph)

    assert answer["tables"] == {}
    assert "typed: " in answer["error"] and why in answer["error"]


@pytest.mark.in_process
@pytest.mark.usefixtures("project")
@pytest.mark.parametrize(
    ("step", "late", "said"),
    [
        (
            "priced_voyages",
            "voyage_premium=('no ' + pl.col('quote_reference')).cast(pl.Float64)",
            "priced_voyages: conversion from `str` to `f64`",
        ),
        # After the one that fails of something else, so a step at a time it never runs.
        (
            "factor",
            "factor=('no ' + pl.col('quote_reference')).cast(pl.Int64)",
            "conversion from `str` to `i64`",
        ),
    ],
    ids=["beside", "after"],
)
def test_what_a_price_fails_on_is_never_said_to_be_a_step_that_failed_of_something_else(
    step: str, late: str, said: str
) -> None:
    """A step at a time, every column of each is worked out, among them one no price needs."""
    unread = "df = fleet_input.with_columns(unread=pl.col('port').cast(pl.Int64))"
    graph = _steps(
        _node("typed", NodeType.POLARS, {"code": unread}),
        _node(
            "factor",
            NodeType.POLARS,
            {"code": "df = typed.select('quote_reference', 'quote_option', factor=pl.lit(5))"},
        ),
    )
    form = tables_form(TABLES, NEW)
    assert _priced(form, graph)["error"] is None

    [fails] = [node for node in graph.nodes if node.id == step]
    fails.data.config["code"] += f"\ndf = df.with_columns({late})"

    answer = _priced(form, graph)

    assert answer["error"].startswith(said) and "12345" in answer["error"]


@pytest.mark.in_process
@pytest.mark.usefixtures("project")
def test_an_answer_is_read_no_further_than_what_preview_shows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    read: list[int] = []

    def counted(plan: pl.LazyFrame, **options: Any) -> pl.DataFrame:
        rows = streaming_collect(plan, **options)
        read.append(rows.height)
        return rows

    monkeypatch.setattr(workbench_price, "streaming_collect", counted)
    answer = _priced(
        tables_form(TABLES, NEW),
        pipeline(
            voyages="df = pl.LazyFrame({'row_number': range(50_000)}).with_columns("
            "quote_reference=pl.lit('12345'), quote_option=pl.lit(1), voyage_premium=pl.lit(1.0))"
        ),
    )

    assert "answers more than the 10,000 rows" in answer["error"]
    assert max(read) == 10_001


def _wrapping(outer: Exception, inner: Exception) -> Exception:
    """*outer* as raised from *inner*."""
    outer.__cause__ = inner
    return outer


@pytest.mark.in_process
@pytest.mark.usefixtures("project")
@pytest.mark.parametrize(
    "failure",
    [
        MemoryError("bad allocation"),
        ExecutionMemoryLimitExceededError("price", rss_bytes=2, limit_bytes=1),
        OSError(errno.ENOMEM, "Cannot allocate memory"),
        pl.exceptions.ComputeError("Cannot allocate memory (os error 12)"),
        _wrapping(WorkbenchOutputError("The answer could not be read"), MemoryError("bad")),
        _wrapping(ValueError("The model could not be read"), OSError(errno.ENOMEM, "refused")),
    ],
    ids=["native", "sampled", "the-machine's", "polars", "wrapped", "wrapped-the-machine's"],
)
def test_a_price_past_its_memory_is_no_steps_failure_and_runs_nothing_again(
    monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    def past(*_args: Any, **_options: Any) -> None:
        raise failure

    again = Mock()
    monkeypatch.setattr(workbench_price, "execute_lazy_graph", past)
    monkeypatch.setattr(workbench_price, "execute_graph", again)

    refused = _price(tables_form(TABLES, NEW))

    assert refused.status_code == 507, refused.text
    again.assert_not_called()


@pytest.mark.in_process
@pytest.mark.usefixtures("project")
@pytest.mark.parametrize("wrapped", [False, True])
def test_an_mta_refused_memory_prices_nothing_more_and_its_own_price_outlasts_the_comparison(
    monkeypatch: pytest.MonkeyPatch, wrapped: bool
) -> None:
    """Priced itself, then the policy it changes, then both on the other rates: refused memory for
    the second it has no price, and for either of the others only what they compare has none."""
    refused: Exception = MemoryError("bad allocation")
    if wrapped:
        refused = _wrapping(WorkbenchOutputError("The answer could not be read"), refused)

    def refusing(number: int) -> tuple[list[int], Any]:
        asked: list[int] = []

        def priced(*args: Any, **options: Any) -> Any:
            asked.append(len(asked) + 1)
            if asked[-1] == number:
                raise refused
            return execute_lazy_graph(*args, **options)

        monkeypatch.setattr(workbench_price, "execute_lazy_graph", priced)
        return asked, _price(_changed())

    asked, answer = refusing(2)
    assert (answer.status_code, asked) == (507, [1, 2]), answer.text
    for number in (3, 4):
        asked, answer = refusing(number)
        assert (answer.status_code, asked[-1]) == (200, number), answer.text
        charge = answer.json()["charge"]
        assert (charge["total"], charge["other"]["total"]) == (480.0, None)
        assert "memory" in charge["other"]["why"]


def test_a_price_is_the_apps_own_whole_and_nothing_it_leaves_out(project: Path) -> None:
    tables = [
        form_table(
            "fleet",
            ("port", "str"),
            ("worth", "int"),
            outputs=[("factor", "int"), ("load", "float")],
        ),
        TABLES[1],
    ]
    # A number that is not finite, and of the voyages one with a premium, one with none and one
    # whose premium is not finite either.
    graph = pipeline(
        factor="df = fleet_input.select('quote_reference', 'quote_option', "
        "factor=pl.col('worth') // 7, load=pl.lit(1.0) / 0)",
        voyages=VOYAGES.replace(
            "pl.col('days') * 2.0)",
            "pl.col('days') * 2.0).when(pl.col('days') == 30).then(pl.lit(1.0) / 0)",
        ),
    )
    _write(graph, project, "main")
    form = workbench_project(project, tables, NEW)
    release = resolve_release(project)
    try:
        app = price_request(release, effective_request(form))
    finally:
        release.close()

    answer = _priced(form, graph)

    app.pop(CHARGE_KEY)
    assert answer["tables"] == app
    identity = {"quote_reference": "12345", "quote_option": 1}
    assert app["fleet"] == [{**identity, "factor": 142}]
    assert [row["row_number"] for row in app["voyages"]] == [1]


@pytest.mark.in_process
def test_a_price_is_one_quotes_in_memory_whatever_the_projects_previews_do(
    project: Path, pipeline_settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    pipeline_settings(in_memory=False)
    kept: list[bool] = []

    def recorded(*args: Any, **options: Any) -> Any:
        kept.append(options["execution_context"].in_memory)
        return execute_lazy_graph(*args, **options)

    monkeypatch.setattr(workbench_price, "execute_lazy_graph", recorded)

    # An MTA: itself and what it changes, then both on the other rates.
    assert _priced(_changed())["charge"]["total"] == 480.0

    assert kept == [True] * 4
    # Nothing of it is a snapshot for a canvas preview to read.
    assert not list(NodeSnapshotStore(project).root.rglob("*.parquet"))


@pytest.mark.in_process
def test_a_model_scores_the_sample_as_the_app_does_whichever_source_is_chosen(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A source other than live scores a whole dataset a batch at a time, through files."""
    batches = Mock()
    monkeypatch.setattr(_model_scorer, "_score_batched_standalone", batches)
    form = workbench_project(project, TABLES, NEW)
    graph = _scored(
        {
            "source_type": "file",
            "model_path": _model_file(project),
            "task": "regression",
            "output_column": "dear",
        }
    )
    _write(graph, project, "main")
    release = resolve_release(project)
    try:
        app = price_request(release, effective_request(form))
    finally:
        release.close()

    answer = _priced(form, graph, source="training")

    assert answer["error"] is None, answer["error"]
    assert answer["tables"]["fleet"] == app["fleet"]
    assert app["fleet"][0]["factor"] > 0
    batches.assert_not_called()


@pytest.mark.usefixtures("project")
def test_a_model_that_is_not_there_says_so() -> None:
    gone = {"source_type": "run", "run_id": "r", "artifact_path": "model.cbm", "task": "regression"}

    answer = _priced(tables_form(TABLES, NEW), _scored(gone))

    assert (answer["tables"], answer["charge"]) == ({}, None)
    assert "Run 'r' not found" in answer["error"]


@pytest.mark.usefixtures("project")
@pytest.mark.parametrize(
    ("graph", "refusal"),
    [
        ([], "The pipeline has no Workbench Output"),
        ([("workbench_output", NodeType.WORKBENCH_OUTPUT)], "The pipeline has no Workbench Input"),
        (
            [
                ("workbench_output", NodeType.WORKBENCH_OUTPUT),
                ("workbench_input", NodeType.API_INPUT),
            ],
            "The pipeline reads its quotes from a Quote Input",
        ),
    ],
)
def test_a_pipeline_the_sheets_do_not_reach_is_refused_saying_what_to_add(
    graph: list[tuple[str, NodeType]], refusal: str
) -> None:
    held = PipelineGraph(nodes=[_node(*each) for each in graph], edges=[])

    refused = _price(tables_form(TABLES, NEW), held)

    assert refused.status_code == 422, refused.text
    assert refusal in refused.text


@pytest.mark.usefixtures("project")
def test_a_blank_sample_is_refused() -> None:
    blank = _price(tables_form(TABLES, {}))

    assert blank.status_code == 422 and "Type the quote first" in blank.text


@pytest.mark.usefixtures("project")
def test_a_whole_number_of_the_version_a_browser_would_round_is_priced_as_itself() -> None:
    held = copy.deepcopy(BOUND)
    held["inputs"]["fleet"]["worth"] = str(2**53 + 1)
    by_a_unit = AMOUNTS.replace(
        "pl.col('worth') * 1.2", f"(pl.col('worth') - {2**53}).cast(pl.Float64)"
    )

    answer = _priced(
        _changed(previous=held, fleet=[{"port": "Leith", "worth": str(2**53 + 6)}]),
        pipeline(amounts=by_a_unit),
    )

    premium = _line(answer, "premium")
    assert (premium["before"], premium["after"], premium["charged"]) == (1.0, 6.0, 2.0)


@pytest.mark.in_process
@pytest.mark.usefixtures("project")
def test_a_comparison_that_takes_too_long_leaves_the_price_and_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    let_go = threading.Event()

    def hangs(*_args: Any) -> None:
        let_go.wait(60)

    monkeypatch.setattr(workbench_price, "_compare", hangs)
    monkeypatch.setattr(workbench_price, "_pipeline_time_limit", lambda: 4.0)
    # Entered, so that an answer waits for none of the work left running.
    with TestClient(project_app()) as client:
        try:
            answered = _price(_changed(), client=client)
        finally:
            let_go.set()

    assert answered.status_code == 200, answered.text
    answer = answered.json()
    assert answer["charge"]["total"] == 480.0
    assert answer["charge"]["other"] == {
        "rates_basis": "Effective date",
        "total": None,
        "why": "it took too long",
    }
