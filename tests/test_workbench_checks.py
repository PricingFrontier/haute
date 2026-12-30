"""The checks a quote must pass to be marked final (specs/workbench), held to the cases the
view's checks are held to, on each case's quote as the store writes it, and as Preview's
Export says it of each case's sample."""

from __future__ import annotations

import copy
import datetime
import io
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest
from openpyxl import load_workbook

from haute._json_safe import to_json_safe
from haute._quote_store._rows import input_rows, output_rows, with_outputs
from haute._workbench_change import charged_amounts
from haute._workbench_checks import Check, broken_rules, check_text, quote_checks
from haute._workbench_export import preview_export
from haute._workbench_form import FormSpec, SchemaColumn, with_own_tables
from haute._workbench_tables import quote_request, rows_held
from haute._workbench_transaction import TRANSACTION_NAME
from haute._workbench_versions import sample_request
from haute._workbench_visibility import visibility
from tests._workbench_helpers import AMOUNTS, charge_of, tables_form

FIXTURE = (
    Path(__file__).resolve().parents[1] / "frontend/src/utils/__tests__/fixtures/quoteChecks.json"
)
CASES: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"))
FORM = FormSpec.model_validate(CASES["form"])
#: The form of an MTA's and a cancellation's cases, whose rows are its own quote_details too.
CHANGE_FORM = FormSpec.model_validate(CASES["change_form"])
#: The form of the cases of which rows what is priced is checked on.
ROWS_FORM = FormSpec.model_validate(CASES["rows_form"])
#: Each shared case with the form it is on.
SHARED = [(FORM, case) for case in CASES["cases"]] + [
    (
        FormSpec.model_validate(
            {
                **CASES["change_form"],
                **{key: case[key] for key in ("cover_ends", "pages") if key in case},
            }
        ),
        case,
    )
    for case in CASES["change_cases"]
]
SHARED += [(ROWS_FORM, case) for case in CASES["rows_cases"]]
NAMED = [case["name"] for _, case in SHARED]
IDENTITY = ("Q-1", 1)


def test_the_fixtures_form_is_canonical_so_the_cases_cannot_drift_from_the_files_shape() -> None:
    assert FORM.model_dump(mode="json") == CASES["form"]
    assert CHANGE_FORM.model_dump(mode="json") == CASES["change_form"]
    assert ROWS_FORM.model_dump(mode="json") == CASES["rows_form"]


def stored(
    values: dict[str, Any],
    tables: dict[str, list[Any]] | None,
    on: FormSpec = FORM,
    charged: dict[str, float | None] | None = None,
    policy: dict[str, Any] | None = None,
    dropped: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """The rows the store writes for *values* typed *on* a form, an MTA's of a *policy*, the
    *tables* their price gave and what they *charged*, as a save makes them; and *dropped*, those
    it holds since a release that allowed other values."""
    form = with_own_tables(on)
    document = None
    if tables is not None:
        one_row = {table.name for table in form.data_schema.tables if table.rows == "one"}
        document = {
            name: rows[0] if name in one_row else rows for name, rows in tables.items() if rows
        }
    typed = input_rows(form, values, IDENTITY, policy=policy)
    for name, more in (dropped or {}).items():
        typed[name] = [*typed[name], *more]
    rows = with_outputs(form, {**typed, **output_rows(form, document, IDENTITY)}, document)
    [amounts] = rows[TRANSACTION_NAME]
    return {**rows, TRANSACTION_NAME: [{**amounts, **(charged or {})}]}


def held(on: FormSpec, case: dict[str, Any]) -> dict[str, Any]:
    """The rows the store holds of a shared *case*, *on* its form."""
    more = {name: case.get(name) for name in ("charged", "policy", "dropped")}
    return stored(case["values"], case["tables"], on, **more)


def said(check: Check) -> dict[str, Any]:
    """*check* as a shared case holds it: its period only where it has one."""
    held = {**asdict(check), "rows": list(check.rows), "period": check.period}
    if check.period is None:
        del held["period"]
    else:
        held["period"] = list(check.period)
    return held


@pytest.mark.parametrize(("on", "case"), SHARED, ids=NAMED)
def test_a_stored_quotes_checks_are_what_the_shared_cases_say(
    on: FormSpec, case: dict[str, Any]
) -> None:
    shown = visibility(on, case["values"])

    checks = quote_checks(on, held(on, case), shown.hidden, shown.left_out)

    assert [said(check) for check in checks] == case["expected"]


@pytest.mark.parametrize(("on", "case"), SHARED, ids=NAMED)
def test_a_stored_quote_says_which_rows_it_holds_as_the_shared_cases_do(
    on: FormSpec, case: dict[str, Any]
) -> None:
    """As a page is told beside its price, which says nothing of a row the pipeline gave nothing."""
    if case["tables"] is None:
        return

    assert rows_held(with_own_tables(on), held(on, case)) == case.get("rows_held", {})


#: An Export writing whether the quote passed its checks, beside the fixture's components.
SLIP: dict[str, Any] = {
    "id": "w_slip",
    "name": "slip",
    "type": "export",
    "x": 760,
    "y": 0,
    "w": 160,
    "h": 40,
    "label": "Slip",
    "tables": [],
    "target": {
        "format": "excel_cells",
        "file_name": "slip",
        "cells": [
            {
                "table": "quote_details",
                "column": "validation_passed",
                "sheet": "Slip",
                "cell": "A1",
                "label_cell": "",
            }
        ],
        "blocks": [],
    },
}


@pytest.mark.parametrize(
    ("on", "case"),
    # Preview's sample holds what its sheets do, and so no row of a value no longer allowed.
    [pytest.param(on, case, id=case["name"]) for on, case in SHARED if "dropped" not in case],
)
def test_previews_export_says_of_each_shared_case_what_its_checks_come_to(
    on: FormSpec, case: dict[str, Any]
) -> None:
    document = on.model_dump(mode="json")
    document["pages"][0]["sections"][0]["widgets"].append(SLIP)
    document["sample"] = case["values"]
    if "policy" in case:
        document["previous"] = {"inputs": case["policy"], "charges": []}
    form = FormSpec.model_validate(document)
    priced = to_json_safe(sample_request(with_own_tables(form)))
    # A form without Haute's transaction_details is given it, and so its pipeline's answer.
    given = TRANSACTION_NAME not in {table.name for table in on.data_schema.tables}
    own = {TRANSACTION_NAME: [AMOUNTS]} if given else {}

    _, data = preview_export(
        form,
        "w_slip",
        priced,
        {**own, **(case["tables"] or {})},
        charged_amounts(
            charge_of(
                *((case.get("charged") or {}).get(n) for n in ("premium_charged", "fee_charged"))
            )
        ),
    )

    said = load_workbook(io.BytesIO(data))["Slip"]["A1"].value
    assert said is all(check["passed"] for check in case["expected"])


def test_a_hidden_inputs_rules_are_checked_once_it_shows() -> None:
    values = {"policy": [{"region": "north", "age": "40"}]}
    rows = stored(values, None)

    shown = quote_checks(FORM, rows, visibility(FORM, values).hidden)
    hidden = quote_checks(FORM, rows, {("policy", "trade")})

    assert Check("required", "policy", "trade", passed=False) in shown
    assert all(check.column != "trade" for check in hidden)


def test_an_mta_is_checked_as_its_sheets_show_it_whatever_its_policy_holds() -> None:
    """They show a box its policy holds nothing in as unticked, which is a value, and a blank row
    for a value allowed since, which the store has for neither."""
    peril = {
        "name": "peril",
        "type": "str",
        "index": "values",
        "options": ["Fire", "Flood", "Storm"],
        "options_source": {"file": "perils.csv", "column": "peril"},
    }
    excess = {"name": "excess", "type": "float", "required": True}
    agreed = {"name": "agreed", "type": "bool", "required": True}
    form = tables_form(
        [
            {"name": "policy", "rows": "one", "inputs": [{"name": "port", "type": "str"}, agreed]},
            {"name": "perils", "rows": "many", "inputs": [peril, excess, agreed]},
        ]
    )
    sheets: dict[str, Any] = {
        "quote_details": [{"inception_date": "2026-01-01", "expiry_date": "2026-12-31"}],
        "transaction_details": [{"transaction_type": "mta"}],
        "policy": [{"port": "Leith"}],
        "perils": [{"peril": "Fire", "excess": "1"}, {"peril": "Storm"}],
    }
    # Bound before the boxes, and before a row for Flood.
    policy = quote_request(form, sheets)
    del policy["policy"]["agreed"]
    policy["perils"] = [
        {"peril": row["peril"], "excess": row.get("excess")}
        for row in policy["perils"]
        if row["peril"] != "Flood"
    ]
    held, shown = (input_rows(form, sheets, IDENTITY, policy=of) for of in (policy, None))
    assert held["policy"][0]["agreed"] is None
    assert [(row["peril"], row["agreed"]) for row in held["perils"]] == [
        ("Fire", None),
        ("Storm", None),
    ]

    checks = quote_checks(form, held)

    assert checks == quote_checks(form, shown)
    failing = [check for check in checks if check.table in ("policy", "perils") if not check.passed]
    assert failing == [Check("required", "perils", "excess", False, rows=("Flood", "Storm"))]
    # A cancellation has no such row, and none of what it takes from its policy is checked.
    sheets["transaction_details"] = [{"transaction_type": "cancellation"}]
    cancelled = quote_checks(form, input_rows(form, sheets, IDENTITY))
    assert {check.table for check in cancelled} == {"transaction_details"}


def test_a_numbered_row_nothing_shows_on_is_asked_for_nothing_but_for_what_the_store_keeps() -> (
    None
):
    """As the sheets have none there, though an MTA's policy may: its item is off the form since,
    or hidden. One the store holds more of is still asked for what the form does."""
    asked = [{"name": "item", "type": "str"}, {"name": "hired", "type": "bool"}]
    line = {"name": "line", "type": "int", "index": "numbered"}
    inputs = [line, *({**each, "required": True} for each in asked), {"name": "port"}]
    inputs[-1]["type"] = "str"
    form = tables_form([{"name": "gear", "rows": "many", "inputs": inputs}])
    winch = {"line": 1, "item": "Winch", "hired": False, "port": None}
    left = {"line": 2, "item": None, "hired": False, "port": None}

    def failing(
        row: dict[str, Any], *left_out: tuple[str, str]
    ) -> list[tuple[str, tuple[str, ...]]]:
        checks = quote_checks(form, {"gear": [winch, row]}, left_out, left_out)
        return [
            (each.column, each.rows) for each in checks if each.table == "gear" and not each.passed
        ]

    assert failing(left) == []
    shown = {**left, "port": "Leith"}
    assert failing(shown) == [("item", ("2",))]
    assert failing(shown, ("gear", "port")) == []
    # A box there holds nothing, ticked or not.
    assert failing({**left, "size": "1 m"}) == [("item", ("2",)), ("hired", ("2",))]


def test_a_detail_of_the_quote_that_is_hidden_is_typed_all_the_same() -> None:
    """The quote holds it whatever hides it, so a box beside it is unticked, as the page has it."""
    form = tables_form([])
    details = next(table for table in form.data_schema.tables if table.name == "quote_details")
    details.inputs[[each.name for each in details.inputs].index("is_renewal")].required = True
    insured = ("quote_details", "insured")

    def renewal(row: dict[str, Any]) -> bool:
        checks = quote_checks(form, {"quote_details": [row]}, {insured}, {insured})
        [passed] = [each.passed for each in checks if each.column == "is_renewal"]
        return passed

    assert renewal({"insured": "Acme", "is_renewal": False})
    assert not renewal({"insured": None, "is_renewal": None})


def test_a_changes_own_checks_are_made_whatever_the_sheets_hide() -> None:
    case = CASES["change_cases"][0]
    date = ("transaction_details", "effective_date")

    checks = quote_checks(CHANGE_FORM, stored(case["values"], None, CHANGE_FORM), {date})

    assert [check.kind for check in checks if (check.table, check.column) == date] == [
        "required",
        "period",
    ]


@pytest.mark.parametrize(
    ("period", "text"),
    [
        (("2026-06-01", "2026-12-31"), "must be from 1 June 2026 to 31 December 2026"),
        (("2026-06-01", None), "must be at least 1 June 2026"),
        ((None, "2026-12-31"), "must be at most 31 December 2026"),
    ],
)
def test_a_period_is_said_by_its_days(period: Any, text: str) -> None:
    check = Check("period", "transaction_details", "effective_date", False, period=period)

    assert check_text(CHANGE_FORM, check) == f"transaction_details.Effective from {text}"


def test_what_could_not_be_worked_out_says_what_to_do() -> None:
    said = [
        check_text(CHANGE_FORM, Check("charged", TRANSACTION_NAME, name, False))
        for name in ("premium_charged", "fee_charged")
    ]

    assert said == [
        "its premium could not be worked out: type what it charges",
        "its fees could not be worked out: untick Refund fees",
    ]


@pytest.mark.parametrize(
    ("check", "text"),
    [
        (Check("required", "policy", "age", False), "policy.Age needs a value"),
        (Check("range", "policy", "age", False), "policy.Age must be from 17 to 99"),
        (Check("range", "policy", "excess", False), "policy.Excess must be at least 0"),
        (
            Check("allowed", "policy", "region", False),
            "policy.Region must be one of its allowed values",
        ),
        (
            Check("validation", "policy", "premium_ok", False),
            "policy.Premium check: The premium is below the minimum",
        ),
        (
            Check("validation", "drivers", "licence_ok", False, ("2", "3")),
            "drivers rows 2, 3.Licence check does not pass",
        ),
        (Check("required", "drivers", "name", False, ("2",)), "drivers row 2.Name needs a value"),
    ],
)
def test_a_failing_check_says_what_it_asks_for_by_table_row_and_label(
    check: Check, text: str
) -> None:
    assert check_text(FORM, check) == text


@pytest.mark.parametrize(
    ("kind", "value", "missing"),
    [("str", " \ufeff ", True), ("str", "\x85", False), ("int", 0, False), ("bool", False, False)],
)
def test_required_cells_use_the_sheets_definition_of_blank(
    kind: str, value: Any, missing: bool
) -> None:
    column = SchemaColumn.model_validate({"name": "answer", "type": kind, "required": True})
    assert broken_rules(column, value) == (["required"] if missing else [])


#: A form written by hand: a range on a Text column and on a Date column, which the schema
#: view gives neither.
RANGED = FormSpec.model_validate(
    {
        "name": "motor",
        "schema": {
            "tables": [
                {
                    "name": "policy",
                    "rows": "one",
                    "inputs": [
                        {"name": "note", "type": "str", "min": 1, "max": 5},
                        {"name": "day", "type": "date", "max": 5},
                    ],
                }
            ]
        },
        "pages": [
            {
                "id": "p",
                "title": "Sheet 1",
                "width": 1280,
                "sections": [{"id": "s", "title": "s", "height": 120, "widgets": []}],
            }
        ],
    }
)


@pytest.mark.parametrize(
    ("column", "value", "passed"),
    [
        ("note", "3", True),
        ("note", " £1,000.5 ", False),
        ("note", "0", False),
        ("note", "three", False),
        ("note", None, True),
        ("day", datetime.date(2026, 11, 12), False),
        ("day", None, True),
    ],
)
def test_a_range_on_a_column_that_is_no_number_reads_text_as_a_number_and_holds_nothing_else(
    column: str, value: Any, passed: bool
) -> None:
    checks = quote_checks(RANGED, {"policy": [{column: value}]})

    assert Check("range", "policy", column, passed=passed) in checks


def test_a_range_with_a_top_alone_says_at_most() -> None:
    capped = copy.deepcopy(CASES["form"])
    policy = next(table for table in capped["schema"]["tables"] if table["name"] == "policy")
    excess = next(column for column in policy["inputs"] if column["name"] == "excess")
    excess.update(min=None, max=1.5)
    form = FormSpec.model_validate(capped)

    assert check_text(form, Check("range", "policy", "excess", False)) == (
        "policy.Excess must be at most 1.5"
    )
