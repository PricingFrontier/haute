"""The book's amendments (specs/workbench, Amend): a final or a bound quote changed, and its
premium with it, at the stage it is at. What one changes, writes and refuses, with a new price and
keeping the one it has; which row of a table each row of the sheets is; which quotes take one,
and for how long once bound; what it leaves out of date; and that it holds back no later change.
What it asks about first is tests/test_quote_amend_check.py's.
Each test runs on SQLite and on each SQL Server or PostgreSQL server the
environment names, as tests/test_quote_book.py's do."""

# The fixtures the files share are imported, and each test names those it takes.
# ruff: noqa: F401, F811

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from typing import Any

import pytest

from haute._quote_store import (
    AmendmentAnswer,
    PricedOutputs,
    QuoteBook,
    QuoteLockedError,
    QuoteNotReadyError,
    QuoteOutOfDateError,
    QuoteStoreError,
    QuoteValuesError,
    Source,
    StaleQuoteError,
    WriteSupersededError,
    open_book,
)
from haute._quote_store._actions import blocked_actions
from haute._workbench_change import Priced
from haute._workbench_form import FormSpec, details_home, with_own_tables
from haute._workbench_tables import quote_request
from tests._store_servers import Target
from tests._workbench_helpers import AMOUNTS, documented_sql, entry_rows
from tests.test_quote_book import (
    ANA,
    HAUTE,
    JO,
    POLICY_YEAR,
    RELEASE,
    Clock,
    _sent_as_the_first_was_checked,
    bind,
    column,
    make,
    op,
    save,
    sql,
    sqlserver_locking,
    store,
    undo,
)
from tests.test_quote_book_changes import MIDYEAR, action, change

COVERS = ("Fire", "Flood", "Theft")


def _collection(at: int, *columns: str, **rest: Any) -> dict[str, Any]:
    return {
        "id": f"w{at}",
        "name": f"w{at}",
        "type": "collection",
        "x": 0,
        "y": at * 100,
        "w": 400,
        "h": 90,
        "fields": [{"table": "policy", "column": name} for name in columns],
        **rest,
    }


def form_of(
    covers: tuple[str, ...] = COVERS, limit_from: int = 0, *, drafts_alone: bool = False
) -> FormSpec:
    """A policy whose sheets hide its breakdown wording while it has no breakdown cover, and past
    draft with *drafts_alone*, clauses under a typed index, interests numbered, covers of an index
    of values, and items whose premium is kept beside them."""
    ticked = {"table": "policy", "column": "breakdown", "op": "ticked", "values": []}
    drafted = {"table": "quote_details", "column": "stage", "op": "equals", "values": ["draft"]}
    staged = _collection(2, fields=[{"table": "quote_details", "column": "stage"}])
    return with_own_tables(
        FormSpec.model_validate(
            {
                "name": "marine",
                "schema": {
                    "tables": [
                        {
                            "name": "policy",
                            "rows": "one",
                            "inputs": [
                                column("address", label="Address", required=True),
                                column("cover_limit", "float", label="Limit", min=limit_from),
                                column("breakdown", "bool"),
                                column("breakdown_wording", default_value="As standard"),
                                column("breakdown_agreed", "bool"),
                            ],
                        },
                        {
                            "name": "clauses",
                            "rows": "many",
                            "inputs": [
                                column("clause", label="Clause", index="typed"),
                                column("wording", label="Wording", required=True),
                            ],
                        },
                        {
                            "name": "interests",
                            "rows": "many",
                            "inputs": [
                                column("place", "int", index="numbered"),
                                column("name"),
                                column("since", "date"),
                            ],
                        },
                        {
                            "name": "covers",
                            "rows": "many",
                            "inputs": [
                                column(
                                    "peril",
                                    index="values",
                                    options=list(covers),
                                    options_source={"file": "covers.csv", "column": "peril"},
                                ),
                                column("extent"),
                            ],
                        },
                        {
                            "name": "items",
                            "rows": "many",
                            "inputs": [
                                column("item", "int", label="Item", index="numbered"),
                                column("described"),
                                column("value", "float"),
                            ],
                            "outputs": [column("item_premium", "float")],
                        },
                        {
                            "name": "premium",
                            "rows": "one",
                            "outputs": [column("total_premium", "float", required=True)],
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
                                "height": 300,
                                "widgets": [
                                    _collection(0, "address", "cover_limit", "breakdown"),
                                    _collection(
                                        1,
                                        "breakdown_wording",
                                        "breakdown_agreed",
                                        show_when={
                                            "match": "all",
                                            "conditions": [ticked, *([drafted] * drafts_alone)],
                                        },
                                    ),
                                    *([staged] * drafts_alone),
                                ],
                            }
                        ],
                    }
                ],
            }
        )
    )


FORM = form_of()
VALUES: dict[str, Any] = {
    "quote_details": [{"quote_name": "Fleet", "insured": "Acme", **POLICY_YEAR}],
    "policy": [{"address": "1 High St", "cover_limit": "1,000"}],
    "clauses": [
        {"clause": "A", "wording": "All risks"},
        {"clause": "B", "wording": "Named perils"},
        {"clause": "C", "wording": "No war"},
    ],
    "interests": [{"name": "Bank"}, {"name": "Lessor"}, {}, {"name": "Broker"}],
    "covers": [{"peril": "Fire", "extent": "Full"}, {"peril": "Theft", "extent": "Part"}],
    "items": [{"described": "Crane", "value": "10"}, {"described": "Truck", "value": "20"}],
}
#: What an MTA's sheets hold of its details.
AS_AN_MTA = {"effective_date": MIDYEAR, "rates_basis": "Inception", "insured": "Acme"}
DOCUMENT = {
    "premium": {"total_premium": 512.4},
    "items": [{"item": 1, "item_premium": 200.0}, {"item": 2, "item_premium": 312.4}],
}
#: The release running as a quote is amended, not the one it was priced on.
LATER = "release-2"


def opened_on(store: Target, form: FormSpec, clock: Clock | None = None) -> QuoteBook:
    return open_book(
        store.url,
        form,
        environment=store.environment,
        haute_version=HAUTE,
        clock=clock or Clock(),
        sign_in=store.sign_in,
    )


@pytest.fixture
def book(store: Target) -> Iterator[QuoteBook]:
    store.make(FORM)
    with opened_on(store, FORM) as opened:
        yield opened


def final(book: QuoteBook, reference: str = "A-1", values: dict[str, Any] | None = None) -> Any:
    held = values or VALUES
    quote = save(book, make(book, reference, values=held), values=held, document=DOCUMENT)
    return book.finalise(reference, quote.option, version=quote.version, actor=ANA, release=RELEASE)


def bound(book: QuoteBook, reference: str = "A-1", values: dict[str, Any] | None = None) -> Any:
    return bind(book, final(book, reference, values))


def priced_at(amount: float = AMOUNTS["full_term_premium"], /, **tables: Any) -> PricedOutputs:
    """A pricing on the release running whose premium is *amount*, as every quote here is saved
    at unless said, of *tables* over the document it is saved with."""
    amounts = {**AMOUNTS, "full_term_premium": amount}
    return PricedOutputs(LATER, Priced({**DOCUMENT, "transaction_details": amounts, **tables}))


#: An amendment and the quote as it is stored both priced where only the rates have moved since.
DEARER_RATES = {"amended": priced_at(620.0), "stored": priced_at(620.0)}


def sent(book: QuoteBook, quote: Any, values: Any, **kwargs: Any) -> dict[str, Any]:
    """What an amendment of *quote* to *values* is written from: worked out, then priced as it
    would be and as it is stored, each at the premium it was saved at unless *kwargs* say."""
    over = {"version": quote.version, "values": values, "actor": JO, "at": book.now()}
    work = book.amendment(quote.reference, quote.option, **over).work
    priced = {"amended": priced_at(), "stored": priced_at()}
    return {**over, "operation": op(), "changes": work.changes, **priced, **kwargs}


def amend(book: QuoteBook, quote: Any, values: Any, **kwargs: Any) -> Any:
    """*quote* amended as the app amends it (:func:`sent`), or what it is asked about first."""
    return book.amend(quote.reference, quote.option, **sent(book, quote, values, **kwargs))


def held(store: Target, *but: str) -> dict[str, list[tuple[Any, ...]]]:
    """Every table's rows but *but*'s, each quote's own columns of ``quote_details`` aside."""
    tables = ("transaction_details", "policy", "premium", "items", "clauses", "interests", "covers")
    return {
        name: sql(store, f"SELECT * FROM {name} ORDER BY quote_option")
        for name in tables
        if name not in but
    }


def remembered(store: Target) -> dict[str, Any]:
    """What the history keeps of the one amendment made, as it is stored."""
    [(kept,)] = sql(store, "SELECT changes FROM haute_activity WHERE action = 'amended'")
    said: dict[str, Any] = json.loads(kept)
    return said


def sheets(book: QuoteBook, quote: Any) -> dict[str, Any]:
    """The sheets as *quote* opens on them to amend."""
    held: dict[str, Any] = book.amending(quote.reference, quote.option).opened.values
    return held


def _moved(book: QuoteBook, quote: Any) -> dict[str, Any]:
    """The sheets *quote* opens on to amend, with another address typed."""
    values = sheets(book, quote)
    values["policy"][0]["address"] = "2 Low Rd"
    return values


def of(changes: list[dict[str, Any]], table: str) -> list[tuple[Any, ...]]:
    """*changes* of one table, each as its row and what it says."""
    kinds = ("column", "before", "after", "added", "removed")
    return [
        (one["row"], *(one[kind] for kind in kinds if kind in one))
        for one in changes
        if one["table"] == table
    ]


# ── What it changes ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("rates", [{}, DEARER_RATES], ids=["priced again", "price kept"])
@pytest.mark.parametrize(("made", "stage"), [(final, "final"), (bound, "bound")])
def test_a_wording_changes_on_that_quote_alone_and_its_stage_and_price_stand(
    book: QuoteBook, store: Target, made: Any, stage: str, rates: dict[str, Any]
) -> None:
    quote = made(book)
    before = held(store, "policy")
    dated = "SELECT change_date, change_from_inception FROM quote_details ORDER BY quote_option"
    days = sql(store, dated)
    values = sheets(book, quote)
    values["policy"][0]["address"] = "2 Low Rd"

    after = amend(book, quote, values, **rates).quote

    assert sql(
        store, f"SELECT address, cover_limit FROM policy WHERE quote_option = {quote.option}"
    ) == [("2 Low Rd", 1000.0)]
    assert {("1 High St",)} >= set(
        sql(store, f"SELECT address FROM policy WHERE quote_option <> {quote.option}")
    )
    assert held(store, "policy") == before
    assert sql(store, dated) == days
    # Everything the quote's row says of its stage and its save stands, and its price is of the
    # release that last gave it one.
    assert (after.stage, after.priced) == (stage, True)
    assert after.priced_release == (RELEASE if rates else LATER)
    assert (after.saved_at, after.saved_by) == (quote.saved_at, quote.saved_by)
    assert (after.final_by, after.locked_by) == (quote.final_by, quote.locked_by)
    assert after.details["validation_passed"] is True
    # What moves is its version, its contents and who changed it.
    assert after.version == after.content_version == quote.version + 1
    assert (after.details["modified_by"], after.details["haute_version"]) == (JO, HAUTE)
    entry = book.activity(quote.reference, quote.option).entries[-1]
    assert (entry.action, entry.actor) == ("amended", JO)
    assert (entry.version, entry.reason) == (after.version, None)
    assert (entry.kept, entry.fails, entry.problem) == ([], [], None)
    # Priced again, to the premium it had, it is written whole, so what it held is kept too.
    assert (entry.charge is None, "held" in remembered(store)) == (bool(rates), not rates)
    assert entry.changes == [
        {
            "table": "policy",
            "row": None,
            "column": "address",
            "before": "1 High St",
            "after": "2 Low Rd",
        }
    ]


@pytest.mark.parametrize("rates", [{}, DEARER_RATES], ids=["priced again", "price kept"])
def test_rows_are_told_by_the_row_they_were(
    book: QuoteBook, store: Target, rates: dict[str, Any]
) -> None:
    """The first of a table's rows taken off is one row off, not every row changed; a numbered row
    moves up as it is and a typed index renamed keeps its row."""
    quote = bound(book)
    store.run("ALTER TABLE interests ADD ledger VARCHAR(20)")
    store.run("UPDATE interests SET ledger = name")
    with opened_on(store, FORM) as book:
        values = sheets(book, quote)
        values["interests"] = [*values["interests"][1:], {"name": "Port", "since": "2027-09-01"}]
        first, second, third = values["clauses"]
        values["clauses"] = [
            {**first, "clause": "B"},
            {**third, "wording": "No war or strikes"},
            {**second, "clause": "A"},
        ]

        done = amend(book, quote, values, **rates)

        changes = book.activity("A-1", 1).entries[-1].changes
        assert of(changes, "interests") == [
            ("4", {"name": "Port", "since": "2027-09-01"}),
            ("1", {"name": "Bank", "ledger": "Bank"}),
        ]
        assert sorted(of(changes, "clauses")) == [
            ("A", "clause", "A", "B"),
            ("B", "clause", "B", "A"),
            ("C", "wording", "No war", "No war or strikes"),
        ]
        # The rows moved, and the column the form does not hold with them.
        assert sql(store, "SELECT place, name, ledger FROM interests ORDER BY place") == [
            (1, "Lessor", "Lessor"),
            (3, "Broker", "Broker"),
            (4, "Port", None),
        ]
        assert sql(store, "SELECT clause, wording FROM clauses ORDER BY clause") == [
            ("A", "Named perils"),
            ("B", "All risks"),
            ("C", "No war or strikes"),
        ]
        again = sheets(book, done.quote)
        assert [row.get("name") for row in again["interests"]] == ["Lessor", None, "Broker", "Port"]


@pytest.fixture
def unnumbered(book: QuoteBook, store: Target) -> Any:
    """A bound quote saved before its interests were numbered, which are Bank, Lessor and Broker,
    each known by a number of the project's own that says no line."""
    quote = bound(book)
    store.run("UPDATE interests SET place = place - 100")
    return quote


def _interests(book: QuoteBook, quote: Any) -> list[Any]:
    return [row.get("name") for row in sheets(book, quote)["interests"]]


PLACES = "SELECT place, name FROM interests ORDER BY place"
#: What an amendment does to those, by what is then on each line.
REARRANGED: dict[str, tuple[Callable[[list[dict[str, Any]]], Any], list[str | None]]] = {
    "one added": (
        lambda rows: rows.append({"name": "Port"}),
        ["Bank", "Lessor", "Broker", "Port"],
    ),
    "one added above": (
        lambda rows: rows.insert(1, {"name": "Port"}),
        ["Bank", "Port", "Lessor", "Broker"],
    ),
    "one taken off": (lambda rows: rows.pop(1), ["Bank", "Broker"]),
    "one left blank": (lambda rows: rows[1].update(name="", since=""), ["Bank", None, "Broker"]),
}


@pytest.mark.parametrize("how", REARRANGED)
@pytest.mark.parametrize("rates", [{}, DEARER_RATES], ids=["priced again", "price kept"])
def test_rows_saved_before_they_were_numbered_open_where_an_amendment_leaves_them(
    book: QuoteBook, store: Target, unnumbered: Any, how: str, rates: dict[str, Any]
) -> None:
    """Beside a row known by its line, one still known by what its index held opens below it: so
    each is known by its line once one is added, taken off or moved, and the history keeps what it
    was."""
    values = sheets(book, unnumbered)
    rearrange, left = REARRANGED[how]
    rearrange(values["interests"])

    amended = amend(book, unnumbered, values, **rates).quote

    assert _interests(book, amended) == left
    lines = {name: at for at, name in enumerate(left, 1) if name}
    assert sql(store, PLACES) == [(at, name) for name, at in lines.items()]
    said = remembered(store)
    known = {"Bank": -99, "Lessor": -98, "Broker": -96}
    if rates:
        numbered = [row for row in of(said["changes"], "interests") if row[1] == "place"]
        assert numbered == [
            (str(was), "place", was, lines[name]) for name, was in known.items() if name in lines
        ]
    else:
        assert [row["place"] for row in said["held"]["interests"]] == [*known.values()]


def test_rows_saved_before_they_were_numbered_keep_what_they_are_known_by_in_their_places(
    book: QuoteBook, store: Target, unnumbered: Any
) -> None:
    values = sheets(book, unnumbered)
    values["interests"][1]["name"] = "Lender"

    amended = amend(book, unnumbered, values, **DEARER_RATES).quote

    assert _interests(book, amended) == ["Bank", "Lender", "Broker"]
    assert sql(store, PLACES) == [(-99, "Bank"), (-98, "Lender"), (-96, "Broker")]
    said = of(remembered(store)["changes"], "interests")
    assert said == [("-98", "name", "Lessor", "Lender")]


def test_a_row_showing_nothing_keeps_what_it_is_known_by_where_others_are_rearranged(
    book: QuoteBook, store: Target, unnumbered: Any
) -> None:
    """It is all the row holds, for the project to keep by SQL, and no line shows it."""
    store.run("UPDATE interests SET name = NULL, since = NULL WHERE place = -98")
    values = sheets(book, unnumbered)
    values["interests"].append({"name": "Port"})

    amended = amend(book, unnumbered, values, **DEARER_RATES).quote

    assert sql(store, PLACES) == [(-98, None), (1, "Bank"), (3, "Broker"), (4, "Port")]
    assert _interests(book, amended) == ["Bank", None, "Broker", "Port", None]


def test_the_row_of_a_value_allowed_since_is_added_once_something_is_typed_in_it(
    store: Target,
) -> None:
    """Every row an index of values gives opens on the sheets, that of a value the form has gained
    since the quote was saved among them, and one taken off the sheets is only emptied."""
    store.make(FORM)
    with opened_on(store, FORM) as book:
        quote = bound(book)
    with opened_on(store, form_of((*COVERS, "Storm", "Ice"))) as book:
        values = sheets(book, quote)
        fire, flood, theft = values["covers"]
        values["covers"] = [{**fire, "extent": ""}, theft, {"peril": "Storm", "extent": "Named"}]

        done = amend(book, quote, values, **DEARER_RATES).quote

        assert of(book.activity("A-1", 1).entries[-1].changes, "covers") == [
            ("Fire", "extent", "Full", None),
            ("Storm", {"extent": "Named"}),
        ]
        extents = "SELECT peril, extent FROM covers ORDER BY peril"
        rows = [("Fire", None), ("Flood", None), ("Storm", "Named"), ("Theft", "Part")]
        assert sql(store, extents) == rows
        # Priced again, it holds a row of each, as a quote saved now does.
        amend(book, done, _moved(book, done))
        assert sql(store, extents) == sorted([*rows, ("Ice", None)])


def test_a_value_typed_again_as_it_is_stored_changes_nothing(book: QuoteBook) -> None:
    quote = bound(book)
    values = sheets(book, quote)
    values["policy"][0]["cover_limit"] = " 1000.00 "
    values["interests"][0]["name"] = "Bank "

    with pytest.raises(QuoteStoreError, match="Nothing of A-1/1 has changed"):
        amend(book, quote, values)
    assert book.get("A-1", 1).version == quote.version


def test_what_the_sheets_hide_is_left_as_it_is_stored_and_what_an_amendment_shows_is_written(
    book: QuoteBook, store: Target
) -> None:
    covered = {"address": "1 High St", "breakdown": True, "breakdown_wording": "Hoists"}
    shown = bound(book, values={**VALUES, "policy": [covered]})
    values = sheets(book, shown)
    values["policy"][0].update(address="2 Low Rd", breakdown=False, breakdown_wording="Typed")

    hidden = amend(book, shown, values, **DEARER_RATES).quote

    wording = "SELECT breakdown, breakdown_wording, breakdown_agreed FROM policy"
    # The agreed price was made with it, so the wording the change itself hides stays with it.
    assert sql(store, wording) == [(0, "Hoists", 0)]
    unticked = [(None, "address", "1 High St", "2 Low Rd"), (None, "breakdown", True, False)]
    assert of(book.activity("A-1", 1).entries[-1].changes, "policy") == unticked
    # Priced again it holds what a quote saved now does, and the history what it held.
    values = sheets(book, hidden)
    values["policy"][0]["address"] = "3 Mid Ln"
    amend(book, hidden, values)
    assert sql(store, wording) == [(0, None, None)]
    assert of(book.activity("A-1", 1).entries[-1].changes, "policy") == [
        (None, "address", "2 Low Rd", "3 Mid Ln"),
        (None, "breakdown_wording", "Hoists", None),
        (None, "breakdown_agreed", False, None),
    ]

    never = bound(book, "B-1")
    values = sheets(book, never)
    values["policy"][0]["breakdown"] = True
    amend(book, never, values)
    # One it shows starts as a save would write it: at its default, and unticked.
    assert sql(store, f"{wording} WHERE quote_reference = 'B-1'") == [(1, "As standard", 0)]


def test_what_the_sheets_hide_past_draft_is_priced_and_kept_as_it_was(store: Target) -> None:
    """Hidden for the stage alone, it is the quote's still; for what is typed, it is left out."""
    form = form_of(drafts_alone=True)
    policy = next(table for table in form.data_schema.tables if table.name == "policy")
    next(each for each in policy.inputs if each.name == "breakdown_wording").required = True
    covered = {"address": "1 High St", "breakdown": True, "breakdown_wording": "Hoists"}
    store.make(form)
    with opened_on(store, form) as book:
        quote = bound(book, values={**VALUES, "policy": [covered]})
        values = _moved(book, quote)
        request = quote_request(form, values)
        quote = amend(book, quote, values).quote

        assert request["policy"]["breakdown_wording"] == "Hoists"
        wording = "SELECT address, breakdown, breakdown_wording, breakdown_agreed FROM policy"
        assert sql(store, wording) == [("2 Low Rd", 1, "Hoists", 0)]
        assert of(book.activity("A-1", 1).entries[-1].changes, "policy") == [
            (None, "address", "1 High St", "2 Low Rd")
        ]

        # What the amendment itself hides goes, and what it would show on a draft comes with it,
        # its rules unasked, as nobody can reach it to put it right.
        values = sheets(book, quote)
        values["policy"][0]["breakdown"] = False
        quote = amend(book, quote, values).quote
        assert sql(store, wording) == [("2 Low Rd", 0, None, None)]
        values = sheets(book, quote)
        values["policy"][0].update(breakdown=True, breakdown_wording="")
        amend(book, quote, values)
        assert sql(store, wording) == [("2 Low Rd", 1, None, 0)]


def test_a_row_the_form_no_longer_allows_is_left_as_it_is(store: Target) -> None:
    store.make(FORM)
    with opened_on(store, FORM) as book:
        quote = bind(book, final(book))
    with opened_on(store, form_of(("Flood", "Theft"))) as book:
        opened = book.amending("A-1", 1).opened
        values = opened.values
        values["covers"][1]["extent"] = "Whole"

        amend(book, quote, values)

        assert opened.dropped == ["covers row 3 (Fire)"]
        assert sql(store, "SELECT peril, extent FROM covers ORDER BY peril") == [
            ("Fire", "Full"),
            ("Flood", None),
            ("Theft", "Whole"),
        ]


# ── What it does to the premium ─────────────────────────────────────────────


def _dearer(book: QuoteBook, quote: Any) -> dict[str, Any]:
    """What amends *quote* to a truck worth more, which moves its premium from 500 to 620."""
    values = sheets(book, quote)
    values["items"][1]["value"] = "30"
    items = [{"item": 1, "item_premium": 200.0}, {"item": 2, "item_premium": 432.4}]
    amended = priced_at(620.0, premium={"total_premium": 632.4}, items=items)
    return {"values": values, "amended": amended}


def _answer(asked: Any, way: Any, reason: str = "Agreed with the broker") -> AmendmentAnswer:
    return AmendmentAnswer(asked.confirm, way, reason)


#: What its premium moves by, as the check asks about it and the history keeps it.
DEARER = {"before": 500.0, "after": 620.0}
PREMIUM = {"table": "transaction_details", "row": None, "column": "full_term_premium", **DEARER}
WORTH = {"table": "items", "row": "2", "column": "value", "before": 20.0, "after": 30.0}
CHARGED = "SELECT full_term_premium, premium_charged, total_charged FROM transaction_details"
ITEMS = "SELECT item, value, item_premium FROM items ORDER BY item"


@pytest.mark.parametrize(("made", "stage"), [(final, "final"), (bound, "bound")])
def test_a_premium_the_changes_move_is_asked_about_then_changed_at_the_stage_it_is_at(
    book: QuoteBook, store: Target, made: Any, stage: str
) -> None:
    quote = made(book)
    before = held(store)
    dearer = _dearer(book, quote)

    asked = amend(book, quote, **dearer)

    assert (asked.charges, asked.fails, asked.problem) == ([PREMIUM], [], None)
    assert asked.ways == ("change", "keep")
    # Nothing is written until it is answered, nor of an answer to something else, or without why.
    other = _answer(amend(book, quote, _moved(book, quote), amended=dearer["amended"]), "change")
    assert amend(book, quote, **dearer, answer=other) == asked
    with pytest.raises(QuoteStoreError, match="Give a reason for amending it"):
        amend(book, quote, **dearer, answer=_answer(asked, "change", "  "))
    assert (held(store), book.get("A-1", 1)) == (before, quote)

    done = amend(book, quote, **dearer, answer=_answer(asked, "change", " Worth more "))

    after = done.quote
    assert sql(store, CHARGED) == [(620.0, 620.0, 620.0)]
    assert sql(store, ITEMS) == [(1, 10.0, 200.0), (2, 30.0, 432.4)]
    assert sql(store, "SELECT total_premium FROM premium") == [(632.4,)]
    assert (after.stage, after.priced_release) == (stage, LATER)
    assert (after.final_at, after.locked_at) == (quote.final_at, quote.locked_at)
    assert (after.saved_at, after.saved_by) == (quote.saved_at, quote.saved_by)
    assert after.details["validation_passed"] is True
    assert (after.version, after.content_version) == (quote.version + 1, quote.version + 1)
    assert done.charge.premium.charged == 620.0
    entry = book.activity("A-1", 1).entries[-1]
    assert (entry.action, entry.actor, entry.reason) == ("amended", JO, "Worth more")
    assert (entry.changes, entry.kept) == ([WORTH, PREMIUM], [])
    assert (entry.priced_release, entry.charge) == (LATER, done.charge)
    # Every price it had is the history's to tell, as nothing of them is left in the tables.
    was = remembered(store)["held"]
    assert was.keys() == {table.name for table in FORM.data_schema.tables}
    assert [(row["value"], row["item_premium"]) for row in was["items"]] == [
        (10.0, 200.0),
        (20.0, 312.4),
    ]
    assert [row["total_premium"] for row in was["premium"]] == [512.4]
    assert [row["total_charged"] for row in was["transaction_details"]] == [500.0]
    assert [row["priced_release"] for row in was["quote_details"]] == [RELEASE]


@pytest.mark.parametrize("made", [final, bound])
def test_a_premium_kept_is_kept_whole_with_what_it_came_to_in_the_history(
    book: QuoteBook, store: Target, made: Any
) -> None:
    quote = made(book)
    before = held(store, "items")
    dearer = _dearer(book, quote)
    asked = amend(book, quote, **dearer)

    done = amend(book, quote, **dearer, answer=_answer(asked, "keep"))

    assert held(store, "items") == before
    assert sql(store, ITEMS) == [(1, 10.0, 200.0), (2, 30.0, 312.4)]
    assert (done.quote.stage, done.quote.priced_release) == (quote.stage, RELEASE)
    assert done.charge.premium.charged == 500.0
    entry = book.activity("A-1", 1).entries[-1]
    assert (entry.reason, entry.changes, entry.kept) == (
        "Agreed with the broker",
        [WORTH],
        [PREMIUM],
    )
    assert (entry.priced_release, entry.charge) == (None, None)
    assert "held" not in remembered(store)


def test_what_a_quote_charges_is_what_the_write_that_last_priced_it_worked_out(
    book: QuoteBook,
) -> None:
    def charged() -> float | None:
        charge = book.read("A-1", 1).charge
        return None if charge is None else charge.premium.charged

    quote = final(book)
    quote = amend(book, quote, _moved(book, quote), **DEARER_RATES).quote
    assert charged() == 500.0
    dearer = _dearer(book, quote)
    answer = _answer(amend(book, quote, **dearer), "change")
    quote = amend(book, quote, **dearer, answer=answer).quote
    assert charged() == 620.0
    values = sheets(book, quote)
    values["policy"][0]["address"] = "3 Mid Ln"
    at = {"amended": priced_at(700.0), "stored": priced_at(700.0)}
    quote = amend(book, quote, values, **at).quote
    assert charged() == 620.0
    # Bound since, so an MTA of it is worked out from that.
    assert bind(book, quote).stage == "bound"

    undone = undo(book, book.get("A-1", 1))
    draft = book.reopen("A-1", 1, version=undone.version, actor=ANA, reason="A new survey")
    save(book, draft, values=VALUES, priced=False)
    assert charged() is None


def test_the_docs_sql_lists_what_an_amendment_adds_on_its_day_and_what_an_undo_takes_back(
    book: QuoteBook, store: Target
) -> None:
    _, _, ledger = documented_sql("What each entry charged", store.backend)

    def amended(quote: Any, worth: str, way: str, **amounts: float) -> Any:
        values = sheets(book, quote)
        values["items"][1]["value"] = worth
        [(stands,)] = sql(store, "SELECT full_term_premium FROM transaction_details")
        at = {
            "amended": priced_at(transaction_details={**AMOUNTS, **amounts}),
            "stored": priced_at(stands),
        }
        asked = amend(book, quote, values, **at)
        return amend(book, quote, values, **at, answer=_answer(asked, way)).quote

    # What is changed while the quote is final is in the charge made as it is bound.
    quote = amended(final(book), "30", "change", full_term_premium=620.0)
    quote = bind(book, quote)
    quote = amended(quote, "40", "change", full_term_premium=700.0, fee=25.0)
    # Neither of these adds anything: the premium kept, and a wording that moves none.
    quote = amended(quote, "50", "keep", full_term_premium=800.0, fee=25.0)
    quote = amend(
        book, quote, _moved(book, quote), amended=priced_at(700.0), stored=priced_at(700.0)
    ).quote
    quote = amended(quote, "15", "change", full_term_premium=610.0, fee=25.0)
    undo(book, quote)

    listed = sql(store, ledger)

    assert [(row[4], row[5]) for row in listed] == [
        ("bound", 620.0),
        ("amended", 105.0),
        ("amended", -90.0),
        ("undone", -635.0),
    ]
    assert [row[1] for row in listed] == [ANA, JO, JO, ANA]


@pytest.mark.parametrize(
    "edit",
    [
        lambda items: items.append({"described": "Van"}),
        lambda items: items.pop(0),
        lambda items: items.insert(0, {"described": "Van"}),
        lambda items: items[1].clear(),
    ],
    ids=["added", "taken off", "moved", "emptied"],
)
def test_a_priced_tables_rows_change_with_the_price_of_them(
    book: QuoteBook, store: Target, edit: Any
) -> None:
    """Its price is of the rows it was made on, so none of it is kept, whatever it comes to."""
    quote = bound(book)
    values = sheets(book, quote)
    edit(values["items"])
    placed = [at for at, row in enumerate(values["items"], 1) if row.get("described")]
    items = [{"item": item, "item_premium": 100.0 * item} for item in range(1, len(placed) + 1)]

    with pytest.raises(QuoteLockedError, match="A-1/1 could not be priced with these changes: No"):
        amend(book, quote, values, amended="No rate for a van.")
    assert amend(book, quote, values, amended=priced_at(620.0, items=items)).ways == ("change",)
    amend(book, quote, values, amended=priced_at(items=items))

    assert sql(store, "SELECT item, item_premium FROM items ORDER BY item") == [
        (at, 100.0 * number) for number, at in enumerate(placed, 1)
    ]
    assert of(book.activity("A-1", 1).entries[-1].changes, "items")


def test_a_check_the_changes_break_is_asked_about_on_a_bound_quote_and_refused_on_a_final_one(
    book: QuoteBook,
) -> None:
    fails = priced_at(premium={"total_premium": None})
    waiting = final(book, "F-1")
    why = "F-1/1 is final, and with these changes would not pass: .*Reopen it to make them"
    with pytest.raises(QuoteLockedError, match=why):
        amend(book, waiting, _moved(book, waiting), amended=fails)
    assert book.get("F-1", 1) == waiting

    quote = bound(book)
    values = _moved(book, quote)
    asked = amend(book, quote, values, amended=fails)
    assert (asked.charges, len(asked.fails), asked.ways) == ([], 1, ("change",))
    done = amend(book, quote, values, amended=fails, answer=_answer(asked, "change")).quote
    assert (done.stage, done.details["validation_passed"]) == ("bound", False)
    assert book.activity("A-1", 1).entries[-1].fails == asked.fails


def test_a_bound_quote_without_a_price_keeps_the_one_it_has_for_a_reason(
    book: QuoteBook, store: Target
) -> None:
    quote = bound(book)
    values = _moved(book, quote)
    unpriced = {"amended": "No rate for Low Rd."}
    asked = amend(book, quote, values, **unpriced)
    assert (asked.problem, asked.ways) == ("No rate for Low Rd.", ("keep",))

    amend(book, quote, values, **unpriced, answer=_answer(asked, "keep"))

    assert sql(store, CHARGED) == [(500.0, 500.0, 500.0)]
    entry = book.activity("A-1", 1).entries[-1]
    assert (entry.problem, entry.kept, len(entry.changes)) == ("No rate for Low Rd.", [], 1)


# ── What refuses one ────────────────────────────────────────────────────────


def _refused(book: QuoteBook, quote: Any, values: Any, why: str) -> None:
    """Refused as it is worked out, before anything is priced, with nothing written."""
    at = {"version": quote.version, "actor": JO, "at": book.now()}
    with pytest.raises(QuoteStoreError, match=why):
        book.amendment(quote.reference, quote.option, values=values, **at)
    assert book.get(quote.reference, quote.option).version == quote.version


def test_only_what_an_amendment_changes_is_held_to_its_columns_rules(store: Target) -> None:
    store.make(FORM)
    with opened_on(store, FORM) as book:
        quote = bind(book, final(book))
        values = sheets(book, quote)
        values["policy"][0]["address"] = ""
        values["policy"][0]["cover_limit"] = "-1"
        values["clauses"].append({"clause": "D"})
        with pytest.raises(QuoteNotReadyError) as refused:
            amend(book, quote, values)
        assert len(refused.value.failing) == 3
        assert "Address" in refused.value.failing[0]
        assert "Limit" in refused.value.failing[1]
        assert "D" in refused.value.failing[2]
        values = sheets(book, quote)
        values["policy"][0]["cover_limit"] = "lots"
        _refused(book, quote, values, "Limit")

    stricter = form_of(limit_from=5000)
    with opened_on(store, stricter) as book:
        values = sheets(book, quote)
        values["policy"][0]["address"] = "2 Low Rd"
        # The limit agreed is one the form no longer takes, and nobody typed it.
        assert amend(book, quote, values).values["policy"][0]["address"] == "2 Low Rd"


@pytest.mark.parametrize("rates", [{}, DEARER_RATES], ids=["priced again", "price kept"])
def test_the_quotes_name_and_what_the_app_sets_stand(
    book: QuoteBook, rates: dict[str, Any]
) -> None:
    quote = bound(book)
    values = sheets(book, quote)
    set_by_the_app = {"quote_name": "Other", "assignee": JO, "stage": "draft"}
    values["quote_details"][0].update(set_by_the_app)
    _refused(book, quote, values, "Nothing of A-1/1 has changed")

    # A page that sends other administration sends nothing: it is taken as stored.
    values["quote_details"][0].update(insured="Acme Ltd")
    after = amend(book, quote, values, **rates).quote
    assert after.details["quote_name"] == "Fleet"
    assert (after.details["insured"], after.assignee, after.stage) == ("Acme Ltd", ANA, "bound")


def _dated(book: QuoteBook, quote: Any, **dates: str) -> dict[str, Any]:
    values = sheets(book, quote)
    values["quote_details"][0].update(dates)
    return values


@pytest.mark.parametrize("rates", [{}, DEARER_RATES], ids=["priced again", "price kept"])
def test_the_dates_of_a_policy_change_to_those_it_could_be_bound_with(
    book: QuoteBook, rates: dict[str, Any]
) -> None:
    waiting, quote = final(book, "F-1"), bound(book)
    for dates, why in (
        ({"expiry_date": ""}, "without a value in Expiry date"),
        ({"inception_date": "2028-01-01"}, "with its Inception date after its Expiry date"),
    ):
        _refused(book, quote, _dated(book, quote, **dates), f"A-1/1 is bound, so.* {why}")
        # One not bound yet is held to them as it is bound.
        waiting = amend(book, waiting, _dated(book, waiting, **dates), **rates).quote
        with pytest.raises(QuoteNotReadyError, match=f"F-1/1 cannot be bound {why}"):
            bind(book, waiting)
        waiting = amend(book, waiting, _dated(book, waiting, **POLICY_YEAR), **rates).quote

    after = amend(book, quote, _dated(book, quote, inception_date="2027-02-01"), **rates).quote

    assert after.details["inception_date"] == "2027-02-01"
    assert after.stage == "bound"
    with pytest.raises(QuoteNotReadyError, match="must be from 1 February 2027"):
        change(book, after, effective_date="2027-01-31")
    assert of(book.activity("A-1", 1).entries[-1].changes, "quote_details") == [
        (None, "inception_date", "2027-01-01", "2027-02-01")
    ]


def test_the_dates_of_a_term_meet_those_beside_it(book: QuoteBook) -> None:
    first = bound(book)
    year = {"inception_date": "2028-01-01", "expiry_date": "2028-12-31"}
    typed = {**VALUES, "quote_details": [{**VALUES["quote_details"][0], **year}]}
    source = Source("A-1", 1, "renewal", continues=True)
    renewed = save(
        book,
        make(book, None, source=source, values=typed),  # type: ignore[arg-type]
        values=typed,
        document=DOCUMENT,
    )
    # Until the next term is bound this one's dates are its own to change.
    first = amend(book, first, _dated(book, first, expiry_date="2027-12-30")).quote
    first = amend(book, first, _dated(book, first, expiry_date="2027-12-31")).quote
    ready = book.finalise("A-1", 2, version=renewed.version, actor=ANA, release=RELEASE)
    second = bind(book, ready)

    early = _dated(book, second, inception_date="2027-12-31")
    before = (
        "with its Inception date before 1 January 2028, the first day the term before it does not "
        "cover"
    )
    _refused(book, second, early, f"A-1/2 is bound, so it cannot be left {before}")
    late = _dated(book, first, expiry_date="2028-01-31")
    stand = "A-1/2 is bound for the next term, so the policy dates of A-1/1 stand"
    _refused(book, first, late, stand)
    # All else of it can still be amended.
    assert amend(book, first, _moved(book, first)).quote.stage == "bound"


def test_what_a_quote_is_and_charges_is_no_amendments_to_change(
    book: QuoteBook, store: Target
) -> None:
    """Nobody types any of it on a quote, so what is sent of it is not read."""
    quote = bound(book)
    charged = sql(store, "SELECT * FROM transaction_details")
    values = sheets(book, quote)
    values["transaction_details"][0].update(
        transaction_type="mta", effective_date=MIDYEAR, fee="30", premium_override="0"
    )
    _refused(book, quote, values, "Nothing of A-1/1 has changed")

    values["policy"][0]["address"] = "2 Low Rd"
    amend(book, quote, values)
    assert sql(store, "SELECT * FROM transaction_details") == charged
    [change] = book.activity("A-1", 1).entries[-1].changes
    assert (change["table"], change["column"]) == ("policy", "address")


def test_rows_that_are_not_those_opened_are_refused(book: QuoteBook) -> None:
    quote = bound(book)
    for rows in (["A", "A", "C"], ["A", "B", "Z"], [True, "B", "C"]):
        values = sheets(book, quote)
        for row, key in zip(values["clauses"], rows, strict=True):
            row["$row"] = key
        _refused(book, quote, values, "not those A-1/1 was opened with")
    # An index typed on two rows, or on none.
    for clause in ("B", ""):
        values = sheets(book, quote)
        values["clauses"][0]["clause"] = clause
        with pytest.raises(QuoteValuesError, match="Clause|clause"):
            amend(book, quote, values)


def test_an_amendment_holds_back_no_later_change(book: QuoteBook) -> None:
    """It corrects what the entry has said all along, so it has no date of its own."""
    quote = bound(book)
    values = sheets(book, quote)
    values["policy"][0]["address"] = "2 Low Rd"

    first = amend(book, quote, values).quote

    made = change(book, first, effective_date=POLICY_YEAR["inception_date"])
    assert (made.stage, made.out_of_date) == ("quote", None)


# ── Which quotes take one ───────────────────────────────────────────────────


def _alternative(book: QuoteBook) -> Any:
    first = final(book)
    made = make(book, None, source=Source("A-1", 1, "alternative"), values=VALUES)  # type: ignore[arg-type]
    second = save(book, made, values=VALUES, document=DOCUMENT)
    second = book.finalise("A-1", 2, version=second.version, actor=ANA, release=RELEASE)
    return first, second


def test_a_final_quote_and_the_policys_current_version_alone_take_one(book: QuoteBook) -> None:
    def take(quote: Any, why: str) -> None:
        with pytest.raises(QuoteLockedError, match=why):
            book.amending(quote.reference, quote.option)

    draft = make(book, "D-1", values=VALUES)
    take(draft, "D-1/1 still takes changes: save it instead")
    first, second = _alternative(book)
    assert book.amending("A-1", 2).opened.quote == second
    sold = bind(book, first)
    assert book.amending("A-1", 1).opened.quote == sold
    # A final option takes one beside the one bound, as it takes a Reopen, until it is closed.
    values = sheets(book, second)
    values["policy"][0]["address"] = "2 Low Rd"
    beside = amend(book, second, values).quote
    assert (beside.stage, beside.bound_option) == ("final", 1)
    given = {"version": beside.version, "actor": ANA, "reason": "Went elsewhere"}
    closed = book.record_outcome("A-1", 2, outcome="not_taken_up", **given)
    take(closed, "A-1/2 is not taken up: reopen it, giving a reason, to change it")
    changed = change(book, sold)
    take(changed, "A-1/3 still takes changes")
    typed = {**VALUES, **entry_rows(AS_AN_MTA)}
    mta = action(book, save(book, changed, values=typed, document=DOCUMENT))
    # An MTA is changed by another, or undone.
    take(mta, "A-1/3 is actioned: make another MTA to change the policy, or undo this one")
    take(book.get("A-1", 1), "A-1/3 is actioned: make an MTA of it rather than amend A-1/1")
    ends = {"effective_date": MIDYEAR, "cancellation_reason": "Sold"}
    ended = {**typed, "transaction_details": [ends]}
    over = change(book, mta, "cancellation")
    action(book, save(book, over, values=ended, document=DOCUMENT))
    take(book.get("A-1", 3), "A-1/3 is actioned: make another MTA")
    take(book.get("A-1", 4), "A-1/4 cancels the policy")

    other = final(book, "E-1")
    archived = book.archive("E-1", 1, version=other.version, actor=ANA)
    take(archived, "archived")


@pytest.mark.parametrize(
    ("days", "passed", "why"),
    [
        (30, timedelta(days=29, hours=23), None),
        (30, timedelta(days=30), "A-1/1 was bound more than 30 days ago: make an MTA"),
        (1, timedelta(hours=23), None),
        (1, timedelta(days=1), "A-1/1 was bound more than 1 day ago: make an MTA"),
        (0, timedelta(0), "A-1/1 is bound: make an MTA"),
    ],
)
@pytest.mark.repeats_sqlite
def test_a_bound_quote_takes_one_for_the_days_its_form_gives_since_it_was_last_bound(
    store: Target, days: int, passed: timedelta, why: str | None
) -> None:
    form = FORM.model_copy(update={"amend_days": days})
    store.make(form)
    clock = Clock()
    with opened_on(store, form, clock) as book:
        # Bound long before and undone, and saved, noted and given to another since it was last.
        first = bound(book)
        clock.now += timedelta(days=400)
        quote = bind(book, undo(book, first))
        assert quote.locked_at == clock.now
        assert book.policy("A-1").entries[0].locked_at == quote.locked_at
        # The clock moves a second as it is read, so to the very moment that much has passed.
        read = timedelta(seconds=1)
        clock.now = quote.locked_at + passed - read
        reasons = blocked_actions(quote, form, RELEASE, quote.locked_at + passed)
        assert ("amend" in reasons) == (why is not None)

        if why is None:
            amended = amend(book, quote, _moved(book, quote)).quote
            # An amendment gives it no more of them.
            assert amended.locked_at == quote.locked_at
            clock.now = quote.locked_at + timedelta(days=days) - read
            quote, why = amended, "make an MTA to change it"
        with pytest.raises(QuoteLockedError, match=why):
            book.amending("A-1", 1)
        # The change is an MTA then, as it can be before too.
        assert change(book, quote).kind == "mta"

        # One final has no such days.
        waiting = final(book, "F-1")
        clock.now += timedelta(days=400)
        assert amend(book, waiting, _moved(book, waiting)).quote.stage == "final"


def test_an_amendment_begun_in_time_is_refused_once_the_days_have_passed(store: Target) -> None:
    """What is typed takes as long as it takes: the days are counted as it is worked out, and
    again as it is written."""
    store.make(FORM)
    clock = Clock()
    with opened_on(store, FORM, clock) as book:
        quote = bound(book)
        values = _moved(book, quote)
        written = sent(book, quote, values)
        clock.now += timedelta(days=FORM.amend_days)
        late = "A-1/1 was bound more than 30 days ago"

        _refused(book, quote, values, late)
        with pytest.raises(QuoteLockedError, match=late):
            book.amend("A-1", 1, **written)
        assert sql(store, "SELECT address FROM policy") == [("1 High St",)]
        assert book.get("A-1", 1) == quote


def test_a_quote_no_one_knows_when_was_bound_takes_an_mta(book: QuoteBook, store: Target) -> None:
    """As SQL can leave one, loaded without its history."""
    bound(book)
    store.run("DELETE FROM haute_activity WHERE action = 'bound'")
    quote = book.get("A-1", 1)
    assert (quote.stage, quote.locked_at) == ("bound", None)
    assert book.policy("A-1").entries[0].locked_at is None
    with pytest.raises(QuoteLockedError, match="A-1/1 is bound: make an MTA to change it"):
        book.amending("A-1", 1)
    assert change(book, quote).kind == "mta"


def test_an_amendment_leaves_a_change_at_quote_out_of_date_and_names_it_first(
    book: QuoteBook,
) -> None:
    quote = bound(book)
    changed = change(book, quote)
    archived = change(book, quote)
    book.archive("A-1", archived.option, version=archived.version, actor=ANA)

    assert book.amending("A-1", 1).leaves == ["A-1/2"]
    values = sheets(book, quote)
    values["policy"][0]["address"] = "2 Low Rd"
    amended = amend(book, quote, values).quote

    with pytest.raises(QuoteOutOfDateError):
        save(book, changed, values=VALUES, document=DOCUMENT)
    # It is out of date already, so the next amendment leaves nothing.
    assert book.amending("A-1", 1).leaves == []
    assert change(book, amended, effective_date="2027-09-01").out_of_date is None


# ── Two at once, and one sent twice ─────────────────────────────────────────


def test_an_amendment_sent_again_writes_once_and_one_overtaken_writes_nothing(
    book: QuoteBook, store: Target
) -> None:
    quote = bound(book)
    values = sheets(book, quote)
    values["policy"][0]["address"] = "2 Low Rd"
    written = sent(book, quote, values)
    key = written["operation"]
    first = book.amend("A-1", 1, **written)
    work = first.quote  # type: ignore[union-attr]

    replayed = book.replayed(key, JO, "amended", "A-1", 1)
    again = book.amend("A-1", 1, **{**written, "changes": []})
    assert replayed is not None
    assert replayed == again == first
    assert sql(store, "SELECT COUNT(*) FROM haute_activity WHERE action = 'amended'") == [(1,)]

    with pytest.raises(StaleQuoteError):
        amend(book, quote, values)
    values = sheets(book, work)
    values["policy"][0]["address"] = "3 Mid Ln"
    second = amend(book, work, values).quote
    with pytest.raises(WriteSupersededError):
        book.replayed(key, JO, "amended", "A-1", 1)
    # What was priced is what is written, or nothing is.
    values = sheets(book, second)
    values["policy"][0]["address"] = "4 End Ct"
    with pytest.raises(StaleQuoteError):
        amend(book, second, values, changes=[{"table": "policy", "row": None}])
    assert sql(store, "SELECT address FROM policy") == [("3 Mid Ln",)]


def _an_amendment_and_an_action_at_once_never_lose_the_wording(target: Target) -> None:
    target.make(FORM)
    typed = {**VALUES, "quote_details": [AS_AN_MTA]}
    with opened_on(target, FORM) as setting:
        policies = []
        for reference in ("A-1", "B-1"):
            quote = bound(setting, reference)
            made = save(setting, change(setting, quote), values=typed, document=DOCUMENT)
            policies.append((reference, sent(setting, quote, _moved(setting, quote)), made))

    def amended(app: QuoteBook, policy: Any) -> Any:
        return app.amend(policy[0], 1, **policy[1]).quote

    # The amendment first: the MTA priced on the wording before it is then out of date.
    done, refused = _sent_as_the_first_was_checked(
        target,
        "_refuse_amend",
        lambda app: amended(app, policies[0]),
        lambda app: action(app, policies[0][2]),
        FORM,
    )
    assert done.version == policies[0][1]["version"] + 1
    assert isinstance(refused, QuoteOutOfDateError), refused
    # The MTA first: the version amended is then the policy no longer.
    done, refused = _sent_as_the_first_was_checked(
        target,
        "_refuse_unready",
        lambda app: action(app, policies[1][2]),
        lambda app: amended(app, policies[1]),
        FORM,
    )
    assert done.stage == "actioned"
    assert isinstance(refused, QuoteStoreError), refused
    assert sql(target, "SELECT address FROM policy WHERE quote_reference = 'B-1'") == [
        ("1 High St",),
        ("1 High St",),
    ]


def test_an_amendment_and_an_action_at_once_never_lose_the_wording(store: Target) -> None:
    _an_amendment_and_an_action_at_once_never_lose_the_wording(store)


def test_an_amendment_and_an_action_at_once_on_a_locking_sql_server(
    sqlserver_locking: Target,
) -> None:
    _an_amendment_and_an_action_at_once_never_lose_the_wording(sqlserver_locking)
