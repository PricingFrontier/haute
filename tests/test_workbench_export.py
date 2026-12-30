"""An Export to an Excel workbook of cells (specs/workbench, Control flow 38): the workbook
read back as Excel would read it, each problem refused in the view's words, the sample
held to the one priced, and the route answering the file by its name."""

from __future__ import annotations

import copy
import datetime
import io
import zipfile
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from haute._json_safe import to_json_safe
from haute._workbench_change import charged_amounts
from haute._workbench_export import (
    CELL_TEXT_LIMIT,
    XLSX_MEDIA_TYPE,
    ExportRefusedError,
    StaleExportError,
    cell_address,
    cells_problems,
    export_file_name,
    number_format,
    preview_export,
    sheet_name_problem,
)
from haute._workbench_form import FormSpec, SchemaColumn, column_label, with_own_tables
from haute._workbench_versions import sample_request
from haute.routes._error_handlers import install_failure_answers
from haute.routes.workbench import router
from tests._project import use_project
from tests._workbench_helpers import AMOUNTS, charge_of, enable, write_form

EXPORT_ID = "w_out"


def column(name: str, type_: str = "str", **rest: Any) -> dict[str, Any]:
    return {"name": name, "type": type_, **rest}


def cell(
    field: str, sheet: str, address: str, label_cell: str = "", *, label: str = ""
) -> dict[str, Any]:
    table, name = field.split(".")
    return {
        "table": table,
        "column": name,
        "sheet": sheet,
        "cell": address,
        "label_cell": label_cell,
        "label": label,
    }


def block(
    table: str, columns: list[str], sheet: str, address: str, header: str = "labels"
) -> dict[str, Any]:
    return {"table": table, "columns": columns, "sheet": sheet, "cell": address, "header": header}


#: A form whose Export writes the insured's details, the policy's limit and tick, and its
#: price into a Slip and a Summary, the insured's name on both; a note the sheets hide; a
#: detail only the app sets; a schedule of many rows, which no cell may take, each item
#: priced; and the layers pricing gives, a table of outputs alone.
FORM: dict[str, Any] = {
    "version": 1,
    "name": "x",
    "schema": {
        "tables": [
            {
                "name": "quote_details",
                "rows": "one",
                "inputs": [column("insured"), column("inception_date", "date")],
            },
            {
                "name": "policy",
                "rows": "one",
                "inputs": [
                    column("limit", "float", number_format="currency_gbp"),
                    column("sprinklered", "bool"),
                    column("note"),
                    column("vehicles", "int"),
                    column("secret"),
                ],
            },
            {
                "name": "pricing",
                "rows": "one",
                "outputs": [
                    column("premium", "float", number_format="currency_gbp"),
                    column("rate", "float", number_format="percent"),
                    column("band", "int"),
                ],
            },
            {
                "name": "items",
                "rows": "many",
                "inputs": [column("item", "int", index="numbered"), column("value", "float")],
                "outputs": [column("item_premium", "float", number_format="currency_gbp")],
            },
            {
                "name": "layers",
                "rows": "many",
                "outputs": [
                    column("layer", "int", index="numbered"),
                    column("layer_rate", "float"),
                ],
            },
        ]
    },
    "pages": [
        {
            "id": "p",
            "title": "Sheet 1",
            "width": 1280,
            "sections": [
                {
                    "id": "s",
                    "title": "s",
                    "height": 240,
                    "widgets": [
                        # The secret shows only while the policy is not sprinklered.
                        {
                            "id": "w_secret",
                            "name": "secret",
                            "type": "collection",
                            "x": 0,
                            "y": 0,
                            "w": 400,
                            "h": 120,
                            "fields": [{"table": "policy", "column": "secret"}],
                            "show_when": {
                                "conditions": [
                                    {"table": "policy", "column": "sprinklered", "op": "not_ticked"}
                                ]
                            },
                        },
                        {
                            "id": EXPORT_ID,
                            "name": "slip",
                            "type": "export",
                            "x": 0,
                            "y": 160,
                            "w": 160,
                            "h": 40,
                            "label": "Slip",
                            "tables": [],
                            "target": {
                                "format": "excel_cells",
                                "file_name": "{insured} {quote_reference}-{quote_option}",
                                "cells": [
                                    cell("quote_details.insured", "Slip", "B3"),
                                    cell("quote_details.inception_date", "Slip", "B4"),
                                    cell("policy.limit", "Slip", "B5"),
                                    cell("policy.sprinklered", "Slip", "B6"),
                                    cell("policy.note", "Slip", "B7"),
                                    cell("policy.secret", "Slip", "B8"),
                                    cell("quote_details.stage", "Slip", "B9"),
                                    cell("pricing.premium", "Summary", "C2"),
                                    cell("pricing.rate", "Summary", "C3"),
                                    cell("quote_details.insured", "Summary", "A1"),
                                    cell("quote_details.quote_reference", "Summary", "A2"),
                                    cell("quote_details.quote_option", "Summary", "A3"),
                                ],
                                "blocks": [],
                            },
                        },
                        {
                            "id": "w_csv",
                            "name": "csv",
                            "type": "export",
                            "x": 200,
                            "y": 160,
                            "w": 160,
                            "h": 40,
                            "label": "CSV",
                            "tables": ["policy"],
                            "target": {
                                "format": "csv",
                                "file_name": "x",
                                "headers": "names",
                                "values": "raw",
                                "delimiter": "comma",
                            },
                        },
                    ],
                }
            ],
        }
    ],
    "sample": {
        "quote_details": [{"insured": "Acme Ltd", "inception_date": "2026-11-12"}],
        "policy": [{"limit": "£1,000,000", "sprinklered": True, "note": "=1+1", "secret": "hush"}],
    },
}
PRICED: dict[str, list[dict[str, Any]]] = {
    "pricing": [{"quote_reference": "12345", "quote_option": 1, "premium": 1234.5, "rate": 0.055}]
}
#: What a pricing answers of a quote whose pipeline fills no transaction_details.
CHARGED = charged_amounts(charge_of(None, None))


def spec_of(form: dict[str, Any]) -> FormSpec:
    return FormSpec.model_validate(form)


def priced_sample(form: dict[str, Any]) -> dict[str, Any]:
    """What a pricing of *form* answers that it priced."""
    priced: dict[str, Any] = to_json_safe(sample_request(with_own_tables(spec_of(form))))
    return priced


def export(
    form: dict[str, Any] = FORM, tables: dict[str, list[dict[str, Any]]] = PRICED
) -> tuple[str, bytes]:
    return preview_export(spec_of(form), EXPORT_ID, priced_sample(form), tables, CHARGED)


def target_of(form: dict[str, Any]) -> dict[str, Any]:
    widgets = form["pages"][0]["sections"][0]["widgets"]
    found: dict[str, Any] = next(w for w in widgets if w["id"] == EXPORT_ID)["target"]
    return found


def with_cells(
    *cells: dict[str, str], file_name: str = "slip", blocks: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    form = copy.deepcopy(FORM)
    target = target_of(form)
    target["cells"] = list(cells)
    target["file_name"] = file_name
    target["blocks"] = blocks or []
    return form


#: Two items typed and priced, the priced rows in another order than the typed ones, and
#: the layers pricing gives.
ITEMS_SAMPLE = [{"value": "100"}, {"value": "£250.50"}]
ITEMS_PRICED: dict[str, list[dict[str, Any]]] = {
    **PRICED,
    "items": [
        {"quote_reference": "12345", "quote_option": 1, "item": 2, "item_premium": 25.05},
        {"quote_reference": "12345", "quote_option": 1, "item": 1, "item_premium": 10.0},
    ],
    "layers": [
        {"quote_reference": "12345", "quote_option": 1, "layer": 1, "layer_rate": 0.5},
        {"quote_reference": "12345", "quote_option": 1, "layer": 2, "layer_rate": 0.25},
    ],
}


def with_blocks(*blocks: dict[str, Any], cells: tuple[dict[str, str], ...] = ()) -> dict[str, Any]:
    """FORM writing *blocks*, beside *cells*, with two items typed."""
    form = with_cells(*cells, blocks=list(blocks))
    form["sample"]["items"] = copy.deepcopy(ITEMS_SAMPLE)
    return form


def written(data: bytes) -> dict[str, list[tuple[Any, ...]]]:
    """Every value of the workbook *data*, by sheet and row."""
    return {sheet.title: list(sheet.values) for sheet in load_workbook(io.BytesIO(data))}


def collection(table: str, *columns: str) -> dict[str, Any]:
    """A Collection of *columns*, beside FORM's own, as a condition's column must be on a sheet."""
    fields = [{"table": table, "column": name} for name in columns]
    at = {"x": 420, "y": 0, "w": 400, "h": 120}
    return {"id": "w_beside", "name": "beside", "type": "collection", **at, "fields": fields}


def values_of(sheet: Any, cells: str) -> list[list[Any]]:
    return [[held.value for held in row] for row in sheet[cells]]


def test_a_workbook_of_cells_holds_each_value_typed_on_its_sheets_in_the_order_first_given() -> (
    None
):
    file_name, data = export()

    assert file_name == "Acme Ltd 12345-1.xlsx"
    book = load_workbook(io.BytesIO(data))
    assert book.sheetnames == ["Slip", "Summary"]
    slip, summary = book["Slip"], book["Summary"]
    # An input as the server typed it: text, a day, a number read from what was typed, a tick.
    assert slip["B3"].value == "Acme Ltd"
    assert slip["B4"].value == datetime.datetime(2026, 11, 12)
    assert slip["B4"].number_format == "yyyy-mm-dd"
    assert slip["B5"].value == 1_000_000.0
    assert slip["B5"].number_format == '"£"#,##0.00'
    assert slip["B6"].value is True
    # Text is text, never a formula.
    assert (slip["B7"].value, slip["B7"].data_type) == ("=1+1", "s")
    # A hidden input the quote leaves out, and a detail only the app sets: empty.
    assert slip["B8"].value is None
    assert slip["B9"].value is None
    # An output as priced, in its column's format; the insured's name again; the stand-in
    # identity Preview prices under.
    assert (summary["C2"].value, summary["C2"].number_format) == (1234.5, '"£"#,##0.00')
    assert (summary["C3"].value, summary["C3"].number_format) == (0.055, "#,##0.0%")
    assert summary["A1"].value == "Acme Ltd"
    assert (summary["A2"].value, summary["A3"].value) == ("12345", 1)
    assert book.properties.creator == "Haute"


def test_a_raw_workbook_of_cells_writes_each_number_as_it_is_in_general() -> None:
    form = with_blocks(
        block("items", ["value", "item_premium"], "Items", "A1"),
        cells=(
            cell("quote_details.inception_date", "Slip", "B4"),
            cell("policy.limit", "Slip", "B5"),
            cell("pricing.premium", "Summary", "C2"),
            cell("pricing.rate", "Summary", "C3"),
        ),
    )
    target_of(form)["values"] = "raw"

    _, data = export(form, ITEMS_PRICED)

    book = load_workbook(io.BytesIO(data))
    slip, summary, items = book["Slip"], book["Summary"], book["Items"]
    # A number as it is, with no currency sign, grouping or places: 1000000, 0.055.
    assert (slip["B5"].value, slip["B5"].number_format) == (1_000_000.0, "General")
    assert (summary["C2"].value, summary["C2"].number_format) == (1234.5, "General")
    assert (summary["C3"].value, summary["C3"].number_format) == (0.055, "General")
    # A block's numbers too; a date is still shown as a date.
    first_row = [(held.value, held.number_format) for held in items[2]]
    assert first_row == [(100.0, "General"), (10.0, "General")]
    assert slip["B4"].number_format == "yyyy-mm-dd"


@pytest.mark.parametrize("values", ["raw", "formatted"])
@pytest.mark.parametrize("dates", ["yyyy-mm-dd", "mm/dd/yyyy", "dd/mm/yyyy"])
def test_a_workbook_of_cells_shows_its_dates_as_chosen(dates: str, values: str) -> None:
    form = with_blocks(
        block("quote_details", ["inception_date"], "Details", "A1"),
        cells=(cell("quote_details.inception_date", "Slip", "B4"),),
    )
    target_of(form).update(values=values, dates=dates)

    _, data = export(form)

    book = load_workbook(io.BytesIO(data))
    # A date still, in a cell and in a block alike: only how it is shown changes.
    for held in (book["Slip"]["B4"], book["Details"]["A2"]):
        assert (held.value, held.number_format) == (datetime.datetime(2026, 11, 12), dates)


@pytest.mark.parametrize(
    ("dates", "text"),
    [("yyyy-mm-dd", "2026-11-12"), ("mm/dd/yyyy", "11/12/2026"), ("dd/mm/yyyy", "12/11/2026")],
)
def test_a_workbook_of_cells_writes_its_dates_as_text_when_asked(dates: str, text: str) -> None:
    form = with_blocks(
        block("quote_details", ["inception_date"], "Details", "A1"),
        cells=(cell("quote_details.inception_date", "Slip", "B4"),),
    )
    target_of(form).update(dates=dates, dates_as_text=True)

    _, data = export(form)

    book = load_workbook(io.BytesIO(data))
    for held in (book["Slip"]["B4"], book["Details"]["A2"]):
        assert (held.value, held.data_type) == (text, "s")


@pytest.mark.parametrize("text", ['=HYPERLINK("http://x")', "#N/A", "-2", "+1", "@SUM(A1)"])
def test_text_is_written_as_text_whatever_it_starts_with(text: str) -> None:
    form = with_cells(cell("policy.note", "Slip", "A1"))
    form["sample"]["policy"][0]["note"] = text

    _, data = export(form)

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        sheet = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")
    assert "<f>" not in sheet
    assert '<c r="A1" t="inlineStr">' in sheet
    read = load_workbook(io.BytesIO(data))["Slip"]["A1"]
    assert (read.value, read.data_type) == (text, "s")


def number_column(kind: str, places: int | None = None, grouping: bool = True) -> SchemaColumn:
    return SchemaColumn(
        name="n",
        type="float",
        number_format=kind,
        decimal_places=places,
        use_grouping=grouping,
    )


@pytest.mark.parametrize(
    ("kind", "places", "grouping", "value", "expected"),
    [
        # As it is, unless decimal places are set.
        ("general", None, True, 1234.5, "General"),
        ("general", 2, True, 1234.5, "#,##0.00"),
        ("general", 2, False, 1234.5, "0.00"),
        # A number with no places set shows its own, as the sheets show it exactly.
        ("number", None, True, 1234.5, "#,##0.0"),
        ("number", None, False, 1234, "0"),
        ("number", None, True, 1e-07, "#,##0.0000000"),
        ("number", 0, True, 1234.5, "#,##0"),
        # A percent up to two places, rounded half away from zero, none trailing.
        ("percent", None, True, 0.055, "#,##0.0%"),
        ("percent", None, True, 0.05, "#,##0%"),
        ("percent", None, True, 0.123456, "#,##0.00%"),
        # 0.005% rounds up to 0.01%, so it shows two places.
        ("percent", None, True, 0.00005, "#,##0.00%"),
        ("percent", None, True, 0.00004, "#,##0%"),
        ("percent", 1, False, 0.5, "0.0%"),
        # A currency two places unless set, its sign before it.
        ("currency_gbp", None, True, 3, '"£"#,##0.00'),
        ("currency_usd", 0, True, 3.5, '"US$"#,##0'),
        ("currency_eur", None, False, 3, '"€"0.00'),
    ],
)
def test_a_number_cell_takes_its_column_s_format_as_the_sheets_show_it(
    kind: str, places: int | None, grouping: bool, value: float, expected: str
) -> None:
    assert number_format(number_column(kind, places, grouping), value) == expected


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("A1", (1, 1)),
        ("B3", (2, 3)),
        ("AA10", (27, 10)),
        ("XFD1048576", (16_384, 1_048_576)),
        ("XFE1", None),
        ("A1048577", None),
        ("A0", None),
        ("B03", None),
        ("b3", None),
        ("$B$3", None),
        ("B", None),
        ("3", None),
        ("", None),
    ],
)
def test_an_address_is_a_cell_of_a_sheet_within_excel_s_limits(
    address: str, expected: tuple[int, int] | None
) -> None:
    assert cell_address(address) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Slip", None),
        ("A" * 31, None),
        ("A" * 32, "is longer than 31 characters"),
        ("Slip: final", "holds :"),
        ("a[1]", "holds ["),
        ("a/b", "holds /"),
        ("'Slip", "starts or ends with '"),
        ("Slip'", "starts or ends with '"),
        ("History", "is a name Excel keeps for itself"),
        ("history", "is a name Excel keeps for itself"),
        ("Histories", None),
    ],
)
def test_a_sheet_name_excel_refuses_says_why(name: str, expected: str | None) -> None:
    assert sheet_name_problem(name) == expected


SLIP_B3 = cell("quote_details.insured", "Slip", "B3")


@pytest.mark.parametrize(
    ("cells", "file_name", "problem"),
    [
        ([], "slip", "writes no cells or tables"),
        (
            [cell("policy.nope", "Slip", "B3")],
            "slip",
            "writes policy.nope, which is no longer in the schema",
        ),
        (
            [cell("nowhere.insured", "Slip", "B3")],
            "slip",
            "writes nowhere.insured, which is no longer in the schema",
        ),
        (
            [cell("items.value", "Slip", "B3")],
            "slip",
            "writes items.value, a column of a many-row table",
        ),
        ([cell("quote_details.insured", " ", "B3")], "slip", "writes to a sheet with no name"),
        (
            [cell("quote_details.insured", "A" * 32, "B3")],
            "slip",
            f'writes to the sheet "{"A" * 32}", which is longer than 31 characters',
        ),
        (
            [cell("quote_details.insured", "History", "B3")],
            "slip",
            'writes to the sheet "History", which is a name Excel keeps for itself',
        ),
        (
            [cell("quote_details.insured", "Slip", "B03")],
            "slip",
            'writes to "B03" on "Slip", which is not a cell like B3',
        ),
        (
            [SLIP_B3, cell("policy.note", "Slip", "B3")],
            "slip",
            'writes more than once to B3 on "Slip"',
        ),
        # A label's address is a cell too: typed in capitals, never the label's text.
        (
            [cell("quote_details.insured", "Slip", "B3", "a3")],
            "slip",
            'writes the label of quote_details.insured to "a3" on "Slip", which is not a cell '
            "like B3",
        ),
        (
            [cell("quote_details.insured", "Slip", "B3", "Insured")],
            "slip",
            'writes the label of quote_details.insured to "Insured" on "Slip", which is not a '
            "cell like B3",
        ),
        # A label takes its cell as a value does: on its own value, an earlier value or
        # label, or a later value on it.
        (
            [cell("quote_details.insured", "Slip", "B3", "B3")],
            "slip",
            'writes more than once to B3 on "Slip"',
        ),
        (
            [SLIP_B3, cell("policy.note", "Slip", "B4", "B3")],
            "slip",
            'writes more than once to B3 on "Slip"',
        ),
        (
            [cell("quote_details.insured", "Slip", "B3", "A3"), cell("policy.note", "Slip", "A3")],
            "slip",
            'writes more than once to A3 on "Slip"',
        ),
        (
            [
                cell("quote_details.insured", "Slip", "B3", "A3"),
                cell("policy.note", "Slip", "B4", "A3"),
            ],
            "slip",
            'writes more than once to A3 on "Slip"',
        ),
        (
            [SLIP_B3, cell("policy.note", "slip", "B4")],
            "slip",
            'names the sheets "Slip" and "slip", which Excel holds as one',
        ),
        ([SLIP_B3], " ", "has no file name"),
        (
            [SLIP_B3],
            "{broker}-{agent}",
            "names its file by {agent}, which is not a column of quote_details",
        ),
    ],
)
def test_each_problem_is_named_and_refuses_the_export(
    cells: list[dict[str, str]], file_name: str, problem: str
) -> None:
    form = with_cells(*cells, file_name=file_name)
    spec = with_own_tables(spec_of(form))

    widget = spec.pages[0].sections[0].widgets[1]
    assert cells_problems(spec, widget.target) == [problem]
    with pytest.raises(ExportRefusedError) as refused:
        export(form)
    assert refused.value.message == f'Export "Slip" cannot be written: it {problem}.'


ITEMS_A12 = block("items", ["item", "value"], "Slip", "A12")


@pytest.mark.parametrize(
    ("cells", "blocks", "problem"),
    [
        (
            [],
            [block("nowhere", ["item"], "Slip", "A12")],
            "writes the table nowhere, which is no longer in the schema",
        ),
        ([], [block("items", [], "Slip", "A12")], "writes the table items with no columns"),
        (
            [],
            [block("items", ["item", "nope"], "Slip", "A12")],
            "writes items.nope, which is no longer in the schema",
        ),
        (
            [],
            [block("items", ["value", "item", "value"], "Slip", "A12")],
            "writes items.value more than once in its table",
        ),
        ([], [block("items", ["item"], " ", "A12")], "writes to a sheet with no name"),
        (
            [],
            [block("items", ["item"], "History", "A12")],
            'writes to the sheet "History", which is a name Excel keeps for itself',
        ),
        (
            [SLIP_B3],
            [block("items", ["item"], "slip", "A12")],
            'names the sheets "Slip" and "slip", which Excel holds as one',
        ),
        (
            [],
            [block("items", ["item"], "Slip", "a12")],
            'writes the table items to "a12" on "Slip", which is not a cell like B3',
        ),
        (
            [],
            [block("items", ["item", "value"], "Slip", "XFD1")],
            'writes the table items from XFD1 on "Slip" past XFD, the last column',
        ),
        # A block takes its columns from its top row down: a value or a label there, or
        # another block's columns, is under it.
        (
            [SLIP_B3],
            [block("items", ["item", "value"], "Slip", "A1")],
            'writes the table items from A1 on "Slip" over B3, which is written already',
        ),
        (
            [SLIP_B3],
            [block("items", ["item", "value"], "Slip", "B3")],
            'writes the table items from B3 on "Slip" over B3, which is written already',
        ),
        (
            [cell("quote_details.insured", "Slip", "C3", "A900")],
            [ITEMS_A12],
            'writes the table items from A12 on "Slip" over A900, which is written already',
        ),
        (
            [],
            [ITEMS_A12, block("layers", ["layer"], "Slip", "B2")],
            'writes the table layers from B2 on "Slip" over the table items from A12',
        ),
        (
            [],
            [ITEMS_A12, block("items", ["value"], "Slip", "A900")],
            'writes the table items from A900 on "Slip" over the table items from A12',
        ),
    ],
)
def test_each_problem_of_a_block_is_named_and_refuses_the_export(
    cells: list[dict[str, str]], blocks: list[dict[str, Any]], problem: str
) -> None:
    form = with_blocks(*blocks, cells=tuple(cells))
    spec = with_own_tables(spec_of(form))

    assert cells_problems(spec, spec.pages[0].sections[0].widgets[1].target) == [problem]
    with pytest.raises(ExportRefusedError) as refused:
        export(form, ITEMS_PRICED)
    assert refused.value.message == f'Export "Slip" cannot be written: it {problem}.'


@pytest.mark.parametrize(
    ("cells", "blocks"),
    [
        # Above a block, or beside it, a value or a label is no part of it.
        ([cell("quote_details.insured", "Slip", "B11", "A11")], [ITEMS_A12]),
        ([cell("quote_details.insured", "Slip", "C900", "C12")], [ITEMS_A12]),
        # Blocks side by side, or of one address on two sheets.
        ([], [ITEMS_A12, block("layers", ["layer"], "Slip", "C12")]),
        ([], [ITEMS_A12, block("items", ["item", "value"], "Summary", "A12")]),
        # The last column a block may take is XFD.
        ([], [block("items", ["item", "value"], "Slip", "XFC1")]),
        # A block alone, no cell written beside it.
        ([], [ITEMS_A12]),
    ],
)
def test_a_block_beside_or_under_what_else_is_written_has_no_problem(
    cells: list[dict[str, str]], blocks: list[dict[str, Any]]
) -> None:
    form = with_blocks(*blocks, cells=tuple(cells))
    spec = with_own_tables(spec_of(form))

    assert cells_problems(spec, spec.pages[0].sections[0].widgets[1].target) == []


def test_a_block_s_problems_follow_the_cells_in_the_view_s_order() -> None:
    form = with_blocks(
        block("items", ["nope", "value", "value"], "History", "A0"),
        cells=(cell("policy.nope", "Slip", "B3"),),
    )
    spec = with_own_tables(spec_of(form))

    # The same list `cellsProblems` gives in the view (workbenchForm.test.ts).
    assert cells_problems(spec, spec.pages[0].sections[0].widgets[1].target) == [
        "writes policy.nope, which is no longer in the schema",
        "writes items.nope, which is no longer in the schema",
        "writes items.value more than once in its table",
        'writes to the sheet "History", which is a name Excel keeps for itself',
        'writes the table items to "A0" on "History", which is not a cell like B3',
    ]


def test_a_block_writes_its_rows_under_its_header_lined_up_by_index_not_place() -> None:
    form = with_blocks(block("items", ["item", "item_premium", "value"], "Slip", "B12"))

    _, data = export(form, ITEMS_PRICED)

    slip = load_workbook(io.BytesIO(data))["Slip"]
    # The header of the columns' labels, then a row for each typed row in order, each with
    # its own priced output, in the block's order of columns.
    assert values_of(slip, "B12:D14") == [
        ["Item", "Item premium", "Value"],
        [1, 10.0, 100.0],
        [2, 25.05, 250.5],
    ]
    assert slip["B12"].data_type == "s"
    assert slip["C13"].number_format == '"£"#,##0.00'
    # Nothing past its rows or its columns.
    assert values_of(slip, "B15:D15") == [[None, None, None]]
    assert values_of(slip, "A12:A14") == [[None], [None], [None]]
    assert values_of(slip, "E12:E14") == [[None], [None], [None]]


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("labels", [["Item", "Value"], [1, 100.0], [2, 250.5]]),
        ("names", [["item", "value"], [1, 100.0], [2, 250.5]]),
        ("none", [[1, 100.0], [2, 250.5], [None, None]]),
    ],
)
def test_a_block_is_headed_by_its_columns_labels_their_names_or_nothing(
    header: str, expected: list[list[Any]]
) -> None:
    form = with_blocks(block("items", ["item", "value"], "Slip", "A1", header))
    form["schema"]["tables"][3]["inputs"][0]["label"] = "=Item"

    _, data = export(form, ITEMS_PRICED)

    slip = load_workbook(io.BytesIO(data))["Slip"]
    if header == "labels":
        expected[0][0] = "=Item"
    assert values_of(slip, "A1:B3") == expected
    assert slip["A1"].data_type == ("s" if header != "none" else "n")


def test_a_block_of_a_one_row_table_writes_its_row_and_of_outputs_alone_its_priced_rows() -> None:
    form = with_blocks(
        block("policy", ["note", "limit"], "Summary", "E1"),
        block("pricing", ["premium", "rate"], "Summary", "H1", "names"),
        block("layers", ["layer_rate", "layer"], "Layers", "A1"),
    )

    _, data = export(form, ITEMS_PRICED)

    book = load_workbook(io.BytesIO(data))
    assert book.sheetnames == ["Summary", "Layers"]
    summary, layers = book["Summary"], book["Layers"]
    assert values_of(summary, "E1:F3") == [["Note", "Limit"], ["=1+1", 1e6], [None, None]]
    assert summary["E2"].data_type == "s"
    assert values_of(summary, "H1:I2") == [["premium", "rate"], [1234.5, 0.055]]
    assert values_of(layers, "A1:B4") == [
        ["Layer rate", "Layer"],
        [0.5, 1],
        [0.25, 2],
        [None, None],
    ]


def test_a_block_of_a_table_with_a_row_for_each_value_writes_each_value_s_row_in_order() -> None:
    form = with_blocks(
        block("perils", ["peril", "covered", "limit", "peril_premium"], "Perils", "A1")
    )
    form["schema"]["tables"].append(
        {
            "name": "perils",
            "rows": "many",
            "inputs": [
                column(
                    "peril",
                    index="values",
                    options=["Fire", "Flood", "Storm"],
                    options_source={"file": "perils.csv", "column": "peril"},
                ),
                column("covered", "bool"),
                column("limit", "float"),
            ],
            "outputs": [column("peril_premium", "float")],
        }
    )
    form["sample"]["perils"] = [{"peril": "Flood", "covered": True, "limit": "500"}]
    priced = [("Storm", 3.0), ("Fire", 1.0), ("Flood", 2.0)]
    tables = {
        **ITEMS_PRICED,
        "perils": [
            {
                "quote_reference": "12345",
                "quote_option": 1,
                "peril": name,
                "peril_premium": premium,
            }
            for name, premium in priced
        ],
    }

    _, data = export(form, tables)

    perils = load_workbook(io.BytesIO(data))["Perils"]
    # Every value's row, typed in or not, in the values' order, as pricing prices them,
    # each with the priced row of its value.
    assert values_of(perils, "A1:D5") == [
        ["Peril", "Covered", "Limit", "Peril premium"],
        ["Fire", False, None, 1.0],
        ["Flood", True, 500.0, 2.0],
        ["Storm", False, None, 3.0],
        [None, None, None, None],
    ]


def test_a_block_of_a_table_with_no_rows_writes_its_header_alone() -> None:
    form = with_blocks(block("items", ["item", "value"], "Slip", "A1"))
    form["sample"]["items"] = []

    _, data = export(form, PRICED)

    slip = load_workbook(io.BytesIO(data))["Slip"]
    assert values_of(slip, "A1:B2") == [["Item", "Value"], [None, None]]


def test_a_block_whose_rows_run_past_the_sheet_s_last_row_is_refused_naming_it() -> None:
    form = with_blocks(block("items", ["item"], "Slip", "A1048575"))

    with pytest.raises(ExportRefusedError) as refused:
        export(form, ITEMS_PRICED)

    assert refused.value.message == (
        'The table items has 2 rows, more than fit on "Slip" from A1048575 down: place it higher.'
    )
    # Its last row on the sheet's last is written.
    form = with_blocks(block("items", ["item"], "Slip", "A1048574"))
    _, data = export(form, ITEMS_PRICED)
    assert load_workbook(io.BytesIO(data))["Slip"]["A1048576"].value == 2


def test_a_block_s_value_not_of_its_column_s_type_is_refused_naming_the_field() -> None:
    form = with_blocks(block("items", ["item_premium"], "Slip", "A1"))
    tables = copy.deepcopy(ITEMS_PRICED)
    tables["items"][0]["item_premium"] = "lots"

    with pytest.raises(ExportRefusedError) as refused:
        export(form, tables)

    assert refused.value.message == (
        "items.item_premium is 'lots', not 'float': price the sample again."
    )


def test_a_cell_s_problems_are_named_in_the_view_s_order() -> None:
    form = with_cells(cell("policy.nope", "History", "B03", "x"))
    spec = with_own_tables(spec_of(form))

    widget = spec.pages[0].sections[0].widgets[1]
    # The same list `cellsProblems` gives in the view (workbenchForm.test.ts).
    assert cells_problems(spec, widget.target) == [
        "writes policy.nope, which is no longer in the schema",
        'writes to the sheet "History", which is a name Excel keeps for itself',
        'writes to "B03" on "History", which is not a cell like B3',
        'writes the label of policy.nope to "x" on "History", which is not a cell like B3',
    ]


@pytest.mark.parametrize("blank", ["", " "])
def test_a_label_cell_left_blank_writes_no_label(blank: str) -> None:
    form = with_cells(cell("quote_details.insured", "Slip", "B3", blank))
    spec = with_own_tables(spec_of(form))

    assert cells_problems(spec, spec.pages[0].sections[0].widgets[1].target) == []
    _, data = export(form)
    slip = load_workbook(io.BytesIO(data))["Slip"]
    assert [[value for value in row if value is not None] for row in slip.values] == [
        [],
        [],
        ["Acme Ltd"],
    ]


def test_one_label_cell_on_two_sheets_is_two_cells() -> None:
    form = with_cells(
        cell("quote_details.insured", "Slip", "B3", "A3"),
        cell("policy.note", "Summary", "B3", "A3"),
    )
    spec = with_own_tables(spec_of(form))

    assert cells_problems(spec, spec.pages[0].sections[0].widgets[1].target) == []


def test_a_label_cell_holds_its_column_s_name_as_text() -> None:
    form = with_cells(
        cell("quote_details.insured", "Slip", "B3", "A3"),
        cell("policy.limit", "Slip", "B4", "A4"),
        cell("pricing.premium", "Slip", "B5", "A5"),
        cell("policy.note", "Slip", "B6", "C6"),
    )
    tables = form["schema"]["tables"]
    tables[1]["inputs"][0]["label"] = "Sum insured"
    tables[1]["inputs"][2]["label"] = "=Total"

    _, data = export(form)

    slip = load_workbook(io.BytesIO(data))["Slip"]
    # The column's name as the schema holds it, whatever label the sheets give it; text.
    assert [(slip[at].value, slip[at].data_type) for at in ("A3", "A4", "A5", "C6")] == [
        ("insured", "s"),
        ("limit", "s"),
        ("premium", "s"),
        ("note", "s"),
    ]
    # Each value in its own cell beside its label.
    assert (slip["B3"].value, slip["B4"].value, slip["B5"].value) == ("Acme Ltd", 1e6, 1234.5)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert "<f>" not in archive.read("xl/worksheets/sheet1.xml").decode("utf-8")


def test_a_cell_s_own_label_is_written_in_place_of_its_column_s_name_as_text() -> None:
    form = with_cells(
        cell("quote_details.insured", "Slip", "B3", "A3", label="Name of assured"),
        cell("policy.limit", "Slip", "B4", "A4", label="=Total"),
        # Blank is none of its own: its column's name.
        cell("pricing.premium", "Slip", "B5", "A5", label=" "),
        # A label with no label cell is written nowhere.
        cell("policy.note", "Slip", "B6", "", label="Notes"),
    )

    _, data = export(form)

    slip = load_workbook(io.BytesIO(data))["Slip"]
    assert [(slip[at].value, slip[at].data_type) for at in ("A3", "A4", "A5")] == [
        ("Name of assured", "s"),
        ("=Total", "s"),
        ("premium", "s"),
    ]
    assert "Notes" not in [value for row in slip.values for value in row]
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert "<f>" not in archive.read("xl/worksheets/sheet1.xml").decode("utf-8")


@pytest.mark.parametrize(
    ("label", "message"),
    [
        (
            "bell\x07",
            "The label of policy.limit holds a character Excel cannot hold in a cell, such as a "
            "control character: take it out of the Export's settings.",
        ),
        (
            "x" * (CELL_TEXT_LIMIT + 1),
            "The label of policy.limit is 32,768 characters long; an Excel cell holds at most "
            "32,767: shorten it in the Export's settings.",
        ),
    ],
    ids=["control-character", "too-long"],
)
def test_a_cell_s_own_label_excel_cannot_hold_is_refused_naming_the_export_s_settings(
    label: str, message: str
) -> None:
    form = with_cells(cell("policy.limit", "Slip", "B4", "A4", label=label))

    with pytest.raises(ExportRefusedError) as refused:
        export(form)

    assert refused.value.message == message


@pytest.mark.parametrize(
    ("name", "label", "expected"),
    [
        ("sum_insured", "", "Sum insured"),
        ("a__b", "", "A b"),
        ("_x_", "", "X"),
        ("sum_Insured", "", "Sum Insured"),
        ("premium", "", "Premium"),
        ("premium", "Annual premium", "Annual premium"),
    ],
)
def test_a_column_s_label_is_its_own_else_its_name_made_readable(
    name: str, label: str, expected: str
) -> None:
    # The same cases as `readableName` in the view (workbenchForm.test.ts).
    assert column_label(SchemaColumn(name=name, label=label)) == expected


def test_a_label_holding_a_character_excel_cannot_hold_is_refused_naming_it() -> None:
    # A block's header of labels writes a label; a cell's label cell writes a name.
    form = with_blocks(block("policy", ["note"], "Slip", "A1"))
    form["schema"]["tables"][1]["inputs"][2]["label"] = "bell\x07"

    with pytest.raises(ExportRefusedError) as refused:
        export(form)

    assert refused.value.message == (
        "The label of policy.note holds a character Excel cannot hold in a cell, such as a "
        "control character: take it out of the column's label in the schema."
    )


def test_a_cell_at_excel_s_last_address_on_a_sheet_of_the_longest_name_is_written() -> None:
    name = "S" * 31
    form = with_cells(cell("quote_details.insured", name, "XFD1048576"))

    _, data = export(form)

    assert load_workbook(io.BytesIO(data))[name]["XFD1048576"].value == "Acme Ltd"


def test_a_priced_mta_is_exported_with_what_it_charges_and_refused_once_its_version_changes() -> (
    None
):
    """The version an MTA changes is part of what was priced, and none of it is written; what the
    MTA charges is in the columns a saved quote holds it in."""
    form = with_cells(
        cell("policy.limit", "Slip", "B2"),
        cell("transaction_details.premium_charged", "Slip", "B3"),
        cell("transaction_details.total_charged", "Slip", "B4"),
        cell("transaction_details.premium_override", "Slip", "B5"),
    )
    changes = {"transaction_type": "mta", "effective_date": "2026-08-08"}
    form["sample"]["transaction_details"] = [{**changes, "premium_override": "-12.5"}]
    form["previous"] = {"inputs": {"policy": {"limit": 5.0}}, "charges": []}
    priced = priced_sample(form)
    charged = charged_amounts(charge_of(-12.5, None))

    _, data = preview_export(spec_of(form), EXPORT_ID, priced, PRICED, charged)

    slip = load_workbook(io.BytesIO(data))["Slip"]
    assert [slip[at].value for at in ("B2", "B3", "B4", "B5")] == [1_000_000, -12.5, None, -12.5]
    form["previous"]["inputs"]["policy"]["limit"] = 6.0
    with pytest.raises(StaleExportError):
        preview_export(spec_of(form), EXPORT_ID, priced, PRICED, charged)


def _mta(form: dict[str, Any], held: dict[str, Any], **typed: list[dict[str, Any]]) -> None:
    """Makes *form*'s sample an MTA of a policy holding *held*, with *typed* on its sheets."""
    entry = {"transaction_type": "mta", "effective_date": "2026-08-08"}
    form["sample"].update(typed, transaction_details=[entry])
    form["previous"] = {"inputs": held, "charges": []}


def test_an_mta_is_exported_with_each_row_of_its_policy_whatever_its_sheets_show_of_it() -> None:
    """All one shows is an unticked box, which makes no row of a quote, once the field typed on it
    has been taken off the form."""
    form = with_blocks(block("items", ["item", "hired", "item_premium"], "Slip", "A1", "none"))
    form["schema"]["tables"][3]["inputs"][1:] = [column("hired", "bool")]
    held = [{"item": 1, "value": 9.0, "hired": False}, {"item": 2, "value": 9.0, "hired": True}]
    _mta(form, {"items": held}, items=[{"hired": False}, {"hired": True}])

    _, data = export(form, ITEMS_PRICED)

    assert written(data)["Slip"] == [(1, False, 10.0), (2, True, 25.05)]


def test_an_mta_is_stale_once_a_condition_hides_more_or_less_of_its_policy() -> None:
    """Its sheets hide the secret either way, and send the same."""
    form = copy.deepcopy(FORM)
    form["pages"][0]["sections"][0]["widgets"].append(collection("policy", "limit", "sprinklered"))
    policy = {"limit": 5.0, "sprinklered": False, "secret": "hush"}
    _mta(form, {"policy": policy}, policy=[{**policy, "limit": "5", "sprinklered": True}])
    priced = priced_sample(form)
    # Hidden by the tick, which so takes it off the policy.
    assert "secret" not in priced["policy"]

    high = {"table": "policy", "column": "limit", "op": "at_least", "values": ["10"]}
    form["pages"][0]["sections"][0]["widgets"][0]["show_when"]["conditions"] = [high]
    assert priced_sample(form)["policy"]["secret"] == "hush"
    with pytest.raises(StaleExportError):
        preview_export(spec_of(form), EXPORT_ID, priced, PRICED, CHARGED)


def test_a_sample_other_than_the_one_priced_is_refused_as_stale() -> None:
    priced = priced_sample(FORM)
    priced["quote_details"]["insured"] = "Someone else"

    with pytest.raises(StaleExportError) as stale:
        preview_export(spec_of(FORM), EXPORT_ID, priced, PRICED, CHARGED)

    assert stale.value.message == (
        "The sample changed after it was priced: export once it is priced again."
    )


@pytest.mark.parametrize(
    ("component", "message"),
    [
        (
            "w_csv",
            "csv is not an Export to an Excel workbook of cells, the only export that runs.",
        ),
        (
            "w_secret",
            "secret is not an Export to an Excel workbook of cells, the only export that runs.",
        ),
        ("w_gone", "The form has no component 'w_gone' to export."),
    ],
)
def test_a_component_that_is_not_an_export_of_cells_is_refused(
    component: str, message: str
) -> None:
    with pytest.raises(ExportRefusedError) as refused:
        preview_export(spec_of(FORM), component, priced_sample(FORM), PRICED, CHARGED)

    assert refused.value.message == message


def test_a_priced_value_not_of_its_column_s_type_is_refused_naming_the_field() -> None:
    tables = {"pricing": [{**PRICED["pricing"][0], "premium": "lots"}]}

    with pytest.raises(ExportRefusedError) as refused:
        export(FORM, tables)

    assert (
        refused.value.message == "pricing.premium is 'lots', not 'float': price the sample again."
    )


def test_an_output_with_no_priced_row_is_left_empty() -> None:
    _, data = export(FORM, {})

    assert load_workbook(io.BytesIO(data))["Summary"]["C2"].value is None


def test_text_holding_a_character_excel_cannot_hold_is_refused_naming_the_field() -> None:
    form = copy.deepcopy(FORM)
    form["sample"]["policy"][0]["note"] = "bell\x07"

    with pytest.raises(ExportRefusedError) as refused:
        export(form)

    assert refused.value.message.startswith("policy.note holds a character Excel cannot hold")


def test_text_as_long_as_a_cell_holds_is_written_whole_and_longer_is_refused() -> None:
    # openpyxl would cut the longer text to the limit without a word.
    form = with_cells(cell("policy.note", "Slip", "A1"))
    form["sample"]["policy"][0]["note"] = "x" * CELL_TEXT_LIMIT
    _, data = export(form)
    assert load_workbook(io.BytesIO(data))["Slip"]["A1"].value == "x" * CELL_TEXT_LIMIT

    form["sample"]["policy"][0]["note"] = "x" * (CELL_TEXT_LIMIT + 1)
    with pytest.raises(ExportRefusedError) as refused:
        export(form)
    assert refused.value.message == (
        "policy.note is 32,768 characters long; an Excel cell holds at most 32,767: "
        "shorten it in the sample."
    )


def test_a_label_longer_than_a_cell_holds_is_refused_naming_it() -> None:
    form = with_blocks(block("policy", ["note"], "Slip", "A1"))
    form["schema"]["tables"][1]["inputs"][2]["label"] = "x" * (CELL_TEXT_LIMIT + 1)

    with pytest.raises(ExportRefusedError) as refused:
        export(form)

    assert refused.value.message.startswith("The label of policy.note is 32,768 characters long")


X_OR_BLANK = {"true": "X", "false": ""}
BLANK_OR_X = {"true": "", "false": "X"}
YES_OR_NO = {"true": "Yes", "false": "No"}


def ticked(field: str, sheet: str, address: str, text: dict[str, str] | None) -> dict[str, Any]:
    """A cell of *field* writing *text* for its tick; None for TRUE and FALSE."""
    return {**cell(field, sheet, address), "true_false": text}


def with_ticks(form: dict[str, Any]) -> dict[str, Any]:
    """*form* with two more ticks on the policy: one typed unticked, and one empty, which the
    sheets hide beside the secret while the policy is sprinklered."""
    inputs = form["schema"]["tables"][1]["inputs"]
    inputs += [column("alarmed", "bool"), column("flooded", "bool")]
    form["sample"]["policy"][0]["alarmed"] = False
    hiding = form["pages"][0]["sections"][0]["widgets"][0]
    hiding["fields"].append({"table": "policy", "column": "flooded"})
    return form


def test_a_tick_with_true_false_text_writes_that_text_an_empty_box_its_false_text() -> None:
    form = with_ticks(
        with_cells(
            ticked("policy.sprinklered", "Slip", "B1", X_OR_BLANK),
            ticked("policy.sprinklered", "Slip", "B2", BLANK_OR_X),
            ticked("policy.alarmed", "Slip", "B3", YES_OR_NO),
            ticked("policy.flooded", "Slip", "B4", YES_OR_NO),
            ticked("policy.flooded", "Slip", "B5", BLANK_OR_X),
            ticked("policy.sprinklered", "Slip", "B6", None),
            ticked("policy.flooded", "Slip", "B7", None),
        )
    )

    _, data = export(form)

    slip = load_workbook(io.BytesIO(data))["Slip"]
    # The text as text; a blank one, and an empty box with no text, an empty cell; an empty
    # box with text its False text; a tick with none TRUE or FALSE, as Excel writes one.
    assert [(slip[f"B{row}"].value, slip[f"B{row}"].data_type) for row in range(1, 8)] == [
        ("X", "s"),
        (None, "n"),
        ("No", "s"),
        ("No", "s"),
        ("X", "s"),
        (True, "b"),
        (None, "n"),
    ]


def test_a_block_s_true_false_text_writes_each_of_its_ticks_and_leaves_its_other_columns() -> None:
    form = with_blocks(
        {
            **block("items", ["item", "insured_item", "value"], "Slip", "A1"),
            "true_false": X_OR_BLANK,
        }
    )
    form["schema"]["tables"][3]["inputs"].append(column("insured_item", "bool"))
    form["sample"]["items"][0]["insured_item"] = True

    _, data = export(form, ITEMS_PRICED)

    slip = load_workbook(io.BytesIO(data))["Slip"]
    assert values_of(slip, "A1:C3") == [
        ["Item", "Insured item", "Value"],
        [1, "X", 100],
        [2, None, 250.5],
    ]
    assert slip["B2"].data_type == "s"


@pytest.mark.parametrize(
    ("cells", "blocks", "problem"),
    [
        (
            [ticked("policy.note", "Slip", "B3", X_OR_BLANK)],
            [],
            "writes policy.note with True/False text, but it is not a True/false column",
        ),
        (
            [],
            [{**block("items", ["item", "value"], "Slip", "A1"), "true_false": X_OR_BLANK}],
            "writes the table items with True/False text, but none of its columns is True/false",
        ),
        # A column the schema no longer holds is its own problem alone.
        (
            [ticked("policy.nope", "Slip", "B3", X_OR_BLANK)],
            [],
            "writes policy.nope, which is no longer in the schema",
        ),
        (
            [],
            [{**block("items", ["nope"], "Slip", "A1"), "true_false": X_OR_BLANK}],
            "writes items.nope, which is no longer in the schema",
        ),
    ],
)
def test_true_false_text_where_no_tick_takes_it_is_a_problem_named_as_the_view_names_it(
    cells: list[dict[str, Any]], blocks: list[dict[str, Any]], problem: str
) -> None:
    form = with_blocks(*blocks, cells=tuple(cells))
    spec = with_own_tables(spec_of(form))

    # The same words `cellsProblems` gives in the view (workbenchForm.test.ts).
    assert cells_problems(spec, spec.pages[0].sections[0].widgets[1].target) == [problem]


def test_true_false_text_follows_its_cell_s_column_problems_and_precedes_its_sheet_s() -> None:
    form = with_cells(ticked("policy.note", "History", "B3", X_OR_BLANK))
    spec = with_own_tables(spec_of(form))

    assert cells_problems(spec, spec.pages[0].sections[0].widgets[1].target) == [
        "writes policy.note with True/False text, but it is not a True/false column",
        'writes to the sheet "History", which is a name Excel keeps for itself',
    ]


def test_true_false_text_excel_cannot_hold_is_refused_naming_the_export_s_settings() -> None:
    form = with_cells(ticked("policy.sprinklered", "Slip", "B3", {"true": "X\x01", "false": ""}))

    with pytest.raises(ExportRefusedError) as refused:
        export(form)

    assert refused.value.message == (
        "The True/False text of policy.sprinklered holds a character Excel cannot hold in a "
        "cell, such as a control character: take it out of the Export's settings."
    )


def emptied(field: str, sheet: str, address: str, text: str) -> dict[str, Any]:
    """A cell of *field* writing *text* where its value is empty."""
    return {**cell(field, sheet, address), "empty_text": text}


def test_an_empty_value_takes_its_cell_s_empty_text_as_text_and_a_filled_one_its_value() -> None:
    form = with_cells(
        # Nothing typed, an input the sheets hide, an output pricing did not give and text
        # that is blank.
        emptied("policy.vehicles", "Slip", "B1", "Not Covered"),
        emptied("policy.secret", "Slip", "B2", "=None"),
        emptied("pricing.band", "Slip", "B3", "Not Covered"),
        emptied("pricing.grade", "Slip", "B4", "Not Covered"),
        # A value, and a 0, are written as they are.
        emptied("policy.limit", "Slip", "B5", "Not Covered"),
        emptied("pricing.rate", "Slip", "B6", "Not Covered"),
        # A blank text is none, as no text is: the cell is left empty.
        emptied("policy.vehicles", "Slip", "B7", " "),
        cell("policy.vehicles", "Slip", "B8"),
    )
    form["schema"]["tables"][2]["outputs"].append(column("grade"))
    tables = {"pricing": [{**PRICED["pricing"][0], "rate": 0.0, "grade": " \ufeff "}]}

    _, data = export(form, tables)

    slip = load_workbook(io.BytesIO(data))["Slip"]
    assert [(slip[f"B{row}"].value, slip[f"B{row}"].data_type) for row in range(1, 9)] == [
        ("Not Covered", "s"),
        ("=None", "s"),
        ("Not Covered", "s"),
        ("Not Covered", "s"),
        (1000000, "n"),
        (0, "n"),
        (None, "n"),
        (None, "n"),
    ]
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert "<f>" not in archive.read("xl/worksheets/sheet1.xml").decode("utf-8")


def test_a_block_column_s_empty_text_is_written_down_its_column_alone() -> None:
    form = with_blocks(
        {
            **block("items", ["item", "value", "item_premium"], "Slip", "A1"),
            "column_texts": [
                {"column": "value", "empty_text": "Not Covered"},
                {"column": "item_premium", "empty_text": "TBC"},
            ],
        }
    )
    # The second item has no value, and pricing gives the first alone.
    form["schema"]["tables"][3]["inputs"].append(column("make"))
    form["sample"]["items"] = [{"value": "100", "make": "A"}, {"make": "B"}]
    tables = {**PRICED, "items": [ITEMS_PRICED["items"][1]]}

    _, data = export(form, tables)

    slip = load_workbook(io.BytesIO(data))["Slip"]
    assert values_of(slip, "A1:C3") == [
        ["Item", "Value", "Item premium"],
        [1, 100, 10],
        [2, "Not Covered", "TBC"],
    ]
    assert [slip[at].data_type for at in ("B2", "B3", "C3")] == ["n", "s", "s"]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (
            "bell\x07",
            "The text of policy.vehicles when empty holds a character Excel cannot hold in a "
            "cell, such as a control character: take it out of the Export's settings.",
        ),
        (
            "x" * (CELL_TEXT_LIMIT + 1),
            "The text of policy.vehicles when empty is 32,768 characters long; an Excel cell "
            "holds at most 32,767: shorten it in the Export's settings.",
        ),
    ],
    ids=["control-character", "too-long"],
)
def test_an_empty_text_excel_cannot_hold_is_refused_naming_the_export_s_settings(
    text: str, message: str
) -> None:
    form = with_cells(emptied("policy.vehicles", "Slip", "B4", text))

    with pytest.raises(ExportRefusedError) as refused:
        export(form)

    assert refused.value.message == message


@pytest.mark.parametrize(
    ("cells", "blocks", "problem"),
    [
        (
            [emptied("policy.sprinklered", "Slip", "B3", "None")],
            [],
            "writes policy.sprinklered with a text for when it is empty, but it is a "
            "True/false column",
        ),
        # Of a block's columns with an empty text, the True/false one alone.
        (
            [],
            [
                {
                    **block("items", ["item", "insured_item"], "Slip", "A1"),
                    "column_texts": [
                        {"column": "item", "empty_text": "None"},
                        {"column": "insured_item", "empty_text": "None"},
                    ],
                }
            ],
            "writes items.insured_item with a text for when it is empty, but it is a "
            "True/false column",
        ),
        # A column the schema no longer holds is its own problem alone.
        (
            [emptied("policy.nope", "Slip", "B3", "None")],
            [],
            "writes policy.nope, which is no longer in the schema",
        ),
        (
            [],
            [
                {
                    **block("items", ["nope", "insured_item"], "Slip", "A1"),
                    "column_texts": [{"column": "insured_item", "empty_text": "None"}],
                }
            ],
            "writes items.nope, which is no longer in the schema",
        ),
    ],
)
def test_an_empty_text_on_a_true_false_column_is_a_problem_named_as_the_view_names_it(
    cells: list[dict[str, Any]], blocks: list[dict[str, Any]], problem: str
) -> None:
    form = with_blocks(*blocks, cells=tuple(cells))
    form["schema"]["tables"][3]["inputs"].append(column("insured_item", "bool"))
    spec = with_own_tables(spec_of(form))

    # The same words `cellsProblems` gives in the view (workbenchForm.test.ts).
    assert cells_problems(spec, spec.pages[0].sections[0].widgets[1].target) == [problem]

    with pytest.raises(ExportRefusedError):
        export(form)


def test_an_empty_text_on_a_tick_follows_its_true_false_text_s_place_and_precedes_its_sheet_s() -> (
    None
):
    form = with_cells(emptied("policy.sprinklered", "History", "B3", "None"))
    spec = with_own_tables(spec_of(form))

    assert cells_problems(spec, spec.pages[0].sections[0].widgets[1].target) == [
        "writes policy.sprinklered with a text for when it is empty, but it is a True/false column",
        'writes to the sheet "History", which is a name Excel keeps for itself',
    ]


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("labels", [["Item", "=Sum"], [1, 100]]),
        ("names", [["item", "=Sum"], [1, 100]]),
        ("none", [[1, 100], [2, 250.5]]),
    ],
)
def test_a_block_column_s_own_label_heads_it_over_labels_and_names_and_not_under_none(
    header: str, expected: list[list[Any]]
) -> None:
    form = with_blocks(
        {
            **block("items", ["item", "value"], "Slip", "A1", header),
            "column_texts": [{"column": "value", "label": "=Sum"}],
        }
    )

    _, data = export(form, ITEMS_PRICED)

    slip = load_workbook(io.BytesIO(data))["Slip"]
    assert values_of(slip, "A1:B2") == expected
    assert slip["B1"].data_type == ("s" if header != "none" else "n")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert "<f>" not in archive.read("xl/worksheets/sheet1.xml").decode("utf-8")


def test_a_block_column_s_own_label_excel_cannot_hold_is_refused_naming_the_export_s_settings() -> (
    None
):
    form = with_blocks(
        {
            **block("items", ["item"], "Slip", "A1"),
            "column_texts": [{"column": "item", "label": "bell\x07"}],
        }
    )

    with pytest.raises(ExportRefusedError) as refused:
        export(form, ITEMS_PRICED)

    assert refused.value.message == (
        "The label of items.item holds a character Excel cannot hold in a cell, such as a "
        "control character: take it out of the Export's settings."
    )


def test_the_file_name_writes_each_character_a_file_name_cannot_hold_as_an_underscore() -> None:
    form = copy.deepcopy(FORM)
    form["sample"]["quote_details"][0]["insured"] = 'Acme/Ltd: "UK" <a|b>?*\\'

    file_name, _ = export(form)

    assert file_name == "Acme_Ltd_ _UK_ _a_b____ 12345-1.xlsx"


#: A whole number past what JSON holds exactly, which the wire carries as text.
HUGE = 2**53 + 1


def test_a_whole_number_past_what_json_holds_exactly_is_written_whole_as_its_digits() -> None:
    form = with_cells(cell("policy.vehicles", "Slip", "A1"), cell("pricing.band", "Slip", "A2"))
    form["sample"]["policy"][0]["vehicles"] = str(HUGE)
    tables = {"pricing": [{**PRICED["pricing"][0], "band": str(HUGE)}]}

    # The sample priced, as the wire carries it, holds the number as text.
    assert priced_sample(form)["policy"]["vehicles"] == str(HUGE)
    _, data = export(form, tables)

    # Excel's numbers are doubles, which cannot hold it: its digits are written as text.
    slip = load_workbook(io.BytesIO(data))["Slip"]
    assert [(slip[at].value, slip[at].data_type) for at in ("A1", "A2")] == [(str(HUGE), "s")] * 2


def test_a_file_name_says_each_detail_as_text() -> None:
    details = {
        "is_renewal": True,
        "lapsed": False,
        "inception_date": datetime.date(2026, 11, 12),
        "quote_option": 2,
        "share": 0.5,
        "limit": 3.0,
        "broker": None,
    }

    named = export_file_name(
        "{is_renewal}-{lapsed}-{inception_date}-{quote_option}-{share}-{limit}-{broker}", details
    )

    assert named == "true-false-20261112-2-0.5-3-.xlsx"


def test_a_file_name_writes_the_quotes_own_date_without_dashes() -> None:
    form = with_cells(
        SLIP_B3, cell("policy.note", "Slip", "B4"), file_name="{insured}_{inception_date}"
    )

    named, _ = export(form)

    assert named == "Acme Ltd_20261112.xlsx"


def test_a_file_name_blank_for_the_quote_is_refused() -> None:
    form = with_cells(SLIP_B3, cell("policy.note", "Slip", "B4"), file_name="{broker}")

    with pytest.raises(ExportRefusedError) as refused:
        export(form)

    assert refused.value.message == (
        'The file name "{broker}" is blank for this quote: fill in what it names, or give it '
        "text of its own."
    )


# ---------------------------------------------------------------------------
# The route
# ---------------------------------------------------------------------------


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    use_project(tmp_path)
    enable(tmp_path)
    write_form(tmp_path, FORM)
    return tmp_path


def client() -> TestClient:
    application = FastAPI()
    install_failure_answers(application)
    application.include_router(router)
    return TestClient(application)


def body(form: dict[str, Any] = FORM, **changed: Any) -> dict[str, Any]:
    return {
        "form": form,
        "component": EXPORT_ID,
        "priced": priced_sample(form),
        "tables": PRICED,
        "charge": CHARGED.model_dump(mode="json"),
        **changed,
    }


@pytest.mark.usefixtures("project")
def test_the_route_answers_the_workbook_named_by_its_file_name_outside_ascii_too() -> None:
    form = copy.deepcopy(FORM)
    form["sample"]["quote_details"][0]["insured"] = "Café"

    response = client().post("/api/workbench/export", json=body(form))

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == XLSX_MEDIA_TYPE
    assert response.headers["content-disposition"] == (
        "attachment; filename=\"Caf_ 12345-1.xlsx\"; filename*=UTF-8''Caf%C3%A9%2012345-1.xlsx"
    )
    assert load_workbook(io.BytesIO(response.content))["Slip"]["B3"].value == "Café"


@pytest.mark.usefixtures("project")
def test_the_route_answers_a_refusal_422_and_a_stale_sample_409() -> None:
    refused = client().post("/api/workbench/export", json=body(component="w_csv"))
    stale = client().post(
        "/api/workbench/export",
        json=body(priced={**priced_sample(FORM), "policy": {"note": "changed"}}),
    )

    assert refused.status_code == 422
    assert refused.json()["detail"].startswith("csv is not an Export to an Excel workbook")
    assert stale.status_code == 409
    assert stale.json()["detail"].startswith("The sample changed after it was priced")


def checked_form() -> dict[str, Any]:
    """FORM with rules to check, two items typed, and an Export writing each detail the quote
    store keeps alone: a required count of vehicles; a required secret, which the sheets hide
    while the policy is sprinklered, its tick now on a sheet, as a condition's column must
    be to hold; a validation the price fills, and one on each item."""
    form = with_blocks(
        {
            **block(
                "quote_details", ["quote_reference", "validation_passed"], "Details", "A1", "names"
            ),
            "true_false": YES_OR_NO,
        },
        cells=(
            ticked("quote_details.validation_passed", "Slip", "B1", None),
            ticked("quote_details.validation_passed", "Slip", "B2", YES_OR_NO),
            cell("quote_details.stage", "Slip", "B3"),
            cell("quote_details.assignee", "Slip", "B4"),
            ticked("quote_details.archived", "Slip", "B5", YES_OR_NO),
            cell("quote_details.modified_date", "Slip", "B6"),
            cell("quote_details.modified_by", "Slip", "B7"),
            cell("quote_details.haute_version", "Slip", "B8"),
        ),
    )
    target_of(form)["file_name"] = "{quote_reference} {validation_passed}"
    form["pages"][0]["sections"][0]["widgets"].append(collection("policy", "sprinklered"))
    tables = form["schema"]["tables"]
    policy = {held["name"]: held for held in tables[1]["inputs"]}
    policy["vehicles"]["required"] = True
    policy["secret"]["required"] = True
    tables[2]["outputs"].append(column("premium_ok", "bool", validation=True))
    tables[3]["outputs"].append(column("item_ok", "bool", validation=True))
    form["sample"]["policy"][0]["vehicles"] = "3"
    return form


def checked_price(
    *, premium_ok: bool = True, second_item_ok: bool = True
) -> dict[str, list[dict[str, Any]]]:
    """What pricing :func:`checked_form`'s sample gives, the second item's row first."""
    second, first = ITEMS_PRICED["items"]
    return {
        "transaction_details": [AMOUNTS],
        "pricing": [{**PRICED["pricing"][0], "premium_ok": premium_ok}],
        "items": [{**second, "item_ok": second_item_ok}, {**first, "item_ok": True}],
    }


def as_typed(sample: dict[str, Any]) -> None:
    """The sample as :func:`checked_form` types it: sprinklered, so its secret hides."""


def without_vehicles(sample: dict[str, Any]) -> None:
    del sample["policy"][0]["vehicles"]


def with_the_secret_shown_and_empty(sample: dict[str, Any]) -> None:
    sample["policy"][0]["sprinklered"] = False
    del sample["policy"][0]["secret"]


@pytest.mark.usefixtures("project")
@pytest.mark.parametrize(
    ("typed", "price", "passed"),
    [
        (as_typed, checked_price(), True),
        (without_vehicles, checked_price(), False),
        (with_the_secret_shown_and_empty, checked_price(), False),
        (as_typed, checked_price(premium_ok=False), False),
        (as_typed, checked_price(second_item_ok=False), False),
    ],
    ids=[
        "every check passed, a hidden input's rule unchecked",
        "a required input left empty",
        "a required input shown once its sheet shows, and empty",
        "a validation the price fails",
        "a validation one row of a many-row table fails",
    ],
)
def test_preview_writes_validation_passed_as_its_checks_come_to_and_no_other_detail_the_app_sets(
    typed: Any, price: dict[str, list[dict[str, Any]]], passed: bool
) -> None:
    form = checked_form()
    typed(form["sample"])

    response = client().post("/api/workbench/export", json=body(form, tables=price))

    assert response.status_code == 200, response.text
    named = "true" if passed else "false"
    assert response.headers["content-disposition"].startswith(
        f'attachment; filename="12345 {named}.xlsx"'
    )
    book = load_workbook(io.BytesIO(response.content))
    text = "Yes" if passed else "No"
    # The tick as Excel writes one, then as its text; the other details the store keeps
    # alone empty, as Preview's sheets show them, an empty box with text its False text.
    assert [book["Slip"][f"B{row}"].value for row in range(1, 9)] == [
        passed,
        text,
        None,
        None,
        "No",
        None,
        None,
        None,
    ]
    assert values_of(book["Details"], "A1:B2") == [
        ["quote_reference", "validation_passed"],
        ["12345", text],
    ]


VALIDATION_B1 = ticked("quote_details.validation_passed", "Slip", "B1", None)


def test_preview_checks_a_default_as_its_sheets_hold_it_though_it_is_no_typing() -> None:
    form = with_cells(VALIDATION_B1)
    vehicles = form["schema"]["tables"][1]["inputs"][3]
    vehicles.update(required=True, default_value="3")
    # A new quote's default alone: nothing typed, so the sample priced is empty.
    form["sample"] = {"policy": [{"vehicles": "3"}]}
    assert priced_sample(form) == {}

    _, data = export(form, {**PRICED, "transaction_details": [AMOUNTS]})

    assert load_workbook(io.BytesIO(data))["Slip"]["B1"].value is True


def test_a_value_not_of_its_type_is_refused_in_a_column_no_cell_writes() -> None:
    form = with_cells(VALIDATION_B1)
    tables = {"pricing": [{**PRICED["pricing"][0], "band": "high"}]}

    with pytest.raises(ExportRefusedError) as refused:
        export(form, tables)

    assert refused.value.message == "pricing.band is 'high', not 'int': price the sample again."


@pytest.mark.usefixtures("project")
def test_a_range_a_form_written_by_hand_gives_text_or_a_date_fails_its_check_and_answers() -> None:
    form = with_cells(VALIDATION_B1, cell("policy.note", "Slip", "B2"))
    form["schema"]["tables"][0]["inputs"][1]["max"] = 5.0
    form["schema"]["tables"][1]["inputs"][2]["min"] = 1.0

    response = client().post("/api/workbench/export", json=body(form))

    assert response.status_code == 200, response.text
    slip = load_workbook(io.BytesIO(response.content))["Slip"]
    assert [slip["B1"].value, slip["B2"].value] == [False, "=1+1"]


def test_the_route_answers_404_while_the_workbench_is_not_enabled(tmp_path: Path) -> None:
    use_project(tmp_path)
    enable(tmp_path, table="")

    response = client().post("/api/workbench/export", json=body())

    assert response.status_code == 404
