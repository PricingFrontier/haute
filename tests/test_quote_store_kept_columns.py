"""Saving a quote keeps its values in store columns the form no longer holds (READ-05).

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
    open_book,
)
from haute._quote_store._rows import KEPT_KEY
from haute._workbench_change import Priced
from haute._workbench_form import FormSpec, OptionsSource
from tests._store_servers import Target, backends, database
from tests.test_quote_book import (
    ANA,
    FORM,
    HAUTE,
    RELEASE,
    Clock,
    bind,
    document,
    final_quote,
    op,
    policy_values,
    save,
    undo,
    values,
)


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
