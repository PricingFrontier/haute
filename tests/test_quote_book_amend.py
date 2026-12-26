"""The book's amendments (specs/workbench, Amend): the details of a final or a bound quote
changed at the price it was agreed at. What one changes, writes and refuses; which row of a
table each row of the sheets is; which quotes take one, and for how long once bound; what it
leaves out of date; and that it holds back no later change.
Each test runs on SQLite and on each SQL Server or PostgreSQL server the
environment names, as tests/test_quote_book.py's do."""

# The fixtures the files share are imported, and each test names those it takes.
# ruff: noqa: F401, F811

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta
from typing import Any

import pytest

from haute._quote_store import (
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
from haute._workbench_form import FormSpec, details_home, with_own_tables
from tests._store_servers import Target
from tests._workbench_helpers import entry_rows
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


def form_of(covers: tuple[str, ...] = COVERS, limit_from: int = 0) -> FormSpec:
    """A policy whose sheets hide its breakdown wording while it has no breakdown cover, clauses
    under a typed index, interests numbered, covers of an index of values, and items whose premium
    is kept beside them."""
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
                                            "conditions": [
                                                {
                                                    "table": "policy",
                                                    "column": "breakdown",
                                                    "op": "ticked",
                                                    "values": [],
                                                }
                                            ],
                                        },
                                    ),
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


def amend(book: QuoteBook, quote: Any, values: Any, **kwargs: Any) -> Any:
    """*quote* amended as the app amends it with no warning: worked out, then written."""
    over = {"version": quote.version, "values": values}
    work = book.amendment(quote.reference, quote.option, **over)
    given = {"operation": op(), "actor": JO, "changes": work.changes, **kwargs}
    return book.amend(quote.reference, quote.option, **{**over, **given})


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


@pytest.mark.parametrize(("made", "stage"), [(final, "final"), (bound, "bound")])
def test_a_wording_changes_on_that_quote_alone_and_its_stage_and_price_stand(
    book: QuoteBook, store: Target, made: Any, stage: str
) -> None:
    quote = made(book)
    before = {
        name: sql(store, f"SELECT * FROM {name} ORDER BY quote_option")
        for name in ("transaction_details", "premium", "items", "clauses", "interests", "covers")
    }
    dated = "SELECT change_date, change_from_inception FROM quote_details ORDER BY quote_option"
    days = sql(store, dated)
    values = sheets(book, quote)
    values["policy"][0]["address"] = "2 Low Rd"

    after = amend(book, quote, values).quote

    assert sql(
        store, f"SELECT address, cover_limit FROM policy WHERE quote_option = {quote.option}"
    ) == [("2 Low Rd", 1000.0)]
    assert {("1 High St",)} >= set(
        sql(store, f"SELECT address FROM policy WHERE quote_option <> {quote.option}")
    )
    for name, rows in before.items():
        assert sql(store, f"SELECT * FROM {name} ORDER BY quote_option") == rows
    assert sql(store, dated) == days
    # Everything the quote's row says of its stage, its price and its save stands.
    assert (after.stage, after.priced, after.priced_release) == (stage, True, RELEASE)
    assert (after.saved_at, after.saved_by) == (quote.saved_at, quote.saved_by)
    assert (after.final_by, after.locked_by) == (quote.final_by, quote.locked_by)
    assert after.details["validation_passed"] is True
    # What moves is its version, its contents and who changed it.
    assert after.version == after.content_version == quote.version + 1
    assert (after.details["modified_by"], after.details["haute_version"]) == (JO, HAUTE)
    entry = book.activity(quote.reference, quote.option).entries[-1]
    assert (entry.action, entry.actor) == ("amended", JO)
    assert (entry.version, entry.warnings, entry.reason) == (after.version, [], None)
    assert entry.changes == [
        {
            "table": "policy",
            "row": None,
            "column": "address",
            "before": "1 High St",
            "after": "2 Low Rd",
        }
    ]


def test_rows_are_told_by_the_row_they_were_and_only_what_changed_is_written(
    book: QuoteBook, store: Target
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

        work = book.amendment("A-1", 1, version=quote.version, values=values)
        done = amend(book, quote, values)

        assert of(work.changes, "interests") == [
            ("4", {"name": "Port", "since": "2027-09-01"}),
            ("1", {"name": "Bank", "ledger": "Bank"}),
        ]
        assert sorted(of(work.changes, "clauses")) == [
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
        # It opens again as it was left, and as it was priced.
        again = sheets(book, done.quote)
        assert [row.get("name") for row in again["interests"]] == ["Lessor", None, "Broker", "Port"]
        assert work.amended["clauses"] == done.values["clauses"]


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

        amend(book, quote, values)

        assert of(book.activity("A-1", 1).entries[-1].changes, "covers") == [
            ("Fire", "extent", "Full", None),
            ("Storm", {"extent": "Named"}),
        ]
        assert sql(store, "SELECT peril, extent FROM covers ORDER BY peril") == [
            ("Fire", None),
            ("Flood", None),
            ("Storm", "Named"),
            ("Theft", "Part"),
        ]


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

    hidden = amend(book, shown, values).quote

    wording = "SELECT breakdown, breakdown_wording, breakdown_agreed FROM policy"
    # The agreed price was made with it, so the wording the change itself hides stays.
    assert sql(store, wording) == [(0, "Hoists", 0)]
    assert book.activity("A-1", 1).entries[-1].changes[1:] == [
        {
            "table": "policy",
            "row": None,
            "column": "breakdown",
            "before": True,
            "after": False,
        }
    ]
    # And stays while something else is amended.
    values = sheets(book, hidden)
    values["policy"][0]["address"] = "3 Mid Ln"
    amend(book, hidden, values)
    assert sql(store, wording) == [(0, "Hoists", 0)]

    never = bound(book, "B-1")
    values = sheets(book, never)
    values["policy"][0]["breakdown"] = True
    amend(book, never, values)
    # One it shows starts as a save would write it: at its default, and unticked.
    assert sql(store, f"{wording} WHERE quote_reference = 'B-1'") == [(1, "As standard", 0)]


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


# ── What refuses one ────────────────────────────────────────────────────────


def _refused(book: QuoteBook, quote: Any, values: Any, why: str) -> None:
    """Refused as it is worked out, before anything is priced, with nothing written."""
    with pytest.raises(QuoteStoreError, match=why):
        book.amendment(
            quote.reference,
            quote.option,
            version=quote.version,
            values=values,
        )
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
def test_a_priced_tables_rows_stay_and_only_their_cells_change(
    book: QuoteBook, store: Target, edit: Any
) -> None:
    quote = bound(book)
    for held, instead in ((final(book, "F-1"), "reopen it"), (quote, "make an MTA")):
        values = sheets(book, held)
        edit(values["items"])
        _refused(book, held, values, f"The rows of items are priced.*: {instead} instead")

    values = sheets(book, quote)
    values["items"][1]["described"] = "Lorry"
    amend(book, quote, values)
    held = "SELECT item, described, item_premium FROM items WHERE quote_reference = 'A-1'"
    assert sql(store, f"{held} ORDER BY item") == [(1, "Crane", 200.0), (2, "Lorry", 312.4)]


@pytest.mark.parametrize(
    ("typed", "why"),
    [
        ({"quote_name": "Other"}, "neither the name"),
        ({"inception_date": "2027-01-02"}, "nor its dates"),
    ],
)
def test_the_quotes_name_and_dates_and_what_the_app_sets_stand(
    book: QuoteBook, typed: dict[str, str], why: str
) -> None:
    quote = bound(book)
    values = sheets(book, quote)
    for name, value in typed.items():
        values[details_home(name)][0][name] = value
    _refused(book, quote, values, why)

    # A page that sends other administration sends nothing: it is taken as stored.
    values = sheets(book, quote)
    values["quote_details"][0].update(insured="Acme Ltd", assignee=JO, stage="draft")
    after = amend(book, quote, values).quote
    assert (after.details["insured"], after.assignee, after.stage) == ("Acme Ltd", ANA, "bound")


def test_what_a_quote_is_and_charges_is_no_amendments_to_change(
    book: QuoteBook, store: Target
) -> None:
    """Nobody types any of it on a quote, so what is sent of it is not read."""
    quote = bound(book)
    held = sql(store, "SELECT * FROM transaction_details")
    values = sheets(book, quote)
    values["transaction_details"][0].update(
        transaction_type="mta", effective_date=MIDYEAR, fee="30", premium_override="0"
    )
    _refused(book, quote, values, "Nothing of A-1/1 has changed")

    values["policy"][0]["address"] = "2 Low Rd"
    amend(book, quote, values)
    assert sql(store, "SELECT * FROM transaction_details") == held
    [kept] = book.activity("A-1", 1).entries[-1].changes
    assert (kept["table"], kept["column"]) == ("policy", "address")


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

    assert first.earliest == quote.earliest == POLICY_YEAR["inception_date"]
    made = change(book, first, effective_date=POLICY_YEAR["inception_date"])
    assert (made.earliest, made.out_of_date) == (first.earliest, None)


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
        work = book.amendment("A-1", 1, version=quote.version, values=values)
        clock.now += timedelta(days=FORM.amend_days)
        late = "A-1/1 was bound more than 30 days ago"

        with pytest.raises(QuoteLockedError, match=late):
            book.amendment("A-1", 1, version=quote.version, values=values)
        with pytest.raises(QuoteLockedError, match=late):
            book.amend(
                "A-1",
                1,
                operation=op(),
                version=quote.version,
                actor=JO,
                values=values,
                changes=work.changes,
            )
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
    key = op()
    first = amend(book, quote, values, operation=key)
    work = first.quote

    replayed = book.replayed(key, JO, "amended", "A-1", 1)
    again = book.amend(
        "A-1",
        1,
        operation=key,
        version=quote.version,
        actor=JO,
        values=values,
        changes=[],
    )
    assert replayed is not None
    assert replayed.quote == again.quote == work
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
            values = sheets(setting, quote)
            values["policy"][0]["address"] = "2 Low Rd"
            over = {"version": quote.version, "values": values}
            work = setting.amendment(reference, 1, **over)
            policies.append((reference, {**over, "changes": work.changes}, made))

    def amended(app: QuoteBook, policy: Any) -> Any:
        return app.amend(policy[0], 1, operation=op(), actor=JO, **policy[1]).quote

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
