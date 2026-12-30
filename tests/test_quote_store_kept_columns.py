"""Saving a quote keeps its values in store columns the form no longer holds (READ-05), and no
quote is read or written on tables changed since the store opened.

Spec: specs/workbench/high-level.md, the quote store. A column leaves the form, the SQL
Haute writes keeps it, and each quote's rows carry their values in it (the ``$kept`` field)
so a save writes them back. Each test runs on SQLite and on each SQL Server or PostgreSQL
server the environment names (tests/_store_servers.py).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from haute._quote_store import (
    PricedOutputs,
    QuoteBook,
    QuoteStoreChangedError,
    QuoteValuesError,
    Source,
    open_book,
)
from haute._quote_store._catalogue import read_columns
from haute._quote_store._rows import KEPT_KEY, stored_inputs
from haute._quote_store._schema import column_type
from haute._workbench_change import Priced
from haute._workbench_export import quote_export
from haute._workbench_form import ColumnType, FormSpec, OptionsSource
from haute._workbench_transaction import TRANSACTION_NAME
from tests._store_servers import Target, backends, database
from tests._workbench_helpers import AMOUNTS, tables_form
from tests.test_quote_book import (
    ANA,
    FORM,
    HAUTE,
    RELEASE,
    Clock,
    bind,
    column,
    document,
    final_quote,
    make,
    op,
    policy_values,
    save,
    undo,
    values,
)
from tests.test_workbench_export import written


def _without(form: FormSpec, removed: dict[str, set[str]]) -> FormSpec:
    """*form* with the named columns of each table, by its name, removed."""
    tables = []
    for table in form.data_schema.tables:
        drop = removed.get(table.name, set())
        tables.append(
            table.model_copy(
                update={
                    "inputs": [c for c in table.inputs if c.name not in drop],
                    "outputs": [c for c in table.outputs if c.name not in drop],
                }
            )
        )
    schema = form.data_schema.model_copy(update={"tables": tables})
    return form.model_copy(update={"data_schema": schema})


#: The form after mileage left vehicles, telematics left policy and referred left premium.
NEW = _without(FORM, {"vehicles": {"mileage"}, "policy": {"telematics"}, "premium": {"referred"}})


@pytest.fixture(params=backends())
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Target]:
    with database(request.param, tmp_path) as target:
        yield target


def _open(store: Target, form: FormSpec) -> QuoteBook:
    return open_book(
        store.url,
        form,
        environment=store.environment,
        haute_version=HAUTE,
        clock=Clock(),
        sign_in=store.sign_in,
    )


def _vehicles(*mileages: str | None) -> list[dict[str, Any]]:
    return [
        {"reg": f"REG{index}", "value": "1000", **({"mileage": m} if m else {})}
        for index, m in enumerate(mileages, 1)
    ]


@pytest.fixture
def before(store: Target) -> tuple[str, int]:
    """A quote saved on the old form, its three vehicles' mileages 100, 200 and 300."""
    store.make(FORM)
    with _open(store, FORM) as book:
        quote = book.create(
            operation=op(),
            actor=ANA,
            at=book.now(),
            reference="K-1",
            values=values(
                vehicles=_vehicles("100", "200", "300"),
                policy=[{"region": "north", "drivers": "2", "telematics": True}],
            ),
        ).quote
        book.save(
            quote.reference,
            quote.option,
            operation=op(),
            version=quote.version,
            actor=ANA,
            values=values(
                vehicles=_vehicles("100", "200", "300"),
                policy=[{"region": "north", "drivers": "2", "telematics": True}],
            ),
            priced=PricedOutputs(RELEASE, Priced(document())),
            at=book.now(),
        )
    store.make(NEW, base=FORM)
    return quote.reference, quote.option


def _save(book: QuoteBook, identity: tuple[str, int], rows: Any, *, priced: bool = True) -> Any:
    quote = book.get(*identity)
    return book.save(
        *identity,
        operation=op(),
        version=quote.version,
        actor=ANA,
        values=rows,
        priced=PricedOutputs(RELEASE, Priced(document())) if priced else None,
        at=book.now(),
    )


def _mileages(store: Target) -> list[tuple[Any, ...]]:
    return store.read("SELECT reg, mileage FROM vehicles ORDER BY row_number")


def test_an_opened_quote_carries_its_kept_values_and_a_save_keeps_them(
    store: Target, before: tuple[str, int]
) -> None:
    with _open(store, NEW) as book:
        opened = book.read(*before)
        vehicles = opened.values["vehicles"]
        assert [json.loads(row[KEPT_KEY]) for row in vehicles] == [
            {"mileage": 100},
            {"mileage": 200},
            {"mileage": 300},
        ]
        assert json.loads(opened.values["policy"][0][KEPT_KEY]) == {"telematics": True}

        _save(book, before, opened.values)

    assert _mileages(store) == [("REG1", 100), ("REG2", 200), ("REG3", 300)]
    assert store.read("SELECT telematics FROM policy") in ([(True,)], [(1,)])


@pytest.mark.parametrize("deleted", [0, 1])
def test_deleting_a_row_keeps_each_remaining_rows_own_value(
    store: Target, before: tuple[str, int], deleted: int
) -> None:
    with _open(store, NEW) as book:
        rows = book.read(*before).values
        rows["vehicles"] = [row for i, row in enumerate(rows["vehicles"]) if i != deleted]
        saved = _save(book, before, rows)
        _save(book, before, saved.values)

    expected = [("REG1", 100), ("REG2", 200), ("REG3", 300)]
    del expected[deleted]
    assert _mileages(store) == expected


def test_an_inserted_row_holds_no_kept_value_and_the_others_keep_theirs(
    store: Target, before: tuple[str, int]
) -> None:
    with _open(store, NEW) as book:
        rows = book.read(*before).values
        rows["vehicles"].insert(1, {"reg": "NEW", "value": "500"})
        saved = _save(book, before, rows)
        _save(book, before, saved.values)

    assert _mileages(store) == [("REG1", 100), ("NEW", None), ("REG2", 200), ("REG3", 300)]


def test_a_row_left_holding_only_kept_values_stays_a_row(
    store: Target, before: tuple[str, int]
) -> None:
    """Its cells on the sheet emptied, a row still holds a value the form no longer shows,
    so a save keeps it: only deleting the row deletes that value."""
    with _open(store, NEW) as book:
        rows = book.read(*before).values
        rows["vehicles"][1] = {KEPT_KEY: rows["vehicles"][1][KEPT_KEY]}
        saved = _save(book, before, rows, priced=False)
        _save(book, before, saved.values, priced=False)

    assert _mileages(store) == [("REG1", 100), (None, 200), ("REG3", 300)]


def test_an_export_reads_all_a_quote_holds_in_the_forms_inputs(
    store: Target, before: tuple[str, int]
) -> None:
    """As a request holds a quote, with the details the store keeps alone and what it charges. A
    row left holding kept values alone is none of the form's."""
    with _open(store, NEW) as book:
        rows = book.read(*before).values
        rows["vehicles"][1] = {KEPT_KEY: rows["vehicles"][1][KEPT_KEY]}
        rows["policy"][0]["start"] = "2026-11-01"
        quote = book.get(*before)
        book.save(
            *before,
            operation=op(),
            version=quote.version,
            actor=ANA,
            values=rows,
            priced=PricedOutputs(RELEASE, Priced({TRANSACTION_NAME: AMOUNTS, **document()})),
            at=book.now(),
        )
        inputs = stored_inputs(NEW, book.read(*before).rows)

    assert inputs["policy"] == {"region": "north", "drivers": 2, "start": "2026-11-01"}
    assert inputs["vehicles"] == [
        {"row_number": number, "reg": f"REG{number}", "value": 1000.0, "garaged": False}
        for number in (1, 3)
    ]
    details = inputs["quote_details"]
    assert (details["quote_reference"], details["quote_option"]) == before
    assert (details["stage"], details["archived"]) == ("draft", False)
    assert (details["modified_date"], details["broker"]) == ("2026-10-30", None)
    assert inputs["transaction_details"]["total_charged"] == sum(AMOUNTS.values())


def test_an_export_writes_each_row_priced_whatever_a_release_since_has_left_of_it(
    store: Target,
) -> None:
    """The item, all that was typed on the first line, has been taken off the form, but the line
    was charged for. One left with nothing of the form's, typed or priced, is no row."""
    gear = {
        "name": "gear",
        "rows": "many",
        "inputs": [column("line", "int", index="numbered"), column("item"), column("note")],
        "outputs": [column("gear_premium", "float")],
    }
    document = tables_form([gear]).model_dump(mode="json", by_alias=True)
    block = {"table": "gear", "columns": ["line", "note", "gear_premium"]}
    schedule = {
        "id": "w_schedule",
        "name": "schedule",
        "type": "export",
        **{"x": 0, "y": 0, "w": 160, "h": 40},
        "label": "Schedule",
        "tables": [],
        "target": {
            "format": "excel_cells",
            "file_name": "schedule",
            "cells": [],
            "blocks": [{**block, "sheet": "Gear", "cell": "A1", "header": "none"}],
        },
    }
    document["pages"][0]["sections"][0]["widgets"] = [schedule]
    sold = FormSpec.model_validate(document)
    lines = {"gear": [{"item": "Winch"}, {"item": "Rope"}, {"item": "Crane", "note": "Spare"}]}
    premiums = [{"line": 1, "gear_premium": 100.0}, {"line": 3, "gear_premium": 50.0}]
    store.make(sold)
    with _open(store, sold) as book:
        quote = make(book, "K-3", values=lines)
        book.save(
            quote.reference,
            quote.option,
            operation=op(),
            version=quote.version,
            actor=ANA,
            values=lines,
            priced=PricedOutputs(RELEASE, Priced({"gear": premiums})),
            at=book.now(),
        )
    since = _without(sold, {"gear": {"item"}})
    store.make(since, base=sold)
    with _open(store, since) as book:
        opened = book.read(quote.reference, quote.option)

    inputs = stored_inputs(since, opened.rows)
    _, data = quote_export(since, "w_schedule", inputs, opened.outputs or {}, RELEASE)

    assert written(data)["Gear"] == [(1, None, 100), (3, "Spare", 50)]


def _by_reg(form: FormSpec, options: list[str]) -> FormSpec:
    """*form* with vehicles keyed by an index of values, reg, a row for each of *options*,
    in place of its numbered index."""
    tables = []
    for each in form.data_schema.tables:
        if each.name == "vehicles":
            inputs = [
                c.model_copy(
                    update={
                        "index": "values",
                        "options": options,
                        "options_source": OptionsSource(file="regs.csv", column="reg"),
                    }
                )
                if c.name == "reg"
                else c
                for c in each.inputs
                if c.index != "numbered"
            ]
            each = each.model_copy(update={"inputs": inputs})
        tables.append(each)
    return form.model_copy(
        update={"data_schema": form.data_schema.model_copy(update={"tables": tables})}
    )


def test_a_row_moved_to_its_values_place_takes_its_kept_value_with_it(store: Target) -> None:
    """An index of values puts the rows in the values' order; each row's kept value follows
    it, not the place it was opened in."""
    keyed = _by_reg(FORM, ["REG1", "REG2", "REG3"])
    store.make(keyed)
    with _open(store, keyed) as book:
        quote = book.create(
            operation=op(),
            actor=ANA,
            at=book.now(),
            reference="K-2",
            values=values(vehicles=_vehicles("100", "200", "300")),
        ).quote
    kept = _without(keyed, {"vehicles": {"mileage"}})
    store.make(kept, base=keyed)
    # The values reordered: a rule, not the tables' structure.
    reordered = _by_reg(kept, ["REG2", "REG1", "REG3"])
    identity = (quote.reference, quote.option)
    with _open(store, reordered) as book:
        opened = book.read(*identity).values
        assert [row["reg"] for row in opened["vehicles"]] == ["REG2", "REG1", "REG3"]
        saved = _save(book, identity, opened, priced=False)
        _save(book, identity, saved.values, priced=False)

    assert store.read("SELECT reg, mileage FROM vehicles ORDER BY reg") == [
        ("REG1", 100),
        ("REG2", 200),
        ("REG3", 300),
    ]
    # As an Export writes them, one whose value is no longer allowed after the rest.
    fewer = _by_reg(kept, ["REG3", "REG1"])
    with _open(store, fewer) as book:
        written_out = stored_inputs(fewer, book.read(*identity).rows)["vehicles"]
    assert [row["reg"] for row in written_out] == ["REG3", "REG1", "REG2"]


def test_an_export_writes_no_line_left_with_text_that_says_nothing_alone() -> None:
    """As a pipeline leaves one in an output that a release has made an input."""
    line = {"name": "line", "type": "int", "index": "numbered"}
    note = {"name": "note", "type": "str"}
    form = tables_form([{"name": "gear", "rows": "many", "inputs": [line, note]}])
    gear = [{"line": at, "note": said} for at, said in enumerate(("Aft", "", "  "), 1)]

    assert stored_inputs(form, {"gear": gear})["gear"] == gear[:1]


def test_an_mtas_rows_keep_their_kept_values_beside_a_row_it_has_none_of(store: Target) -> None:
    """The sheets give it a row for REG2, a value allowed since, above the row for REG3."""
    keyed = _by_reg(FORM, ["REG1", "REG3"])
    store.make(keyed)
    typed = policy_values()
    typed["vehicles"] = [
        {"reg": reg, "value": "1000", "mileage": mileage}
        for reg, mileage in (("REG1", "100"), ("REG3", "300"))
    ]
    with _open(store, keyed) as book:
        ready = save(book, make(book, "A-1", values=typed), values=typed)
        final = book.finalise("A-1", 1, version=ready.version, actor=ANA, release=RELEASE)
        policy = bind(book, final)
    kept = _without(keyed, {"vehicles": {"mileage"}})
    store.make(kept, base=keyed)
    with _open(store, _by_reg(kept, ["REG1", "REG2", "REG3"])) as book:
        dated = {"effective_date": "2027-06-01", "rates_basis": "Inception"}
        source = Source(policy.reference, policy.option, "mta", policy.content_version)
        change = {"transaction_details": [dated]}
        made = make(book, None, source=source, values=change)  # type: ignore[arg-type]
        identity = (made.reference, made.option)
        sheets = book.read(*identity).values
        sheets["vehicles"].insert(1, {"reg": "REG2"})
        _save(book, identity, sheets, priced=False)

    rows = "SELECT reg, mileage FROM vehicles WHERE quote_option = {} ORDER BY reg"
    assert [store.read(rows.format(option)) for option in (1, 2)] == [
        [("REG1", 100), ("REG3", 300)]
    ] * 2


def test_a_replayed_save_answers_the_rows_with_their_kept_values(
    store: Target, before: tuple[str, int]
) -> None:
    with _open(store, NEW) as book:
        rows = book.read(*before).values
        quote = book.get(*before)
        operation = op()
        first = book.save(
            *before,
            operation=operation,
            version=quote.version,
            actor=ANA,
            values=rows,
            priced=None,
            at=book.now(),
        )
        replayed = book.replayed(operation, ANA, "saved", *before)

    assert replayed is not None
    assert replayed.values == first.values
    assert json.loads(replayed.values["vehicles"][2][KEPT_KEY]) == {"mileage": 300}


@pytest.mark.parametrize(
    ("carried", "named"),
    [({"value": 5.0}, "value"), ({"colour": "red"}, "colour"), ({"mileage": "far"}, "mileage")],
)
def test_the_save_refuses_a_kept_value_for_a_form_column_an_unknown_column_or_a_misfit(
    store: Target, before: tuple[str, int], carried: dict[str, Any], named: str
) -> None:
    with _open(store, NEW) as book:
        rows = book.read(*before).values
        rows["vehicles"][0][KEPT_KEY] = json.dumps(carried)
        with pytest.raises(QuoteValuesError, match=named):
            _save(book, before, rows)
    assert _mileages(store) == [("REG1", 100), ("REG2", 200), ("REG3", 300)]


@pytest.mark.parametrize("priced", [True, False])
def test_an_output_column_the_form_dropped_is_cleared_by_the_next_save(
    store: Target, before: tuple[str, int], priced: bool
) -> None:
    assert store.read("SELECT referred FROM premium") in ([(False,)], [(0,)])
    with _open(store, NEW) as book:
        _save(book, before, book.read(*before).values, priced=priced)

    held = store.read("SELECT referred FROM premium")
    assert held == ([(None,)] if priced else [])
    assert _mileages(store) == [("REG1", 100), ("REG2", 200), ("REG3", 300)]


def test_an_undo_keeps_the_outputs_the_form_dropped_since_the_quote_was_bound(
    store: Target,
) -> None:
    """The next save clears them, so the history alone tells what was sold after that."""
    store.make(FORM)
    with _open(store, FORM) as book:
        bind(book, final_quote(book))
    smaller = _without(FORM, {"premium": {"referred"}, "vehicle_premium": {"premium"}})
    store.make(smaller, base=FORM)

    with _open(store, smaller) as book:
        back = undo(book, book.get("A-1", 1))
        draft = book.reopen("A-1", 1, version=back.version, actor=ANA, reason="Another limit")
        save(book, draft, values=policy_values())

    assert store.read("SELECT referred FROM premium") == [(None,)]
    [(kept,)] = store.read("SELECT changes FROM haute_activity WHERE action = 'undone'")
    held = json.loads(kept)["held"]
    assert [row["referred"] for row in held["premium"]] in ([False], [0])
    assert [(row["line"], row["premium"]) for row in held["vehicle_premium"]] == [
        (1, 300.0),
        (2, 212.4),
    ]


def test_an_undo_keeps_each_line_whole_where_sql_sorts_their_numbers_as_text(
    store: Target,
) -> None:
    """The tenth before the second, so what is kept of a line is joined to what the form has
    dropped of it by its number."""
    lines = FORM.model_copy(deep=True)
    [table] = [each for each in lines.data_schema.tables if each.name == "vehicle_premium"]
    assert table.index is not None
    table.index.type = "str"
    priced = [{"line": f"{n}", "reg": f"REG{n}", "premium": float(n)} for n in range(1, 11)]
    store.make(lines)
    with _open(store, lines) as book:
        answer = {**document(), "vehicle_premium": priced}
        ready = save(book, make(book), values=policy_values(), document=answer)
        bind(book, book.finalise("A-1", 1, version=ready.version, actor=ANA, release=RELEASE))
    smaller = _without(lines, {"vehicle_premium": {"premium"}})
    store.make(smaller, base=lines)

    with _open(store, smaller) as book:
        undo(book, book.get("A-1", 1))

    [(kept,)] = store.read("SELECT changes FROM haute_activity WHERE action = 'undone'")
    held = json.loads(kept)["held"]["vehicle_premium"]
    assert [{name: row[name] for name in priced[0]} for row in held] == priced


def test_an_undo_keeps_what_the_tables_the_form_dropped_since_the_quote_was_bound_held(
    store: Target,
) -> None:
    """A release that has the tables still, run again, writes over what was sold in them. A table
    of the owners' own, or of another quote's rows, is none of what the quote held."""
    store.make(FORM)
    with _open(store, FORM) as book:
        bind(book, final_quote(book))
        final_quote(book, "B-1")
    schema = FORM.data_schema
    left = [table for table in schema.tables if table.name not in ("vehicles", "premium")]
    smaller = FORM.model_copy(update={"data_schema": schema.model_copy(update={"tables": left})})
    store.make(smaller, base=FORM)
    store.run("CREATE TABLE brokers (broker_id INTEGER NOT NULL PRIMARY KEY)")
    store.run("INSERT INTO brokers (broker_id) VALUES (7)")

    with _open(store, smaller) as book:
        undo(book, book.get("A-1", 1))
    with _open(store, FORM) as book:
        back = book.get("A-1", 1)
        draft = book.reopen("A-1", 1, version=back.version, actor=ANA, reason="Another limit")
        save(book, draft, values={**policy_values(), "vehicles": []}, document=document(99.0))

    assert store.read("SELECT total_premium FROM premium WHERE quote_reference = 'A-1'") == [
        (99.0,)
    ]
    [(kept,)] = store.read("SELECT changes FROM haute_activity WHERE action = 'undone'")
    held = json.loads(kept)["held"]
    assert held.keys() == {table.name for table in schema.tables}
    assert [row["total_premium"] for row in held["premium"]] == [512.4]
    assert [(row["row_number"], row["reg"]) for row in held["vehicles"]] == [
        (1, "AB12 CDE"),
        (3, "XY34 ZZZ"),
    ]


def test_a_column_added_under_an_open_store_is_kept_by_its_next_read_and_save(
    store: Target,
) -> None:
    """WB-63: a store opened before its owners added a column learns of it before it reads or
    writes a quote's rows, so a save from the release before keeps the values the release
    after wrote there."""
    old = _without(FORM, {"vehicles": {"mileage"}})
    store.make(old)
    stale = _open(store, old)
    try:
        quote = stale.create(
            operation=op(),
            actor=ANA,
            at=stale.now(),
            reference="K-3",
            values=values(vehicles=_vehicles(None, None)),
        ).quote
        identity = (quote.reference, quote.option)
        store.make(FORM, base=old)
        with _open(store, FORM) as newer:
            _save(newer, identity, values(vehicles=_vehicles("100", "200")), priced=False)

        # Neither a read nor a save goes on as if the tables were as the store opened them.
        with pytest.raises(QuoteStoreChangedError):
            stale.read(*identity)
        with pytest.raises(QuoteStoreChangedError):
            _save(stale, identity, values(vehicles=_vehicles(None, None)), priced=False)
        assert _mileages(store) == [("REG1", 100), ("REG2", 200)]
    finally:
        stale.close()

    # The store opened again, as the app's gate opens it, keeps them through a save.
    with _open(store, old) as reopened:
        rows = reopened.read(*identity).values
        rows["vehicles"][0]["value"] = "900"
        _save(reopened, identity, rows, priced=False)
    assert _mileages(store) == [("REG1", 100), ("REG2", 200)]


def _retyped(store: Target, table: str, column: str, kind: ColumnType) -> None:
    """*column* of *table* given the type *kind* in the database, each value as it stands: by the
    SQL Haute writes for it, or on SQLite, which changes no column's type, by moving its values
    into a column of the type under its name."""
    if store.backend == "sqlite":
        store.script(
            f"ALTER TABLE {table} RENAME COLUMN {column} TO was; "
            f"ALTER TABLE {table} ADD COLUMN {column} {column_type(kind)}; "
            f"UPDATE {table} SET {column} = was; "
            f"ALTER TABLE {table} DROP COLUMN was"
        )
        return
    form = FORM.model_dump(by_alias=True)
    [held] = [each for each in form["schema"]["tables"] if each["name"] == table]
    [retyped] = [each for each in held["inputs"] + held["outputs"] if each["name"] == column]
    retyped["type"] = kind
    store.make(FormSpec.model_validate(form), base=FORM)


def _everything(store: Target) -> dict[str, list[tuple[Any, ...]]]:
    names = [table.name for table in FORM.data_schema.tables] + ["haute_activity"]
    return {name: sorted(store.read(f"SELECT * FROM {name}"), key=repr) for name in names}


@pytest.mark.parametrize(
    ("table", "column", "kind"),
    [("policy", "telematics", "str"), ("vehicles", "value", "int"), ("premium", "referred", "str")],
)
def test_no_quote_is_read_or_written_as_a_column_was_before_its_type_was_changed(
    store: Target, table: str, column: str, kind: ColumnType
) -> None:
    """Text a True/false column's False was converted to is True to a store that still takes the
    column for one, and the next save would keep it so."""
    store.make(FORM)
    typed = policy_values()
    typed["policy"][0]["telematics"] = False
    with _open(store, FORM) as stale:
        made = final_quote(stale)
        kept = stale.reopen("A-1", 1, version=made.version, actor=ANA, reason="Another limit")
        ready = save(stale, kept, values=typed)
        final = stale.finalise("A-1", 1, version=ready.version, actor=ANA, release=RELEASE)
        bound = bind(stale, final)
        draft = make(stale, "B-1", values=typed)
        _retyped(store, table, column, kind)
        held = _everything(store)

        at = stale.now()
        for work in (
            lambda: stale.read("A-1", 1),
            lambda: stale.policy("B-1"),
            lambda: stale.amendment(
                "A-1", 1, version=bound.version, values=typed, actor=ANA, at=at
            ),
            lambda: undo(stale, bound),
            lambda: save(stale, draft, values=typed),
            lambda: make(stale, "C-1", values=typed),
        ):
            with pytest.raises(QuoteStoreChangedError, match=f"table {table} changed since"):
                work()
        assert _everything(store) == held

    # Opened again, as the app's gate opens it, it says what no longer fits.
    with _open(store, FORM) as opened:
        assert [(misfit.table, misfit.column) for misfit in opened.misfits] == [(table, column)]


def test_a_transaction_asks_once_whether_its_tables_are_as_they_were(
    store: Target, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every read of a quote's rows asks it, and a policy's page reads each entry's: each time
    asked is a round trip to a server."""
    store.make(FORM)
    asked: list[Any] = []

    def counted(connection: Any, *args: Any) -> Any:
        asked.append(connection)
        return read_columns(connection, *args)

    with _open(store, FORM) as book:
        final_quote(book)
        make(book, None, source=Source("A-1", 1, "alternative"), values=policy_values())
        monkeypatch.setattr("haute._quote_store._book.read_columns", counted)
        assert len(book.policy("A-1").entries) == 2
        assert len(asked) == 1
        draft = make(book, "B-1", values=policy_values())
        asked.clear()
        save(book, draft, values=policy_values())
        # Pricing separates the transaction preparing the inputs from the one writing them.
        preparing, committing = asked
        assert preparing is not committing
