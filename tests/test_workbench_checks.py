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
from haute._workbench_checks import Check, check_text, quote_checks
from haute._workbench_export import preview_export
from haute._workbench_form import FormSpec, with_quote_details
from haute._workbench_tables import finite_tables, sample_quote
from haute._workbench_visibility import visibility

FIXTURE = (
    Path(__file__).resolve().parents[1] / "frontend/src/utils/__tests__/fixtures/quoteChecks.json"
)
CASES: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"))
FORM = FormSpec.model_validate(CASES["form"])
IDENTITY = ("Q-1", 1)


def test_the_fixtures_form_is_canonical_so_the_cases_cannot_drift_from_the_files_shape() -> None:
    assert FORM.model_dump(mode="json") == CASES["form"]


def stored(values: dict[str, Any], tables: dict[str, list[Any]] | None) -> dict[str, Any]:
    """The rows the store writes for *values* typed and the *tables* their price gave, as a
    save makes them: a number the price left not finite, which Preview's rows carry as JSON's
    marker, kept empty, as the app keeps a pricing (``finite_document``)."""
    form = with_quote_details(FORM)
    document = None
    if tables is not None:
        tables = finite_tables(tables)
        one_row = {table.name for table in form.data_schema.tables if table.rows == "one"}
        document = {
            name: rows[0] if name in one_row else rows for name, rows in tables.items() if rows
        }
    return with_outputs(
        form,
        {**input_rows(form, values, IDENTITY), **output_rows(form, document, IDENTITY)},
        document,
    )


@pytest.mark.parametrize("case", CASES["cases"], ids=[case["name"] for case in CASES["cases"]])
def test_a_stored_quotes_checks_are_what_the_shared_cases_say(case: dict[str, Any]) -> None:
    rows = stored(case["values"], case["tables"])
    hidden = visibility(FORM, case["values"]).hidden

    checks = quote_checks(FORM, rows, hidden)

    assert [{**asdict(check), "rows": list(check.rows)} for check in checks] == case["expected"]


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


@pytest.mark.parametrize("case", CASES["cases"], ids=[case["name"] for case in CASES["cases"]])
def test_previews_export_says_of_each_shared_case_what_its_checks_come_to(
    case: dict[str, Any],
) -> None:
    document = copy.deepcopy(CASES["form"])
    document["pages"][0]["sections"][0]["widgets"].append(SLIP)
    document["sample"] = case["values"]
    form = FormSpec.model_validate(document)
    priced = to_json_safe(sample_quote(with_quote_details(form)))

    _, data = preview_export(form, "w_slip", priced, case["tables"] or {})

    said = load_workbook(io.BytesIO(data))["Slip"]["A1"].value
    assert said is all(check["passed"] for check in case["expected"])


def test_a_hidden_inputs_rules_are_checked_once_it_shows() -> None:
    values = {"policy": [{"region": "north", "age": "40"}]}
    rows = stored(values, None)

    shown = quote_checks(FORM, rows, visibility(FORM, values).hidden)
    hidden = quote_checks(FORM, rows, {("policy", "trade")})

    assert Check("required", "policy", "trade", passed=False) in shown
    assert all(check.column != "trade" for check in hidden)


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
