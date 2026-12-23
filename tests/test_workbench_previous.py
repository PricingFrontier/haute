"""The version of the policy an MTA or a cancellation is priced from (specs/workbench, The
previous version): the ports a Workbench Input's Previous version setting gives, what a
request gives for them under ``haute_previous``, and the sample's, held in the form, its
folder, its test quotes and the editor's requests."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from polars.testing import assert_frame_equal

from haute import _workbench_test_quotes as test_quotes
from haute._config_validation import validate_node_config
from haute._json_safe import carried_whole, to_json_safe
from haute._project_context import current_project
from haute._types import GraphEdge, GraphNode, NodeData, NodeType, PipelineGraph
from haute._workbench_amounts import AMOUNTS_NAME
from haute._workbench_app import resolve_release
from haute._workbench_folder import folder_files, form_from_files
from haute._workbench_form import (
    FormSpec,
    WorkbenchFormError,
    form_revision,
    render_form,
    without_sample,
)
from haute._workbench_input import (
    WorkbenchInputError,
    null_quote,
    read_quote,
    with_stand_in,
    workbench_input_tables,
    workbench_table_frames,
)
from haute._workbench_nodes import given_config
from haute._workbench_tables import (
    WorkbenchTable,
    WorkbenchTablesError,
    parse_workbench_tables,
    port_tables,
    previewed_quote,
    request_schema,
    sample_quote,
    unplaced_problem,
    version_as_held,
    workbench_tables,
)
from haute.deploy._config import DeployConfig, resolve_config
from haute.deploy._utils import shipped_graph
from haute.errors import DeployError
from haute.routes._error_handlers import install_failure_answers
from haute.routes.workbench import router
from tests._preview_targets import node_target
from tests._project import project_app, use_project
from tests._workbench_helpers import form_table, tables_form, workbench_project
from tests.test_workbench_output import _write

FIXTURES = Path(__file__).resolve().parents[1] / "frontend/src/utils/__tests__/fixtures"
#: Preview's sample as priced, and made an MTA by the browser; and another made a cancellation.
PREVIEWED = FIXTURES / "policyChange.json"
CANCELLED = FIXTURES / "policyCancelled.json"
#: A policy with a limit and a list of items, a premium for the policy and one for each item.
TABLES = [
    form_table("policy", ("state", "str"), ("limit", "int")),
    form_table("items", ("value", "float"), outputs=[("item_premium", "float")], many=True),
    form_table("pricing", outputs=[("premium", "float"), ("factor", "int")]),
]
#: The version the change is made from, as the quote store keeps it: item 2 was given no
#: premium, and the policy's factor is past what a browser's number holds.
PREVIOUS: dict[str, Any] = {
    "inputs": {
        "quote_details": {
            "inception_date": "2026-01-01",
            "expiry_date": "2026-12-31",
            "insured_name": "Acme",
        },
        "policy": {"state": "NY", "limit": 1000},
        "items": [{"row_number": 1, "value": 10.0}, {"row_number": 2, "value": 30.0}],
    },
    "outputs": {
        "pricing": {"premium": 100.0, "factor": 2**60 + 1},
        "items": [
            {"row_number": 1, "item_premium": 20.0},
            {"row_number": 2, "item_premium": None},
        ],
    },
}
#: The change, as the sheets hold it and as a request does.
SAMPLE = {
    "quote_details": [
        {
            "transaction_type": "mta",
            "effective_date": "2026-08-08",
            "inception_date": "2026-01-01",
            "expiry_date": "2026-12-31",
        }
    ],
    "policy": [{"state": "NY", "limit": "1,500"}],
    "items": [{"value": "10"}, {"value": "30"}],
}
REQUEST: dict[str, Any] = {
    "quote_details": {
        "quote_reference": "Q-1",
        "quote_option": 3,
        "transaction_type": "mta",
        "effective_date": "2026-08-08",
    },
    "policy": {"state": "NY", "limit": 1500},
    "items": [{"row_number": 1, "value": 10.0}, {"row_number": 2, "value": 30.0}],
    "haute_previous": PREVIOUS,
}
#: The premium for the change: the new premium less the one before it.
CHANGED = (
    "df = policy_input.join(previous_pricing_output, on=['quote_reference', 'quote_option'], "
    "how='left', validate='1:1', maintain_order='left')"
    ".with_columns(premium=pl.col('limit') / 10 - pl.col('premium').fill_null(0))"
)
#: The same with nothing of the version before it.
UNCHANGED = "df = policy_input.with_columns(premium=pl.col('limit') / 10)"


def _tables(on: bool = True, tables: list[dict[str, Any]] = TABLES) -> tuple[WorkbenchTable, ...]:
    """A Workbench Input's tables, Previous version *on* or off."""
    config = given_config(
        NodeType.WORKBENCH_INPUT,
        {"previous_version": True} if on else {},
        workbench_tables(tables_form(tables)),
    )
    return parse_workbench_tables(config["tables"], owner="Workbench Input")


def _request(**quote_details: Any) -> dict[str, Any]:
    request = copy.deepcopy(REQUEST)
    request["quote_details"].update(quote_details)
    return request


# ── The ports ─────────────────────────────────────────────────────────────


def test_the_setting_gives_each_table_of_the_form_again_after_the_nodes_own() -> None:
    own = ["quote_details_input", "policy_input", "items_input"]

    # Haute's transaction_amounts has neither a port of its own nor one of the version before.
    assert [table.port for table in port_tables(_tables(on=False))] == own
    assert [table.port for table in port_tables(_tables())] == [
        *own,
        "previous_quote_details_input",
        "previous_policy_input",
        "previous_items_input",
        "previous_items_output",
        "previous_pricing_output",
    ]


def test_a_previous_table_holds_the_columns_its_own_port_does() -> None:
    gathered = workbench_tables(tables_form(TABLES))
    held = {table.port: table for table in gathered.previous_tables}

    for table in (*gathered.tables, *gathered.response_tables):
        if table.name == AMOUNTS_NAME:
            assert f"previous_{table.port}" not in held
            continue
        previous = held[f"previous_{table.port}"]
        assert (previous.columns, previous.rows, previous.key, previous.reference) == (
            table.columns,
            table.rows,
            table.key,
            table.reference,
        )


def test_a_port_that_is_a_tables_own_too_is_refused_naming_both_while_the_setting_is_on() -> None:
    tables = [form_table("policy", ("x", "int")), form_table("previous_policy", ("x", "int"))]

    assert len(port_tables(_tables(on=False, tables=tables))) == 3
    with pytest.raises(
        WorkbenchTablesError,
        match="port 'previous_policy_input' is table 'previous_policy''s own and the previous "
        "version of 'policy''s: rename the table, or turn Previous version off",
    ):
        _tables(tables=tables)


def test_a_requests_schema_holds_the_version_it_changes_while_the_setting_is_on() -> None:
    off, on = request_schema(_tables(on=False)), request_schema(_tables())

    assert "haute_previous" not in off
    assert dict(on) == {**off, "haute_previous": on["haute_previous"]}
    held = on["haute_previous"]
    assert isinstance(held, pl.Struct)
    blocks = {field.name: field.dtype for field in held.fields}
    # No reference or option: the quote gives them once, in its quote_details.
    assert blocks["outputs"] == pl.Struct(
        {
            "items": pl.List(pl.Struct({"row_number": pl.Int64, "item_premium": pl.Float64})),
            "pricing": pl.Struct({"premium": pl.Float64, "factor": pl.Int64}),
        }
    )
    # Its type and date are the quote's own columns either way.
    details = off["quote_details"]
    assert isinstance(details, pl.Struct)
    assert {"transaction_type", "effective_date"} <= {field.name for field in details.fields}


@pytest.mark.parametrize("setting", [True, False])
def test_the_setting_is_the_nodes_one_setting(setting: bool) -> None:
    validate_node_config(NodeType.WORKBENCH_INPUT, {"previous_version": setting})


# ── Reading a request ─────────────────────────────────────────────────────


def test_every_row_of_the_version_is_read_under_the_quote_that_changes_it() -> None:
    frames = read_quote(_tables(), _request())

    quote = {"quote_reference": "Q-1", "quote_option": 3}
    assert frames["previous_policy_input"].to_dicts() == [{**quote, "state": "NY", "limit": 1000}]
    # The row the pricing gave no premium is there, and a whole number is exact.
    assert frames["previous_items_output"].to_dicts() == [
        {**quote, "row_number": 1, "item_premium": 20.0},
        {**quote, "row_number": 2, "item_premium": None},
    ]
    assert frames["previous_pricing_output"].to_dicts() == [
        {**quote, "premium": 100.0, "factor": 2**60 + 1}
    ]
    [details] = frames["previous_quote_details_input"].to_dicts()
    assert details["inception_date"] == date(2026, 1, 1)
    # What it was before says it was a new quote, which is all a quote kept with no type is.
    assert details["transaction_type"] == "new"
    # Each joins its current table on the reference, the option and the index.
    joined = frames["items_input"].join(
        frames["previous_items_output"], on=["quote_reference", "quote_option", "row_number"]
    )
    assert joined.height == 2


def test_the_version_the_browser_takes_from_a_priced_sample_reads_as_what_was_priced() -> None:
    """Preview's MTA is made in the browser (``frontend/src/utils/policyChange.ts``), so what it
    makes is held here to what the server reads."""
    fixture = json.loads(PREVIEWED.read_text(encoding="utf-8"))
    before = workbench_tables(FormSpec.model_validate(fixture["form"]))
    assert to_json_safe(before.sample) == fixture["price"]["sample"]
    after = workbench_tables(FormSpec.model_validate({**fixture["form"], **fixture["changed"]}))
    config = given_config(NodeType.WORKBENCH_INPUT, {"previous_version": True}, after)

    frames = read_quote(
        parse_workbench_tables(config["tables"], owner="Workbench Input"),
        with_stand_in(after.tables, after.sample),
    )

    def rows(port: str) -> list[dict[str, Any]]:
        return frames[port].drop("quote_reference", "quote_option").to_dicts()

    [details] = rows("previous_quote_details_input")
    assert (details["insured"], details["transaction_type"]) == ("Acme", "new")
    assert rows("previous_policy_input") == [{"state": "NY", "limit": 1000.0}]
    assert rows("previous_policy_output") == [{"base_premium": 80.0, "loading": None}]
    assert rows("previous_items_input") == [
        {"row_number": 1, "value": 10.0},
        {"row_number": 3, "value": 30.0},
    ]
    assert rows("previous_items_output") == [
        {"row_number": 1, "item_premium": 20.0},
        {"row_number": 3, "item_premium": None},
    ]
    assert rows("previous_pricing_output") == [{"premium": 100.0, "factor": 2**60 + 1}]
    assert [row["layer_premium"] for row in rows("previous_layers_output")] == [60.0, 40.0]


def test_the_cancellation_the_browser_makes_prices_every_input_as_its_version_does() -> None:
    """Whether its sheets hid it, left its box unticked or gave its row by an index of values."""
    fixture = json.loads(CANCELLED.read_text(encoding="utf-8"))
    assert (
        to_json_safe(sample_quote(FormSpec.model_validate(fixture["form"])))
        == (fixture["price"]["sample"])
    )

    priced = previewed_quote(FormSpec.model_validate({**fixture["form"], **fixture["changed"]}))

    version = priced.pop("haute_previous")["inputs"]
    own = {"transaction_type": "cancellation", "effective_date": "2026-09-01"}
    assert priced == {**version, "quote_details": {**version["quote_details"], **own}}


def _cancelled(*perils: str) -> FormSpec:
    """The browser's cancellation on a form whose covers are *perils*."""
    fixture = json.loads(CANCELLED.read_text(encoding="utf-8"))
    form = {**fixture["form"], **fixture["changed"]}
    for table in form["schema"]["tables"]:
        for held in table["inputs"]:
            if held["name"] == "peril":
                held["options"] = list(perils)
    return FormSpec.model_validate(form)


def test_a_cancellation_in_preview_has_no_row_for_a_value_allowed_since() -> None:
    priced = previewed_quote(_cancelled("Fire", "Flood", "Storm", "Theft"))

    assert priced["covers"] == priced["haute_previous"]["inputs"]["covers"]
    assert [row["peril"] for row in priced["covers"]] == ["Fire", "Flood", "Theft"]


def test_a_cancellations_test_quote_opens_holding_what_its_version_does() -> None:
    """Each box that is unticked, and no row for a value allowed since it was kept."""
    request = test_quotes.effective_request(_cancelled("Fire", "Flood", "Theft"))
    now = _cancelled("Fire", "Flood", "Storm", "Theft")

    sample, not_opened = test_quotes.opened_values(now, request)

    assert not_opened == []
    assert sample.values["policy"] == [{"state": "NY", "alarm": False}]
    opened = now.model_copy(update={"sample": sample.values, "previous": sample.previous})
    again = test_quotes.effective_request(opened)
    assert {name: again[name] for name in ("policy", "covers", "extensions")} == {
        name: request[name] for name in ("policy", "covers", "extensions")
    }


@pytest.mark.parametrize(
    ("kind", "what", "close"),
    [("mta", "an MTA", "Close MTA"), ("cancellation", "a cancellation", "Close cancellation")],
)
def test_a_sample_that_is_a_change_says_how_to_go_on_while_the_setting_is_off(
    kind: str, what: str, close: str
) -> None:
    fixture = json.loads(PREVIEWED.read_text(encoding="utf-8"))
    form = FormSpec.model_validate({**fixture["form"], **fixture["changed"]})
    form.sample["quote_details"][0]["transaction_type"] = kind
    config = given_config(NodeType.WORKBENCH_INPUT, {}, workbench_tables(form))

    with pytest.raises(WorkbenchInputError) as refused:
        workbench_table_frames(config)
    assert str(refused.value) == (
        f"The workbench's sample is {what}, and this Workbench Input does not read the previous "
        f"version: turn on Previous version in its panel, or press {close} in the workbench's "
        "Preview and save it."
    )


def test_a_sample_changing_a_version_with_a_row_the_form_no_longer_allows_is_refused() -> None:
    """Its sheets have no place for the row, so it would be priced as if it took it off."""

    def frames(form: FormSpec) -> Any:
        tables = workbench_tables(form)
        config = given_config(NodeType.WORKBENCH_INPUT, {"previous_version": True}, tables)
        return workbench_table_frames(config)

    allowed = _cancelled("Fire", "Flood", "Theft")
    assert frames(allowed)["previous_covers_input"].collect().height == 3
    now = _cancelled("Flood")
    for refused in (lambda: frames(now), lambda: test_quotes.effective_request(now)):
        with pytest.raises(
            WorkbenchInputError,
            match=re.escape(
                "the version it changes holds covers row 1 (Fire), covers row 3 (Theft), which "
                "the form no longer allows, so the change would take that off the policy"
            ),
        ):
            refused()

    # A request's rows are the caller's own, so one holding the row too is read as it is.
    request = test_quotes.effective_request(allowed)
    tables = workbench_tables(now)
    after = given_config(NodeType.WORKBENCH_INPUT, {"previous_version": True}, tables)
    read = read_quote(workbench_input_tables(after), request)
    assert read["covers_input"]["peril"].to_list() == ["Fire", "Flood", "Theft"]


def test_what_is_no_row_of_a_version_or_holds_no_index_is_left_for_its_own_refusal() -> None:
    tables = workbench_tables(_cancelled("Flood")).previous_tables

    assert unplaced_problem(tables, {}) is None
    assert unplaced_problem(tables, {"covers": [None, {"peril": None}, {"peril": []}]}) is None
    assert unplaced_problem(tables, {"covers": {"peril": "Fire"}}) is None
    # The version's outputs, and the quote's own rows, are not what the sheets hold it by.
    assert [table.port for table in tables if table.index_values] == [
        "previous_covers_input",
        "previous_extensions_input",
    ]


def test_a_malformed_row_of_a_samples_version_is_refused_naming_the_spot() -> None:
    form = _cancelled("Flood")
    assert form.previous is not None
    held = {**form.previous.inputs, "covers": [None]}
    broken = form.model_copy(update={"previous": form.previous.model_copy(update={"inputs": held})})
    config = given_config(
        NodeType.WORKBENCH_INPUT, {"previous_version": True}, workbench_tables(broken)
    )

    with pytest.raises(WorkbenchInputError, match=re.escape("haute_previous.inputs.covers[0]")):
        workbench_table_frames(config)


def test_the_version_is_read_in_one_order_whoever_sends_its_rows() -> None:
    """The sheets, the store and a caller each hold rows their own way, and a pipeline that
    reads them in order prices the same from each. The fixture holds a table keyed by a typed
    index and one of outputs alone."""
    fixture = json.loads(PREVIEWED.read_text(encoding="utf-8"))
    spec = FormSpec.model_validate({**fixture["form"], **fixture["changed"]})
    after = workbench_tables(spec)
    tables = (*after.tables, *after.previous_tables)
    request = with_stand_in(after.tables, after.sample)
    turned = copy.deepcopy(request)
    for block in turned["haute_previous"].values():
        for rows in block.values():
            if isinstance(rows, list):
                rows.reverse()
    assert turned != request

    as_sent, reversed_rows = read_quote(tables, request), read_quote(tables, turned)

    for table in after.previous_tables:
        assert_frame_equal(as_sent[table.port], reversed_rows[table.port])


@pytest.mark.parametrize("column_type", ["int", "float"])
@pytest.mark.parametrize("held", ["1,000", "1000", "01234567890123456789", "1e17"])
def test_text_in_a_column_made_a_number_since_is_refused_and_not_read_as_one(
    column_type: str, held: str
) -> None:
    """The version is what was priced: only a whole number the browser carries as text is that
    number again (``carried_whole``)."""
    previous = copy.deepcopy(PREVIOUS)
    previous["inputs"]["policy"]["state"] = held
    tables = [form_table("policy", ("state", column_type), ("limit", "int")), *TABLES[1:]]
    spec = tables_form(tables, {**SAMPLE, "policy": [{"limit": "1,500"}]}, previous=previous)
    after = workbench_tables(spec)

    with pytest.raises(WorkbenchInputError) as refused:
        read_quote(
            (*after.tables, *after.previous_tables), with_stand_in(after.tables, after.sample)
        )

    assert f"haute_previous.inputs.policy.state is {held!r}" in str(refused.value)


@pytest.mark.parametrize("number", [2**53, -(2**53), 2**63 - 1, -(2**63) + 1])
def test_a_whole_number_a_browser_cannot_hold_comes_back_as_itself(number: int) -> None:
    assert carried_whole(to_json_safe(number)) == number


def test_a_column_the_version_lacks_is_null_and_a_key_the_tables_do_not_name_is_not_read() -> None:
    request = _request()
    del request["haute_previous"]["inputs"]["policy"]["state"]
    request["haute_previous"]["inputs"]["gone"] = {"x": 1}
    request["haute_previous"]["note"] = "kept"

    frames = read_quote(_tables(), request)

    assert frames["previous_policy_input"]["state"].to_list() == [None]


def test_a_new_quote_has_no_previous_rows() -> None:
    request = _request(transaction_type="new")
    del request["haute_previous"]

    for quote in (request, null_quote(_tables())):
        frames = read_quote(_tables(), quote)
        # One row of nulls for a one-row table, and none for a many-row one.
        [policy] = frames["previous_policy_input"].to_dicts()
        assert (policy["state"], policy["limit"]) == (None, None)
        [details] = frames["previous_quote_details_input"].to_dicts()
        assert details["transaction_type"] is None
        assert frames["previous_items_input"].is_empty()
        assert frames["previous_items_output"].is_empty()


def _without(request: dict[str, Any], *path: str) -> None:
    for step in path[:-1]:
        request = request[step]
    del request[path[-1]]


_SAID = "quote_details.transaction_type is"


@pytest.mark.parametrize(
    ("kind", "change", "refusal"),
    [
        (
            "new",
            lambda r: None,
            f"haute_previous is given and {_SAID} 'new': a new quote has no previous version",
        ),
        (
            None,
            lambda r: None,
            f"haute_previous is given and {_SAID} 'new': a new quote has no previous version",
        ),
        (
            "mta",
            lambda r: _without(r, "haute_previous"),
            f"{_SAID} 'mta' and haute_previous is not given: an MTA is priced from the version "
            "it changes",
        ),
        (
            "cancellation",
            lambda r: r.update(haute_previous=None),
            f"{_SAID} 'cancellation' and haute_previous is not given: a cancellation is priced "
            "from the version it changes",
        ),
        ("mta", lambda r: r.update(haute_previous=[]), "haute_previous is a list, not an object"),
        (
            "mta",
            lambda r: _without(r, "haute_previous", "outputs"),
            "haute_previous.outputs is null, not an object",
        ),
        (
            "mta",
            lambda r: _without(r, "haute_previous", "inputs", "quote_details", "expiry_date"),
            "haute_previous.inputs.quote_details holds no expiry_date",
        ),
        (
            "cancellation",
            lambda r: _without(r, "haute_previous", "inputs", "quote_details"),
            "haute_previous.inputs.quote_details holds no inception_date",
        ),
        (
            "mta",
            lambda r: r["haute_previous"].update(outputs={}),
            "haute_previous.outputs holds no value",
        ),
        (
            # A row's index is no output: a version whose rows hold nothing else had no price.
            "mta",
            lambda r: r["haute_previous"].update(outputs={"items": [{"row_number": 1}]}),
            "haute_previous.outputs holds no value",
        ),
        (
            "mta",
            lambda r: r["haute_previous"]["inputs"]["policy"].update(limit="1000"),
            "haute_previous.inputs.policy.limit is '1000', not 'int'",
        ),
        (
            # As a table made many rows since the version was priced finds it.
            "mta",
            lambda r: r["haute_previous"]["inputs"].update(items={"row_number": 1}),
            "haute_previous.inputs.items is an object, not a list",
        ),
        (
            # And one made one row.
            "mta",
            lambda r: r["haute_previous"]["outputs"].update(pricing=[{"premium": 60.0}]),
            "haute_previous.outputs.pricing is a list, not an object",
        ),
        (
            "mta",
            lambda r: r["haute_previous"]["inputs"]["items"][1].update(quote_option=1),
            "haute_previous.inputs.items[1].quote_option is given, and a quote gives its "
            "quote_option in quote_details alone",
        ),
        (
            "mta",
            lambda r: r["haute_previous"]["inputs"]["quote_details"].update(quote_reference="Q"),
            "haute_previous.inputs.quote_details.quote_reference is given",
        ),
        (
            "mta",
            lambda r: r["haute_previous"]["inputs"]["quote_details"].update(transaction_type="x"),
            "haute_previous.inputs.quote_details.transaction_type is 'x': it is new, mta or "
            "cancellation",
        ),
        (
            "mta",
            lambda r: r["haute_previous"]["outputs"]["items"][1].update(row_number=1),
            "haute_previous.outputs.items's rows 1 and 2 hold row_number 1",
        ),
        (
            "mta",
            lambda r: _without(r["haute_previous"]["inputs"]["items"][0], "row_number"),
            "haute_previous.inputs.items's row 1 holds no row_number",
        ),
    ],
)
def test_a_quote_whose_type_and_previous_version_do_not_go_together_is_refused(
    kind: str | None, change: Any, refusal: str
) -> None:
    request = _request(transaction_type=kind)
    change(request)

    with pytest.raises(WorkbenchInputError) as refused:
        read_quote(_tables(), request)

    assert refusal in str(refused.value)


@pytest.mark.parametrize(
    ("table", "held", "refusal"),
    [
        ("policy", "NY", "haute_previous.inputs.policy is a value, not an object"),
        ("items", [7], "haute_previous.inputs.items[0] is a value, not a row"),
    ],
)
def test_what_is_no_row_of_a_version_is_carried_as_it_is_for_the_read_to_refuse(
    table: str, held: Any, refusal: str
) -> None:
    """From the form's own file, which a person can write, and from another app."""
    previous = copy.deepcopy(PREVIOUS)
    previous["inputs"][table] = held
    spec = tables_form(TABLES, SAMPLE, previous=previous)

    for carried in (previewed_quote(spec)["haute_previous"], version_as_held(spec, previous)):
        assert carried["inputs"][table] == held
        with pytest.raises(WorkbenchInputError) as refused:
            read_quote(_tables(), {**_request(), "haute_previous": carried})
        assert refusal in str(refused.value)


def test_a_quote_is_new_where_its_details_name_no_reference_and_it_gives_none() -> None:
    """Only details that name the quote's reference must be given."""
    held = [table.model_dump(mode="json") for table in _tables(on=False)]
    plain = [{**table, "reference": None, "columns": table["columns"][2:]} for table in held]
    tables = parse_workbench_tables(plain, owner="Workbench Input")
    request = {"policy": {"state": "NY", "limit": 5}, "items": []}

    assert read_quote(tables, request)["quote_details_input"]["transaction_type"].to_list() == [
        "new"
    ]
    with pytest.raises(WorkbenchInputError, match="quote_details is a value, not an object"):
        read_quote(tables, {**request, "quote_details": "mta"})


@pytest.mark.parametrize("kind", ["mta", "cancellation"])
def test_a_change_is_refused_while_the_setting_is_off(kind: str) -> None:
    with pytest.raises(WorkbenchInputError) as refused:
        read_quote(_tables(on=False), _request(transaction_type=kind))

    assert str(refused.value) == (
        f"quote_details.transaction_type is '{kind}' and this Workbench Input does not read "
        "the previous version: turn on Previous version in its panel"
    )
    # A new quote with one is refused with the setting off too.
    with pytest.raises(WorkbenchInputError, match="a new quote has no previous version"):
        read_quote(_tables(on=False), _request(transaction_type="new"))


# ── The form and its folder ───────────────────────────────────────────────


def test_the_version_is_one_file_of_the_folder_while_the_sample_changes_one(
    tmp_path: Path,
) -> None:
    spec = tables_form(TABLES, SAMPLE, previous=PREVIOUS)
    files = folder_files(spec, tmp_path)

    # As a request holds it, but for a whole number a browser would round, which is its text.
    kept = copy.deepcopy(PREVIOUS)
    kept["outputs"]["pricing"]["factor"] = str(2**60 + 1)
    assert json.loads(files["previous.json"]) == kept
    assert "previous.json" not in folder_files(tables_form(TABLES, SAMPLE), tmp_path)
    # Read back, the form is the one written, and the request holds the number itself.
    config = _config(tmp_path)
    read, _grown = form_from_files(config, files)
    assert read.previous == spec.previous
    assert workbench_tables(read).sample["haute_previous"] == PREVIOUS


def _config(tmp_path: Path) -> Any:
    from haute._workbench_config import read_workbench_config

    workbench_project(tmp_path, TABLES)
    return read_workbench_config(tmp_path)


@pytest.mark.parametrize(
    ("name", "content", "refusal"),
    [
        ("previous.json", b'{"inputs": {}}', "previous.json: outputs: Field required"),
        ("Previous.json", b"{}", "Previous.json must be named in lower case"),
    ],
)
def test_a_version_the_folder_should_not_hold_is_refused(
    tmp_path: Path, name: str, content: bytes, refusal: str
) -> None:
    config = _config(tmp_path)
    files = {**folder_files(tables_form(TABLES, SAMPLE), tmp_path), name: content}

    with pytest.raises(WorkbenchFormError, match=refusal):
        form_from_files(config, files)


def test_a_release_ships_neither_the_sample_nor_the_version_it_changes() -> None:
    changed = tables_form(TABLES, SAMPLE, previous=PREVIOUS)

    shipped = render_form(without_sample(changed))

    assert shipped == render_form(tables_form(TABLES))
    assert form_revision(shipped.encode()) == form_revision(
        render_form(tables_form(TABLES)).encode()
    )


def test_a_blank_sample_changes_nothing_whatever_version_the_form_holds() -> None:
    assert workbench_tables(tables_form(TABLES, {}, previous=PREVIOUS)).sample == {}


# ── A pipeline that reads it ──────────────────────────────────────────────


def _graph(*, on: bool = True, code: str = CHANGED, reads: bool = True) -> PipelineGraph:
    """A premium for the change, from the policy's tables and the version before them."""

    def node(nid: str, node_type: NodeType, config: dict[str, Any]) -> GraphNode:
        return GraphNode(id=nid, data=NodeData(label=nid, nodeType=node_type, config=config))

    edges = [
        GraphEdge(id="e1", source="workbench_input", target="priced", sourceHandle="policy_input"),
        GraphEdge(
            id="e2", source="priced", target="workbench_output", targetHandle="pricing_output"
        ),
    ]
    if reads:
        edges.insert(
            1,
            GraphEdge(
                id="e3",
                source="workbench_input",
                target="priced",
                sourceHandle="previous_pricing_output",
            ),
        )
    return PipelineGraph(
        nodes=[
            node(
                "workbench_input",
                NodeType.WORKBENCH_INPUT,
                {"previous_version": True} if on else {},
            ),
            node("priced", NodeType.POLARS, {"code": code}),
            node("workbench_output", NodeType.WORKBENCH_OUTPUT, {}),
        ],
        edges=edges,
    )


@pytest.fixture
def project(tmp_path: Path) -> Iterator[Path]:
    """A workbench project whose sample is an MTA its pipeline prices, the working directory."""
    original = current_project().root
    use_project(tmp_path)
    _write(_graph(), tmp_path, "main")
    workbench_project(tmp_path, TABLES, SAMPLE, previous=PREVIOUS)
    yield tmp_path
    use_project(original)


def _preview(graph: PipelineGraph, node: str, port: str | None = None, **body: Any) -> Any:
    target = node_target(node, port_label=port) if port else node_target(node)
    return TestClient(project_app()).post(
        "/api/pipeline/preview",
        json={"graph": graph.model_dump(mode="json"), "target": target, **body},
    )


def test_a_preview_reads_the_samples_version_and_prices_the_change(project: Path) -> None:
    held = _preview(_graph(), "workbench_input", "previous_policy_input")
    priced = _preview(_graph(), "priced")

    assert held.status_code == 200, held.text
    assert held.json()["preview"] == [
        {"quote_reference": "PREVIEW", "quote_option": 1, "state": "NY", "limit": 1000}
    ]
    assert priced.status_code == 200, priced.text
    # 150 for the new limit less the 100 charged before.
    assert [row["premium"] for row in priced.json()["preview"]] == [50.0]


def test_the_version_the_view_holds_is_read_in_place_of_the_saved_one(project: Path) -> None:
    previous = copy.deepcopy(PREVIOUS)
    previous["outputs"]["pricing"]["premium"] = 120.0

    changed = _preview(
        _graph(), "priced", workbench_sample={"values": SAMPLE, "previous": previous}
    )
    new = _preview(
        _graph(),
        "priced",
        workbench_sample={"values": {"policy": SAMPLE["policy"]}, "previous": None},
    )

    assert [row["premium"] for row in changed.json()["preview"]] == [30.0]
    # A new quote has none, though the folder still holds the saved one.
    assert [row["premium"] for row in new.json()["preview"]] == [150.0]


def test_turning_the_setting_off_with_a_change_on_the_sheets_fails_its_previews(
    project: Path,
) -> None:
    refused = _preview(_graph(on=False, code=UNCHANGED, reads=False), "priced")

    assert refused.status_code == 422
    assert "turn on Previous version in its panel" in refused.text


def test_a_deploy_carries_the_ports_and_never_the_sample_or_its_version(project: Path) -> None:
    resolved = resolve_config(DeployConfig(pipeline_file=project / "main.py", model_name="m"))
    try:
        assert "haute_previous" in resolved.input_schema
        shipped = json.dumps(shipped_graph(resolved.pruned_graph))
    finally:
        resolved.close()

    assert "previous_pricing_output" in shipped
    assert "Acme" not in shipped


@pytest.mark.parametrize("build", [False, True], ids=["deploy", "app"])
def test_the_setting_on_with_nothing_priced_from_it_is_refused(project: Path, build: bool) -> None:
    _write(_graph(code=UNCHANGED, reads=False), project, "main")

    with pytest.raises(DeployError, match="has Previous version on, and nothing the response"):
        if build:
            resolve_release(project)
        else:
            resolve_config(DeployConfig(pipeline_file=project / "main.py", model_name="m"))


def test_a_connection_left_behind_by_the_setting_says_it_is_off(project: Path) -> None:
    _write(_graph(on=False), project, "main")

    with pytest.raises(DeployError, match="does not have while the node's Previous version is off"):
        resolve_config(DeployConfig(pipeline_file=project / "main.py", model_name="m"))


# ── Test quotes ───────────────────────────────────────────────────────────


def test_a_changes_test_quote_holds_its_version_and_prices_and_opens_from_it(
    project: Path,
) -> None:
    release = resolve_release(project)
    try:
        request = test_quotes.effective_request(release.form)
        answer = test_quotes.price_request(release, request)
    finally:
        release.close()

    assert request["haute_previous"] == PREVIOUS
    assert [row["premium"] for row in answer["pricing"]] == [50.0]

    sample, not_opened = test_quotes.opened_values(tables_form(TABLES), request)

    assert not_opened == []
    assert sample.previous == tables_form(TABLES, previous=PREVIOUS).previous
    assert sample.values["quote_details"][0]["transaction_type"] == "mta"
    # A test quote whose version cannot be read opens without it, and says so.
    broken = {**request, "haute_previous": {"inputs": {}}}
    sample, not_opened = test_quotes.opened_values(tables_form(TABLES), broken)
    assert (sample.previous, not_opened) == (None, ["haute_previous"])


def test_the_tables_route_serves_the_version_a_browser_can_hold(project: Path) -> None:
    app = FastAPI()
    install_failure_answers(app)
    app.include_router(router)

    body = TestClient(app).get("/api/workbench/tables").json()

    assert {table["previous"] for table in body["previous_tables"]} == {True}
    outputs = body["sample"]["haute_previous"]["outputs"]
    assert outputs["pricing"] == {"premium": 100.0, "factor": str(2**60 + 1)}
