"""A quote given to another app's form (specs/workbench): all that its database holds of it, however
many releases ago it was saved and whatever production's form shows of that now, opened as
production's own store would open it once it had that form. Each is held to that store, brought to
that form by the script the Workbench exports."""

# The fixtures the files share are imported, and each test names those it takes.
# ruff: noqa: F401, F811

from __future__ import annotations

import itertools
import json
from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import Any

import pytest

import tests.test_quote_book_order as made_in
from haute._quote_store import QuoteBook, QuoteStoreError
from haute._quote_store._held import opened_by
from haute._quote_store._rows import KEPT_KEY, in_sheet_order
from haute._quote_store._schema import STORE_COLUMN_NAMES
from haute._workbench_form import ChangedVersion, FormSpec
from haute.schemas import WorkbenchAppHeldQuote
from tests._store_servers import Target, configured
from tests._workbench_helpers import tables_form
from tests.test_quote_book import column
from tests.test_quote_book import store as store
from tests.test_quote_book_changes import action
from tests.test_quote_book_order import Mta, _changed, _held, _nothing, _opened, bound, saved
from tests.test_quote_book_typed import (
    FIVE,
    ITEM,
    LIMIT,
    SINCE,
    WORTH,
    Seller,
    priced_apart,
    released,
    sold,
)

#: A policy, two MTAs of it, the second dated before the first, and its cancellation.
OPTIONS = (1, 2, 3, 4)
MTAS = Mta("2027-06-01", _nothing), Mta("2027-03-01", _nothing)

Given = dict[tuple[str, int], dict[str, Any]]


@pytest.fixture
def changed_and_cancelled(store: Target) -> Callable[[Any], None]:
    """*policy* changed twice and then cancelled."""

    def done(policy: Any) -> None:
        policy.changed(*MTAS)
        said = {"effective_date": "2027-10-01", "cancellation_reason": "Sold"}
        with _opened(store) as book:
            quote = _changed(book, policy.stands, "cancellation", said)
            policy.stands = action(book, saved(book, quote, _held(book, quote)))

    return done


def _given(store: Target, *references: str) -> Given:
    """Every entry of each of *references* as the app of the form there is now gives it to
    another."""
    with _opened(store) as book:
        return {
            (reference, option): json.loads(
                WorkbenchAppHeldQuote(**book.held(reference, option)).model_dump_json()
            )
            for reference in references
            for option in OPTIONS
        }


def _said(values: Mapping[str, Any], previous: Mapping[str, Any] | None) -> str:
    """The sheets of a quote and the version it changes, each value told from one of another type:
    without what a save carries back of columns off the form, which no pricing reads."""
    shown = {
        name: [{key: cell for key, cell in row.items() if key != KEPT_KEY} for row in rows]
        for name, rows in values.items()
    }
    sheets = {name: rows for name, rows in shown.items() if rows != [{}]}
    changed = None if previous is None else ChangedVersion.model_validate(previous)
    version = None if changed is None else changed.model_dump(mode="json")
    return json.dumps({"sheets": sheets, "previous": version}, indent=1, sort_keys=True)


def _opened_otherwise(store: Target, given: Given) -> list[tuple[str, int]]:
    """Those of what production *gave* that the form there is now opens otherwise than production's
    store does, brought to it."""
    differ = []
    with _opened(store) as book:
        for (reference, option), held in given.items():
            values = book.read(reference, option).values
            previous = None if option == 1 else book.previous(reference, option)
            if _said(*book.opens(held)) != _said(values, previous):
                differ.append((reference, option))
    return differ


@pytest.mark.parametrize("since", SINCE)
def test_what_a_form_has_dropped_or_hidden_since_is_given_with_the_quote(
    sold: Seller, changed_and_cancelled: Any, released: Any, store: Target, since: str
) -> None:
    before, typed, now = SINCE[since]
    changed_and_cancelled(sold(before, typed))

    released(now)
    given = _given(store, "A-1")
    assert _opened_otherwise(store, given) == []

    # The next release has it back, or shows it again.
    released(before)
    assert _opened_otherwise(store, given) == []


# ── What the rows of a table are known by ───────────────────────────────────

#: How the rows of a policy's gear are known, a release of each kind after one of each.
WALK = ("typed", "numbered", "numbered", "values", "values", "typed", "values", "numbered", "typed")
#: What each row is known by where that is typed or one of the values, by the index's type.
KEYS = {"str": ("Leeds", "10", "Fire", "2"), "int": ("10", "-3", "2", "7")}
#: The values one of values takes, in an order of their own, by its type.
VALUES = {"str": ("Fire", "10", "Storm", "2"), "int": ("7", "2", "5", "10")}


def _geared(kind: str, type_: str = "str", name: str = "line") -> FormSpec:
    """A form whose policy holds gear, its rows known by the column *name* of a *type_*, each with
    an item and what it is worth."""
    index: dict[str, Any] = column(name, type_, index=kind)
    if kind == "values":
        source = {"file": "lines.csv", "column": "line"}
        index |= {"options": [*VALUES[type_]], "options_source": source}
    gear = {"name": "gear", "rows": "many", "inputs": [index, ITEM, WORTH]}
    return tables_form([{"name": "policy", "rows": "one", "inputs": [LIMIT]}, gear])


def _rows(kind: str, type_: str = "str") -> list[dict[str, str]]:
    """The gear of a policy sold on that form, a line left blank between two where its rows are
    known by their lines."""
    if kind == "numbered":
        return [{"item": "Winch", "worth": "10"}, {}, {"item": "Pump", "worth": "20"}]
    keys = [key for key in KEYS[type_] if kind == "typed" or key in VALUES[type_]]
    return [{"line": key, "item": f"Item {at}", "worth": f"{at}"} for at, key in enumerate(keys, 1)]


@pytest.mark.parametrize("type_", ["str", "int"])
def test_a_quote_is_given_by_what_its_rows_were_kept_by_whatever_that_was_made_since(
    sold: Seller,
    changed_and_cancelled: Any,
    released: Any,
    store: Target,
    monkeypatch: pytest.MonkeyPatch,
    type_: str,
) -> None:
    """Production can number what was typed as a name, or leave out a value it no longer allows,
    where the release's form reads the name or allows the value. A policy is sold on each kind of
    index, then every kind is released after every kind."""
    policy = sold(_geared("typed", type_), {"policy": FIVE, "gear": _rows("typed", type_)})
    changed_and_cancelled(policy)
    references, given, before = ["A-1"], _given(store, "A-1"), "typed"
    for kind in (*WALK, *WALK):
        released(_geared(kind, type_))
        assert _opened_otherwise(store, given) == [], f"{kind} after {before}"
        if kind not in ("typed", before) and len(references) < 3:
            references.append(f"A-{len(references) + 1}")
            monkeypatch.setitem(made_in.POLICY, "gear", _rows(kind, type_))
            with _opened(store) as book:
                policy.stands = bound(book, references[-1])
            changed_and_cancelled(policy)
        given, before = _given(store, *references), kind
    assert len(references) == 3


BARE = tables_form([{"name": "policy", "rows": "one", "inputs": [LIMIT]}])
#: The form a policy sold with gear is on now, and a release's.
RENAMED = {
    "the index renamed": (_geared("typed"), _geared("typed", name="item_no")),
    "it renamed as it is numbered": (_geared("typed"), _geared("numbered", name="item_no")),
    "it renamed before": (_geared("typed", name="item_no"), _geared("numbered", name="item_no")),
    "the table back": (BARE, _geared("typed")),
    "the table back, its lines numbered": (BARE, _geared("numbered")),
}


@pytest.mark.parametrize("what", RENAMED)
def test_a_quote_is_given_with_its_rows_whatever_they_are_kept_under(
    sold: Seller, changed_and_cancelled: Any, released: Any, store: Target, what: str
) -> None:
    now, then = RENAMED[what]
    changed_and_cancelled(sold(_geared("typed"), {"policy": FIVE, "gear": _rows("typed")}))

    released(now)
    given = _given(store, "A-1")
    released(then)

    assert _opened_otherwise(store, given) == []


#: Each kind of index's order of rows kept under these.
IN_ORDER = {
    "typed": ["10", "2", "Bristol", "Leeds", "bristol"],
    "numbered": ["2", "10", "Bristol", "Leeds", "bristol"],
    "values": ["10", "2", "Bristol", "Leeds", "bristol"],
}


@pytest.mark.parametrize("kind", IN_ORDER)
def test_rows_are_in_one_order_whatever_order_a_database_gives_them_in(kind: str) -> None:
    # Each sorts text by its own rules: some put a small letter before its capital.
    gear = next(table for table in _geared(kind).data_schema.tables if table.name == "gear")

    for given in itertools.permutations({"line": name} for name in IN_ORDER[kind]):
        assert [row["line"] for row in in_sheet_order(gear, [*given])] == IN_ORDER[kind]


def test_many_rows_where_a_form_has_one_and_one_where_it_has_many_are_refused(
    sold: Seller, store: Target
) -> None:
    """No script makes one of the other: whoever owns the database does, as they see fit."""
    policy = {"name": "policy", "rows": "one", "inputs": [LIMIT]}
    gear = {"name": "gear", "rows": "one", "inputs": [ITEM, WORTH]}
    limits = [column("at", "int", index="numbered"), LIMIT]
    sold(_geared("typed"), {"policy": FIVE, "gear": _rows("typed")})
    with _opened(store) as book:
        given = book.held("A-1", 1)

    many = "The quote's store holds many rows of gear per quote and this release one"
    with pytest.raises(QuoteStoreError, match=many):
        opened_by(tables_form([policy, gear]), given, "sqlite")
    one = "The quote's store holds one row of policy per quote and this release many"
    with pytest.raises(QuoteStoreError, match=one):
        opened_by(tables_form([{**policy, "rows": "many", "inputs": limits}]), given, "sqlite")


# ── What a column holds ─────────────────────────────────────────────────────

#: A column's type, what is typed in it, the type a release gives it and the cell it is then, by
#: its name: a box ticked made text as SQL Server writes it.
RETYPED: dict[str, tuple[str, str | bool, str, str | bool]] = {
    "whole_to_text": ("int", "7", "str", "7"),
    "large_to_text": ("int", "9007199254740993", "str", "9007199254740993"),
    "whole_to_decimal": ("int", "7", "float", "7"),
    "whole_to_tick": ("int", "1", "bool", True),
    "decimal_to_whole": ("float", "7", "int", "7"),
    "decimal_to_text": ("float", "12.5", "str", "12.5"),
    "text_to_whole": ("str", "9007199254740993", "int", "9007199254740993"),
    "text_to_decimal": ("str", "7.25", "float", "7.25"),
    "text_to_tick": ("str", "true", "bool", True),
    "text_to_day": ("str", "2027-02-08", "date", "2027-02-08"),
    "day_to_text": ("date", "2027-02-08", "str", "2027-02-08"),
    "tick_to_whole": ("bool", True, "int", "1"),
    "tick_to_text": ("bool", True, "str", "1"),
    "unticked_to_whole": ("bool", False, "int", "0"),
    "unticked_to_text": ("bool", False, "str", "0"),
}


def _covering(at: int) -> FormSpec:
    columns = [column(name, str(each[at])) for name, each in RETYPED.items()]
    return tables_form([{"name": "policy", "rows": "one", "inputs": [LIMIT, *columns]}])


# The script for SQLite leaves a change of type to be made by hand.
@pytest.mark.parametrize(
    "store",
    [pytest.param(name, marks=pytest.mark.store_servers) for name in configured()],
    indirect=True,
)
def test_a_value_opens_as_the_script_converts_it(
    sold: Seller, changed_and_cancelled: Any, released: Any, store: Target
) -> None:
    typed = {name: value for name, (_, value, _, _) in RETYPED.items() if value}
    changed_and_cancelled(sold(_covering(0), {"policy": [{**FIVE[0], **typed}]}))

    given = _given(store, "A-1")
    released(_covering(2))

    assert _opened_otherwise(store, given) == []


@pytest.mark.parametrize(
    ("dialect", "truths"), [("mssql", ("1", "0")), ("postgresql", ("true", "false"))]
)
def test_what_a_column_held_opens_as_what_its_type_is_now(
    dialect: str, truths: tuple[str, str]
) -> None:
    """As each server's script converts it, and what none converts as it was, which the Workbench
    Input refuses."""
    holds: dict[str, Any] = {
        name: {"int": int, "float": float}.get(was, lambda each: each)(value)
        for name, (was, value, _, _) in RETYPED.items()
    }
    cells = {name: cell for name, (_, _, _, cell) in RETYPED.items()}
    cells |= {"tick_to_text": truths[0], "unticked_to_text": truths[1]}
    # As its JSON writes one that a browser would round.
    holds["large_to_text"] = str(holds["large_to_text"])
    left = {"text_to_whole": "seven", "text_to_tick": "yes", "decimal_to_whole": 7.5}

    def opens(row: dict[str, Any]) -> dict[str, Any]:
        held = {"reference": "quote_reference", "keys": {}, "rows": {"policy": [row]}}
        values, previous = opened_by(_covering(2), {**held, "previous": None}, dialect)
        assert previous is None
        return values["policy"][0]

    assert opens(holds) == cells
    assert opens({**holds, **left}) == {**cells, **left, "decimal_to_whole": "7.5"}


# ── What is given, and when ─────────────────────────────────────────────────


def test_nothing_the_store_keeps_for_itself_is_given_nor_a_column_no_store_reads(
    sold: Seller, changed_and_cancelled: Any, store: Target
) -> None:
    """Who saved a quote, bound it or noted what of it is the store's own; and one the database's
    owners gave a table for themselves, of a kind Haute never writes, is theirs."""
    changed_and_cancelled(sold(_geared("typed"), {"policy": FIVE, "gear": _rows("typed")}))
    kind = {"sqlite": "BLOB", "postgresql": "BYTEA", "sqlserver": "VARBINARY(8)"}[store.backend]
    store.run(f"ALTER TABLE gear ADD stamp {kind} NULL")

    given = _given(store, "A-1")

    for held in given.values():
        previous = held["previous"]
        others = [] if previous is None else [previous, *previous["versions"]]
        for rows in (held["rows"], *(each["inputs"] for each in others)):
            assert not STORE_COLUMN_NAMES & rows["quote_details"][0].keys()
            assert "quote_name" in rows["quote_details"][0]
            assert all("stamp" not in row for row in rows["gear"])
    assert [len(given["A-1", at]["previous"]["versions"]) for at in (2, 3, 4)] == [0, 2, 0]


def test_a_quote_that_moves_on_as_it_is_given_is_read_again(
    sold: Seller, store: Target, monkeypatch: pytest.MonkeyPatch
) -> None:
    sold(_geared("typed"), {"policy": FIVE, "gear": _rows("typed")})
    real, stale = QuoteBook._get, [1]

    def raced(self: QuoteBook, connection: Any, reference: str, option: int) -> Any:
        # As a change landing between the first two reads of it leaves them.
        quote = real(self, connection, reference, option)
        if stale[0]:
            stale[0] -= 1
            return replace(quote, version=quote.version - 1)
        return quote

    with _opened(store) as book:
        given = book.held("A-1", 1)
        monkeypatch.setattr(QuoteBook, "_get", raced)
        assert book.held("A-1", 1) == given
        assert stale == [0]

        moving = iter(range(1, 100))
        monkeypatch.setattr(
            QuoteBook, "_get", lambda *args: replace(real(*args), version=-next(moving))
        )
        with pytest.raises(QuoteStoreError, match="A-1/1 kept changing while it was read"):
            book.held("A-1", 1)
