"""The quote store's tables, derived from the form (specs/workbench): each schema table a SQL
table of its name and its columns' types, keyed by the quote's identity and, in a many-row
table, by its index under the project's name for it, with the store's own columns on
``quote_details`` alone and Haute's activity beside them."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import BigInteger, Boolean, Date, Double, String, Text

from haute._quote_store._schema import (
    ACTIVITY_TABLE,
    STORE_COLUMN_NAMES,
    STORE_COLUMNS,
    _named,
    store_schema,
    structure,
)
from haute._workbench_form import INDEX_TEXT_LENGTH, FormSpec, with_own_tables


def form(*tables: dict[str, Any]) -> FormSpec:
    return with_own_tables(
        FormSpec.model_validate(
            {
                "name": "motor",
                "schema": {"tables": list(tables)},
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
    )


def column(name: str, type_: str = "str", **rest: Any) -> dict[str, Any]:
    return {"name": name, "type": type_, **rest}


POLICY = {
    "name": "policy",
    "rows": "one",
    "inputs": [column("region"), column("drivers", "int"), column("start", "date")],
}
#: A table of inputs and outputs: each vehicle typed and its premium priced on its row.
VEHICLES = {
    "name": "vehicles",
    "rows": "many",
    "inputs": [
        column("vehicle", "int", index="numbered"),
        column("reg"),
        column("value", "float"),
        column("garaged", "bool"),
    ],
    "outputs": [column("vehicle_premium", "float")],
}
PREMIUM = {
    "name": "premium",
    "rows": "one",
    "outputs": [column("total_premium", "float")],
}
#: A table of outputs alone: its index, renamed, numbered in the pricing's order.
LAYERS = {
    "name": "layers",
    "rows": "many",
    "outputs": [
        column("layer_no", "int", index="numbered"),
        column("layer", "int"),
        column("layer_premium", "float"),
    ],
}
#: A table keyed by a typed Text index: each site named by the underwriter.
SITES = {
    "name": "sites",
    "rows": "many",
    "inputs": [column("site", index="typed"), column("value", "float")],
}


def test_each_schema_table_is_a_sql_table_of_its_name_and_its_columns_types() -> None:
    schema = store_schema(form(POLICY, VEHICLES, PREMIUM))

    assert [stored.table.name for stored in schema.tables] == [
        "quote_details",
        "transaction_amounts",
        "policy",
        "vehicles",
        "premium",
    ]
    policy = schema.by_name("policy").table
    assert [column.name for column in policy.columns] == [
        "quote_reference",
        "quote_option",
        "region",
        "drivers",
        "start",
    ]
    kinds = {column.name: type(column.type) for column in policy.columns}
    assert kinds == {
        "quote_reference": String,
        "quote_option": BigInteger,
        "region": Text,
        "drivers": BigInteger,
        "start": Date,
    }
    vehicles = schema.by_name("vehicles").table
    # A table of inputs and outputs is one SQL table, its inputs then its outputs.
    assert [column.name for column in vehicles.columns] == [
        "quote_reference",
        "quote_option",
        "vehicle",
        "reg",
        "value",
        "garaged",
        "vehicle_premium",
    ]
    assert {column.name: type(column.type) for column in vehicles.columns}["value"] is Double
    assert {column.name: type(column.type) for column in vehicles.columns}["garaged"] is Boolean
    # Every column of the project's own may be null, so a draft saves with it empty; the
    # identity and the index never are.
    assert [column.name for column in vehicles.columns if not column.nullable] == [
        "quote_reference",
        "quote_option",
        "vehicle",
    ]


def test_tables_are_keyed_by_the_quotes_identity_and_refer_to_its_details() -> None:
    schema = store_schema(form(POLICY, VEHICLES, PREMIUM, LAYERS))

    def key(name: str) -> list[str]:
        return [column.name for column in schema.by_name(name).table.primary_key.columns]

    assert key("quote_details") == ["quote_reference", "quote_option"]
    assert key("transaction_amounts") == ["quote_reference", "quote_option"]
    assert key("policy") == ["quote_reference", "quote_option"]
    # A many-row table is keyed by its index under its name, among its inputs or, in a table
    # of outputs alone, its outputs.
    assert key("vehicles") == ["quote_reference", "quote_option", "vehicle"]
    assert key("layers") == ["quote_reference", "quote_option", "layer_no"]
    assert key("premium") == ["quote_reference", "quote_option"]
    # A Text index is held to the length every engine keys a row by.
    sites = store_schema(form(SITES)).by_name("sites").table
    assert [column.name for column in sites.primary_key.columns] == [
        "quote_reference",
        "quote_option",
        "site",
    ]
    assert sites.c["site"].type.length == INDEX_TEXT_LENGTH
    for name in ("transaction_amounts", "policy", "vehicles", "premium", "layers"):
        [foreign] = schema.by_name(name).table.foreign_key_constraints
        assert [element.target_fullname for element in foreign.elements] == [
            "quote_details.quote_reference",
            "quote_details.quote_option",
        ]
    # Beside the form's tables, Haute's activity alone: nothing records the tables' shape.
    assert schema.activity.name == ACTIVITY_TABLE
    assert set(schema.metadata.tables) == {
        "quote_details",
        "transaction_amounts",
        "policy",
        "vehicles",
        "premium",
        "layers",
        ACTIVITY_TABLE,
    }


def test_sqlserver_text_index_primary_key_fits_its_complete_byte_budget() -> None:
    from sqlalchemy.dialects import mssql

    sites = store_schema(form(SITES)).by_name("sites").table
    reference = sites.c.quote_reference.type.dialect_impl(mssql.dialect())
    index = sites.c.site.type.dialect_impl(mssql.dialect())
    assert index.length == 366
    assert reference.length * 2 + 8 + index.length * 2 == 900


def test_quote_details_holds_the_forms_columns_then_the_stores_own() -> None:
    details = store_schema(form()).details.table
    names = [column.name for column in details.columns]

    assert names[:2] == ["quote_reference", "quote_option"]
    assert set(names[-len(STORE_COLUMN_NAMES) :]) == STORE_COLUMN_NAMES
    # The details the app sets on every write are never null.
    required = {column.name for column in details.columns if not column.nullable}
    assert {"stage", "assignee", "archived", "created_date", "modified_by"} <= required
    assert "quote_name" not in required and "insured" not in required


def test_a_tables_constraints_are_named_from_its_name_when_it_is_made() -> None:
    vehicles = store_schema(form(VEHICLES)).by_name("vehicles").table
    # Renamed, it is another table, made under its new name (READ-23).
    cars = store_schema(form({**VEHICLES, "name": "cars"})).by_name("cars").table

    assert vehicles.primary_key.name == _named("pk", "vehicles")
    assert [c.name for c in vehicles.foreign_key_constraints] == [_named("fk", "vehicles")]
    assert cars.primary_key.name == _named("pk", "cars")
    assert [c.name for c in cars.foreign_key_constraints] == [_named("fk", "cars")]


def test_no_table_but_quote_details_holds_a_column_of_the_stores_own() -> None:
    schema = store_schema(form(POLICY, VEHICLES, PREMIUM, LAYERS))

    # A many-row table's rows are numbered by its index, the form's column.
    holding = [
        stored.form.name
        for stored in schema.tables
        if STORE_COLUMN_NAMES & {column.name for column in stored.table.columns}
    ]
    assert holding == ["quote_details"]
    details = [column.name for column in schema.details.table.columns]
    assert details[-len(STORE_COLUMNS) :] == [name for name, _, _ in STORE_COLUMNS]


_INDEX, _REG, _VALUE, _GARAGED = VEHICLES["inputs"]
_PREMIUM = VEHICLES["outputs"][0]


@pytest.mark.parametrize(
    ("change", "differs"),
    [
        ({"name": "cars"}, True),
        ({"rows": "one", "inputs": [_REG, _VALUE, _GARAGED]}, True),
        ({"inputs": [_INDEX, _REG, _VALUE, _GARAGED, column("seats", "int")]}, True),
        ({"inputs": [_INDEX, _REG, {**_VALUE, "type": "int"}, _GARAGED]}, True),
        ({"outputs": [_PREMIUM, column("loading", "float")]}, True),
        # A column's label and rules decide nothing in the store.
        ({"inputs": [_INDEX, {**_REG, "label": "Registration"}, _VALUE, _GARAGED]}, False),
        ({"inputs": [_INDEX, _REG, {**_VALUE, "required": True}, _GARAGED]}, False),
        # Nor does its block: a table is one SQL table, its inputs then its outputs, so the
        # last input made the first output stays the column it was.
        ({"inputs": [_INDEX, _REG, _VALUE], "outputs": [_GARAGED, _PREMIUM]}, False),
    ],
)
def test_the_structure_records_what_decides_the_tables_and_nothing_else(
    change: dict[str, Any], differs: bool
) -> None:
    assert (structure(form(VEHICLES)) != structure(form({**VEHICLES, **change}))) is differs
