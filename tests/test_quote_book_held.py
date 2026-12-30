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
from sqlalchemy import Table, event
from sqlalchemy.engine import make_url

import tests.test_quote_book_order as made_in
from haute._quote_store import QuoteBook, QuoteStoreError
from haute._quote_store._catalogue import (
    Catalogue,
    CatalogueColumn,
    CatalogueTable,
    capacity_of,
    kind_of,
    on_engine,
)
from haute._quote_store._held import HeldQuote, HeldTables, opened_by
from haute._quote_store._providers import PROVIDERS
from haute._quote_store._rows import KEPT_KEY, in_sheet_order
from haute._quote_store._schema import STORE_COLUMN_NAMES, store_schema
from haute._quote_store._store import QuoteNotOpenedError
from haute._workbench_app_quotes import held_model, held_quote
from haute._workbench_form import ChangedVersion, FormSpec, SchemaColumn
from haute._workbench_versions import entry_request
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
    LEFT_NOTHING,
    LIMIT,
    SINCE,
    WORTH,
    Seller,
    priced_apart,
    released,
    sold,
)
from tests.test_quote_store_compare import exported

#: A policy, two MTAs of it, the second dated before the first, and its cancellation.
OPTIONS = (1, 2, 3, 4)
MTAS = Mta("2027-06-01", _nothing), Mta("2027-03-01", _nothing)

Given = dict[tuple[str, int], HeldQuote]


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


def _sent(held: HeldQuote) -> HeldQuote:
    """*held* as another app has it, sent as the routes send it."""
    return held_quote(WorkbenchAppHeldQuote.model_validate_json(held_model(held).model_dump_json()))


def _given(store: Target, then: FormSpec, *references: str) -> Given:
    """Every entry of each of *references* as the app of the form there is now gives it to one of
    the form *then*."""
    asked = [table.name for table in then.data_schema.tables]
    with _opened(store) as book:
        return {
            (reference, option): _sent(book.held(reference, option, asked))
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
    given = _given(store, before, "A-1")
    assert _opened_otherwise(store, given) == []

    # The next release has it back, or shows it again.
    released(before)
    assert _opened_otherwise(store, given) == []


@pytest.mark.parametrize("what", LEFT_NOTHING)
def test_a_line_a_release_leaves_nothing_of_is_on_neither_side_of_a_change_it_is_given(
    sold: Seller, changed_and_cancelled: Any, released: Any, store: Target, what: str
) -> None:
    """Which its app prices of what production's holds, before that has the release."""
    before, gear, after, _ = LEFT_NOTHING[what]
    changed_and_cancelled(sold(before, {"policy": FIVE, "gear": gear}))
    given = _given(store, after, "A-1")

    released(after)
    with _opened(store) as book:
        for option in (2, 3):
            request = entry_request(after, *book.opens(given["A-1", option]))
            # A column left out of a row and one that is null are the same to the pipeline.
            own, policy = (
                [{name: value for name, value in row.items() if value is not None} for row in rows]
                for rows in (request["gear"], request["haute_previous"]["inputs"]["gear"])
            )
            assert own == policy
            assert [{*row} - {"line"} for row in own] == [{"item"}] * 2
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


@pytest.mark.every_case_on_store_servers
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
    references, given, before = ["A-1"], _given(store, _geared("typed", type_), "A-1"), "typed"
    for kind in (*WALK, *WALK):
        released(_geared(kind, type_))
        assert _opened_otherwise(store, given) == [], f"{kind} after {before}"
        if kind not in ("typed", before) and len(references) < 3:
            references.append(f"A-{len(references) + 1}")
            monkeypatch.setitem(made_in.POLICY, "gear", _rows(kind, type_))
            with _opened(store) as book:
                policy.stands = bound(book, references[-1])
            changed_and_cancelled(policy)
        given, before = _given(store, _geared(kind, type_), *references), kind
    assert len(references) == 3


def _gear(*columns: dict[str, Any], table: str = "gear", rows: str = "many") -> FormSpec:
    """A form whose policy holds gear in the *columns* given."""
    gear = {"name": table, "rows": rows, "inputs": [*columns]}
    return tables_form([{"name": "policy", "rows": "one", "inputs": [LIMIT]}, gear])


def _named(reference: str, form: FormSpec) -> FormSpec:
    """*form*, naming the quote's reference *reference*."""
    named = form.model_dump_json(by_alias=True).replace('"quote_reference"', f'"{reference}"')
    return FormSpec.model_validate_json(named)


BARE = tables_form([{"name": "policy", "rows": "one", "inputs": [LIMIT]}])
LINE, LINES = column("line", index="typed"), column("line", "int", index="numbered")
LINE_OF = SchemaColumn.model_validate(LINE)
#: The form a policy sold with gear is on now, a release's, and which databases the script
#: exported for that release brings to it: SQLite cannot change a table's key or a column's type.
RELEASES = {
    "the index renamed": (_geared("typed"), _geared("typed", name="item_no"), "all"),
    "it renamed as it is numbered": (
        _geared("typed"),
        _geared("numbered", name="item_no"),
        "all",
    ),
    "it renamed before": (
        _geared("typed", name="item_no"),
        _geared("numbered", name="item_no"),
        "all",
    ),
    "the table back": (BARE, _geared("typed"), "all"),
    "the table back, its lines numbered": (BARE, _geared("numbered"), "all"),
    "a table and a column that are new": (
        BARE,
        _gear(LINE, ITEM, column("port"), table="deck"),
        "all",
    ),
    "the quote's reference renamed": (
        _geared("typed"),
        _named("policy_no", _geared("typed")),
        "all",
    ),
    "it renamed as a column that is there": (
        _geared("typed"),
        _named("item", _gear(LINE, WORTH)),
        "none",
    ),
    "another column made the index": (
        _geared("typed"),
        _gear(column("item", index="typed"), WORTH),
        "servers",
    ),
    "another column made the index, the old one kept": (
        _geared("typed", "int"),
        _gear(column("item", index="typed"), column("line", "int"), WORTH),
        "servers",
    ),
    # A key holds less text than any other column, so the database's is still to be changed.
    "another column made the index, the old one kept, a text": (
        _geared("typed"),
        _gear(column("item", index="typed"), column("line"), WORTH),
        "none",
    ),
    "another column made the index, the table back": (
        BARE,
        _gear(column("item", index="typed"), WORTH),
        "servers",
    ),
    "another column made the index, its lines numbered": (
        _geared("typed"),
        _gear(column("item", index="numbered"), WORTH),
        "none",
    ),
    "another column made the index, one of days made one of whole numbers": (
        _gear(LINE, ITEM, WORTH, column("bought", "date")),
        _gear(column("bought", "int", index="typed"), ITEM, WORTH),
        "none",
    ),
    "the index of another type": (_geared("typed"), _gear(LINES, ITEM, WORTH), "none"),
    "a column of another type": (_geared("typed"), _gear(LINE, ITEM, column("worth")), "servers"),
    "a column back as another type": (
        _gear(LINE, ITEM),
        _gear(LINE, ITEM, column("worth", "int")),
        "servers",
    ),
    "a column named in another case": (_geared("typed"), _gear(LINE, column("Item")), "none"),
    "the table named in another case": (BARE, _gear(LINE, ITEM, WORTH, table="Gear"), "none"),
    "one row where there were many": (_geared("typed"), _gear(ITEM, WORTH, rows="one"), "none"),
}


@pytest.mark.every_case_on_store_servers
@pytest.mark.parametrize("what", RELEASES)
def test_a_quote_opens_as_the_releases_script_leaves_it_and_only_where_that_opens_it(
    sold: Seller, changed_and_cancelled: Any, released: Any, store: Target, what: str
) -> None:
    """Where the script leaves something of a table to be done by hand, the store stays closed until
    whoever owns the database has done it, and what the quote then holds is theirs to say. One that
    renames the quote's reference opens none, wherever the script leaves the store."""
    now, then, on = RELEASES[what]
    index = next((table.index for table in now.data_schema.tables if table.index), LINE_OF)
    gear = _rows("typed", index.type)
    changed_and_cancelled(sold(_geared("typed", index.type), {"policy": FIVE, "gear": gear}))

    released(now)
    given = _given(store, then, "A-1")
    refused = [quote for quote, held in given.items() if _refused(then, held) is not None]
    released(then)

    with _opened(store) as book:
        opens = book.mismatch("quote") is None
    assert opens is (on == "all" or (on == "servers" and store.backend != "sqlite"))
    if opens and now.reference == then.reference:
        assert refused == []
        assert _opened_otherwise(store, given) == []
    else:
        assert refused == [*given]


@pytest.mark.every_case_on_store_servers
@pytest.mark.parametrize("stopped_by", [None, "gear", "haute_activity"])
def test_a_release_that_renames_the_reference_opens_no_quote_of_the_one_before(
    sold: Seller,
    changed_and_cancelled: Any,
    released: Any,
    store: Target,
    stopped_by: str | None,
) -> None:
    """The script renames it in every table that keeps quotes or in none: one that neither form has
    can hold a column of the new name, and so can the activity, and the quote says nothing of it."""
    taken = "policy_no" if stopped_by == "gear" else "berth"
    gear = [{"line": "10", "item": "Winch", taken: "7"}]
    changed_and_cancelled(sold(_gear(LINE, ITEM, column(taken)), {"policy": FIVE, "gear": gear}))
    released(BARE)
    if stopped_by == "haute_activity":
        store.run("ALTER TABLE haute_activity ADD policy_no VARCHAR(10)")

    then = _named("policy_no", BARE)
    said = {_refused(then, held) for held in _given(store, then, "A-1").values()}
    released(then)

    with _opened(store) as book:
        assert (book.mismatch("quote") is None) is (stopped_by is None)
    assert said == {
        "The release renames the quote's reference from quote_reference to policy_no. Its exported "
        "SQL does that in every table of the database, or in none where one has another column "
        "policy_no, so what the quote will hold is not known."
    }


def _refused(form: FormSpec, held: HeldQuote) -> str | None:
    """Why *form* does not open the quote *held*, None where it does."""
    try:
        opened_by(form, held)
    except QuoteNotOpenedError as exc:
        return str(exc)
    return None


def test_a_table_left_to_be_done_by_hand_stops_no_quote_with_nothing_in_it() -> None:
    now, then, _ = RELEASES["one row where there were many"]
    policy = [{"limit": 5.0}]

    values, _ = opened_by(then, _holding("postgresql", now, policy=policy, gear=[]))

    assert values["policy"] == [{"limit": "5"}]
    assert _refused(then, _holding("postgresql", now, policy=policy, gear=[{"line": "Leeds"}]))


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

    given = _given(store, _covering(2), "A-1")
    released(_covering(2))

    assert _opened_otherwise(store, given) == []


def _on(provider: str, form: FormSpec) -> Catalogue:
    """The tables of *form* as a database on *provider*'s engine has them."""
    dialect = make_url(f"{PROVIDERS[provider].dialect}://").get_dialect()()

    def held(table: Table) -> CatalogueTable:
        columns = tuple(
            CatalogueColumn(
                name=each.name,
                kind=kind_of(each.type),
                type=each.type.compile(dialect=dialect),
                nullable=bool(each.nullable),
                capacity=capacity_of(on_engine(each.type, dialect), dialect),
            )
            for each in table.columns
        )
        return CatalogueTable(table.name, columns, tuple(each.name for each in table.primary_key))

    return Catalogue(tuple(held(stored.table) for stored in store_schema(form).tables))


def _holding(provider: str, form: FormSpec, **rows: Any) -> HeldQuote:
    """A quote of *rows* by table, as a store of *form* on *provider*'s engine holds it."""
    return HeldQuote(provider, HeldTables(_on(provider, form), {}), rows, None)


@pytest.mark.parametrize(
    ("provider", "truths"), [("sqlserver", ("1", "0")), ("postgresql", ("true", "false"))]
)
def test_what_a_column_held_opens_as_what_the_providers_script_makes_of_it(
    provider: str, truths: tuple[str, str]
) -> None:
    """Whatever engine the app that opens it is on."""
    holds: dict[str, Any] = {
        name: {"int": int, "float": float}.get(was, lambda each: each)(value)
        for name, (was, value, _, _) in RETYPED.items()
    }
    cells = {name: cell for name, (_, _, _, cell) in RETYPED.items()}
    cells |= {"tick_to_text": truths[0], "unticked_to_text": truths[1]}
    # As its JSON writes one that a browser would round.
    holds["large_to_text"] = str(holds["large_to_text"])

    held = _holding(provider, _covering(0), policy=[holds])
    values, previous = opened_by(_covering(2), held)

    assert values["policy"] == [cells]
    assert previous is None


#: What a quote holds in one column of its policy that the release's script does not carry over,
#: and what is said of it.
STOPPED = {
    "a text it does not make a number of": (
        {"text_to_whole": "07"},
        "policy.text_to_whole holds a value that does not convert to Integer, at which the "
        "release's exported SQL stops.",
    ),
    "a number it would change": (
        {"decimal_to_whole": 7.5},
        "policy.decimal_to_whole holds a value that does not convert to Integer, at which the "
        "release's exported SQL stops.",
    ),
    "a text where there are whole numbers": (
        {"whole_to_text": "seven"},
        "The value given for policy.whole_to_text is none that BIGINT holds.",
    ),
    "a tick where there are whole numbers": (
        {"whole_to_text": True},
        "The value given for policy.whole_to_text is none that BIGINT holds.",
    ),
    "a day there is not": (
        {"day_to_text": "2027-02-30"},
        "The value given for policy.day_to_text is none that DATE holds.",
    ),
}


@pytest.mark.parametrize("provider", ["sqlserver", "postgresql"])
@pytest.mark.parametrize("what", STOPPED)
def test_a_value_the_script_does_not_carry_over_is_said_by_its_column_alone(
    provider: str, what: str
) -> None:
    holds, said = STOPPED[what]

    held = _holding(provider, _covering(0), policy=[holds])

    assert _refused(_covering(2), held) == said


@pytest.mark.parametrize(
    ("keys", "what"),
    [
        (("Winch", None), "a value missing or held twice"),
        (("Winch", "Winch"), "a value missing or held twice"),
        (("Winch", "x" * 256), "a value longer than an index takes"),
    ],
    ids=["missing", "held twice", "too long"],
)
def test_a_value_that_is_no_key_stops_the_script_that_makes_it_one(
    keys: tuple[str | None, ...], what: str
) -> None:
    now, then, _ = RELEASES["another column made the index"]
    gear = [{"line": f"{at}", "item": key, "worth": 1.0} for at, key in enumerate(keys)]

    why = _refused(then, _holding("postgresql", now, gear=gear))

    assert why == f"gear.item holds {what}, at which the release's exported SQL stops."
    apart = [{**row, "item": f"{at}".rjust(255, "x")} for at, row in enumerate(gear)]
    assert _refused(then, _holding("postgresql", now, gear=apart)) is None


#: A text that a key takes on one engine and not on the other: SQL Server counts its UTF-16 units,
#: PostgreSQL its characters.
LONG = {"of plain characters": "x" * 256, "of ones of two units each": "\U0001f6a2" * 184}
TOO_LONG = {"sqlserver": "of ones of two units each", "postgresql": "of plain characters"}


@pytest.mark.every_case_on_store_servers
@pytest.mark.parametrize("text", LONG)
def test_a_text_is_too_long_for_a_key_where_the_databases_own_script_stops_at_it(
    sold: Seller, store: Target, text: str
) -> None:
    now, then, _ = RELEASES["another column made the index"]
    sold(now, {"policy": FIVE, "gear": [{"line": "1", "item": LONG[text]}]})
    with _opened(store) as book:
        held = _sent(book.held("A-1", 1, [table.name for table in then.data_schema.tables]))

    script, why = exported(store, then), _refused(then, held)

    if TOO_LONG.get(store.backend) == text:
        with pytest.raises(Exception, match="would be truncated|too long for type"):
            store.script(script)
        assert why is not None and "a value longer than an index takes" in why
    else:
        store.script(script)
        # SQLite's leaves the key to be changed by hand.
        assert (why is None) is (store.backend != "sqlite")


def test_a_column_of_a_type_no_form_has_is_opened_where_it_holds_nothing() -> None:
    """The script can take the day of a moment its owner's own column holds, and Haute does not."""
    survey = tables_form([{"name": "policy", "rows": "one", "inputs": [column("on", "date")]}])
    held = _holding("sqlserver", survey, policy=[{"on": "2027-02-08T00:00:00"}])
    [policy] = [each for each in held.tables.catalogue.tables if each.name == "policy"]
    moments = tuple(
        replace(each, kind="datetime", type="DATETIME2") if each.name == "on" else each
        for each in policy.columns
    )
    tables = HeldTables(Catalogue((replace(policy, columns=moments),)), {})

    assert _refused(survey, replace(held, tables=tables)) == (
        "The database holds policy.on as DATETIME2, a type no form has, so what the quote will "
        "hold there is not known."
    )
    nothing = replace(held, tables=tables, rows={"policy": [{"on": None}]})
    assert _refused(survey, nothing) is None


# ── What is given, and when ─────────────────────────────────────────────────


def test_nothing_the_store_keeps_for_itself_is_given_nor_a_column_no_store_reads(
    sold: Seller, changed_and_cancelled: Any, store: Target
) -> None:
    """Who saved a quote, bound it or noted what of it is the store's own; and one the database's
    owners gave a table for themselves, of a kind Haute never writes, is theirs."""
    changed_and_cancelled(sold(_geared("typed"), {"policy": FIVE, "gear": _rows("typed")}))
    kind = {"sqlite": "BLOB", "postgresql": "BYTEA", "sqlserver": "VARBINARY(8)"}[store.backend]
    store.run(f"ALTER TABLE gear ADD stamp {kind} NULL")

    given = _given(store, _geared("typed"), "A-1")

    versions = []
    for held in given.values():
        previous = held.previous
        others = [] if previous is None else [previous, *previous["versions"]]
        versions.append(len(others))
        for rows in (held.rows, *(each["inputs"] for each in others)):
            assert not STORE_COLUMN_NAMES & rows["quote_details"][0].keys()
            assert "quote_name" in rows["quote_details"][0]
            assert all("stamp" not in row for row in rows["gear"])
    assert versions == [0, 1, 3, 1]


def test_a_table_is_given_that_the_database_holds_and_only_the_other_form_has(
    sold: Seller, released: Any, store: Target
) -> None:
    """As the database names it: which one of another case is, the engine says and not Haute."""
    sold(_geared("typed"), {"policy": FIVE, "gear": _rows("typed")})
    released(BARE)
    store.run("CREATE TABLE remarks (line INTEGER NOT NULL PRIMARY KEY)")

    with _opened(store) as book:
        alone = book.held("A-1", 1)
        given = book.held("A-1", 1, ["policy", "GEAR", "covers", "remarks"])

    ours = {"quote_details", "transaction_details", "policy"}
    assert alone.rows.keys() == {table.name for table in alone.tables.catalogue.tables} == ours
    assert alone.tables.unread == {}
    assert given.rows.keys() == {table.name for table in given.tables.catalogue.tables}
    assert given.rows.keys() == {*ours, "gear"}
    assert [row["line"] for row in given.rows["gear"]] == ["10", "2", "Fire", "Leeds"]
    why = "which column of the table remarks there holds a quote's reference cannot be told."
    assert given.tables.unread == {"remarks": why}
    remarks = _gear(LINE, ITEM, table="remarks")
    assert _refused(remarks, given) == f"What the quote holds in remarks is not known: {why}"


# A SQLite store is written to by no other connection while one reads it.
@pytest.mark.parametrize(
    "store",
    [pytest.param(name, marks=pytest.mark.store_servers) for name in configured()],
    indirect=True,
)
@pytest.mark.parametrize("read", ["policy", "gear"])
def test_a_row_taken_off_while_the_quote_is_read_is_given_on_neither_side(
    sold: Seller, store: Target, read: str
) -> None:
    """As a save lands before *read* is: whatever of the quote was read before it is read again."""
    sold(_geared("typed"), {"policy": FIVE, "gear": _rows("typed")})
    left = [True]

    def saved_beside(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        if f"FROM {read} " in statement.replace("\n", " ") and left:
            left.clear()
            store.run(
                "DELETE FROM gear WHERE line = 'Leeds'",
                'UPDATE policy SET "limit" = 6',
                "UPDATE quote_details SET quote_version = quote_version + 1",
            )

    with _opened(store) as book:
        event.listen(book._engine, "before_cursor_execute", saved_beside)
        given = book.held("A-1", 1)

        assert left == []
        assert given == book.held("A-1", 1)
    assert [row["line"] for row in given.rows["gear"]] == ["10", "2", "Fire"]
    assert [row["limit"] for row in given.rows["policy"]] == [6.0]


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
