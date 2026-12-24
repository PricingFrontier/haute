"""The book's endorsements (specs/workbench, Endorse): the wording of a final, bound or actioned
quote changed at the price it was agreed at. What one changes, writes and refuses; which row of a
table each row of the sheets is; what it leaves out of date; and the earliest day a change can take
effect on after it. Each test runs on SQLite and on each SQL Server or PostgreSQL server the
environment names, as tests/test_quote_book.py's do."""

# The fixtures the files share are imported, and each test names those it takes.
# ruff: noqa: F401, F811

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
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

#: The day the endorsements below take effect on, inside the policy's year.
AUTUMN = date(2027, 9, 1)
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


def opened_on(store: Target, form: FormSpec) -> QuoteBook:
    return open_book(
        store.url,
        form,
        environment=store.environment,
        haute_version=HAUTE,
        clock=Clock(),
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


def endorse(book: QuoteBook, quote: Any, values: Any, day: date = AUTUMN, **kwargs: Any) -> Any:
    """*quote* endorsed as the app endorses it with no warning: worked out, then written."""
    over = {"version": quote.version, "values": values, "effective_date": day}
    work = book.endorsement(quote.reference, quote.option, **over)
    given = {"operation": op(), "actor": JO, "changes": work.changes, **kwargs}
    return book.endorse(quote.reference, quote.option, **{**over, **given})


def sheets(book: QuoteBook, quote: Any) -> dict[str, Any]:
    """The sheets as *quote* opens on them to endorse."""
    held: dict[str, Any] = book.endorsing(quote.reference, quote.option).opened.values
    return held


def of(changes: list[dict[str, Any]], table: str) -> list[tuple[Any, ...]]:
    """*changes* of one table, each as its row and what it says."""
    kinds = ("column", "before", "after", "added", "removed")
    return [
        (one["row"], *(one[kind] for kind in kinds if kind in one))
        for one in changes
        if one["table"] == table
    ]


# ── What it changes ─────────────────────────────────────────────────────────


def _mta(book: QuoteBook) -> Any:
    bound = bind(book, final(book))
    made = change(book, bound)
    typed = {**VALUES, **entry_rows(AS_AN_MTA)}
    return action(book, save(book, made, values=typed, document=DOCUMENT))


@pytest.mark.parametrize(
    ("made", "stage"),
    [(final, "final"), (lambda book: bind(book, final(book)), "bound"), (_mta, "actioned")],
)
def test_a_wording_changes_on_that_quote_alone_at_the_price_it_was_agreed_at(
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

    after = endorse(book, quote, values).quote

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
    assert (entry.action, entry.actor, entry.effective_date) == ("endorsed", JO, AUTUMN)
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
    quote = final(book)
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

        work = book.endorsement(
            "A-1", 1, version=quote.version, values=values, effective_date=AUTUMN
        )
        done = endorse(book, quote, values)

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
        assert work.endorsed["clauses"] == done.values["clauses"]


def test_the_row_of_a_value_allowed_since_is_added_once_something_is_typed_in_it(
    store: Target,
) -> None:
    """Every row an index of values gives opens on the sheets, that of a value the form has gained
    since the quote was saved among them, and one taken off the sheets is only emptied."""
    store.make(FORM)
    with opened_on(store, FORM) as book:
        quote = final(book)
    with opened_on(store, form_of((*COVERS, "Storm", "Ice"))) as book:
        values = sheets(book, quote)
        fire, flood, theft = values["covers"]
        values["covers"] = [{**fire, "extent": ""}, theft, {"peril": "Storm", "extent": "Named"}]

        endorse(book, quote, values)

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
    quote = final(book)
    values = sheets(book, quote)
    values["policy"][0]["cover_limit"] = " 1000.00 "
    values["interests"][0]["name"] = "Bank "

    with pytest.raises(QuoteStoreError, match="Nothing of A-1/1 has changed"):
        endorse(book, quote, values)
    assert book.get("A-1", 1).version == quote.version


def test_what_the_sheets_hide_is_left_as_it_is_stored_and_what_an_endorsement_shows_is_written(
    book: QuoteBook, store: Target
) -> None:
    covered = {"address": "1 High St", "breakdown": True, "breakdown_wording": "Hoists"}
    shown = final(book, values={**VALUES, "policy": [covered]})
    values = sheets(book, shown)
    values["policy"][0].update(address="2 Low Rd", breakdown=False, breakdown_wording="Typed")

    hidden = endorse(book, shown, values).quote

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
    # And stays while something else is endorsed.
    values = sheets(book, hidden)
    values["policy"][0]["address"] = "3 Mid Ln"
    endorse(book, hidden, values)
    assert sql(store, wording) == [(0, "Hoists", 0)]

    never = final(book, "B-1")
    values = sheets(book, never)
    values["policy"][0]["breakdown"] = True
    endorse(book, never, values)
    # One it shows starts as a save would write it: at its default, and unticked.
    assert sql(store, f"{wording} WHERE quote_reference = 'B-1'") == [(1, "As standard", 0)]


def test_a_row_the_form_no_longer_allows_is_left_as_it_is(store: Target) -> None:
    store.make(FORM)
    with opened_on(store, FORM) as book:
        quote = bind(book, final(book))
    with opened_on(store, form_of(("Flood", "Theft"))) as book:
        opened = book.endorsing("A-1", 1).opened
        values = opened.values
        values["covers"][1]["extent"] = "Whole"

        endorse(book, quote, values)

        assert opened.dropped == ["covers row 3 (Fire)"]
        assert sql(store, "SELECT peril, extent FROM covers ORDER BY peril") == [
            ("Fire", "Full"),
            ("Flood", None),
            ("Theft", "Whole"),
        ]


# ── What refuses one ────────────────────────────────────────────────────────


def _refused(book: QuoteBook, quote: Any, values: Any, why: str, day: date = AUTUMN) -> None:
    """Refused as it is worked out, before anything is priced, with nothing written."""
    with pytest.raises(QuoteStoreError, match=why):
        book.endorsement(
            quote.reference,
            quote.option,
            version=quote.version,
            values=values,
            effective_date=day,
        )
    assert book.get(quote.reference, quote.option).version == quote.version


def test_only_what_an_endorsement_changes_is_held_to_its_columns_rules(store: Target) -> None:
    store.make(FORM)
    with opened_on(store, FORM) as book:
        quote = bind(book, final(book))
        values = sheets(book, quote)
        values["policy"][0]["address"] = ""
        values["policy"][0]["cover_limit"] = "-1"
        values["clauses"].append({"clause": "D"})
        with pytest.raises(QuoteNotReadyError) as refused:
            endorse(book, quote, values)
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
        assert endorse(book, quote, values).values["policy"][0]["address"] == "2 Low Rd"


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
    quote = final(book)
    values = sheets(book, quote)
    edit(values["items"])
    _refused(book, quote, values, "The rows of items are priced")

    values = sheets(book, quote)
    values["items"][1]["described"] = "Lorry"
    endorse(book, quote, values)
    assert sql(store, "SELECT item, described, item_premium FROM items ORDER BY item") == [
        (1, "Crane", 200.0),
        (2, "Lorry", 312.4),
    ]


@pytest.mark.parametrize(
    ("typed", "why"),
    [
        ({"quote_name": "Other"}, "neither the name"),
        ({"inception_date": "2027-01-02"}, "nor its dates"),
        ({"effective_date": MIDYEAR}, "neither what A-1/1 is nor what it charges"),
    ],
)
def test_the_quotes_name_and_dates_and_what_the_app_sets_stand(
    book: QuoteBook, typed: dict[str, str], why: str
) -> None:
    quote = final(book)
    values = sheets(book, quote)
    for name, value in typed.items():
        values[details_home(name)][0][name] = value
    _refused(book, quote, values, why)

    # A page that sends other administration sends nothing: it is taken as stored.
    values = sheets(book, quote)
    values["quote_details"][0].update(insured="Acme Ltd", assignee=JO, stage="draft")
    after = endorse(book, quote, values).quote
    assert (after.details["insured"], after.assignee, after.stage) == ("Acme Ltd", ANA, "final")


def test_what_a_quote_charges_is_no_endorsements_to_change(book: QuoteBook, store: Target) -> None:
    made = change(book, bind(book, final(book)))
    typed = {
        **VALUES,
        "quote_details": [AS_AN_MTA],
        "transaction_details": [{"mta_fee": "25", "override_reason": "Agreed"}],
    }
    quote = action(book, save(book, made, values=typed, document=DOCUMENT))
    held = "SELECT mta_fee, premium_override FROM transaction_details WHERE quote_option = 2"
    for changed in ({"mta_fee": "30"}, {"premium_override": "0"}, {"override_reason": ""}):
        values = sheets(book, quote)
        values["policy"][0]["address"] = "2 Low Rd"
        values["transaction_details"][0].update(changed)
        _refused(book, quote, values, "neither what A-1/2 is nor what it charges")

    # Sent as they are, or what nobody types there, they stand.
    values = sheets(book, quote)
    values["policy"][0]["address"] = "2 Low Rd"
    values["transaction_details"][0].update(mta_fee="25.00", total_charged="1")
    after = endorse(book, quote, values).quote
    assert sql(store, held) == [(25.0, None)]
    [change_kept] = book.activity("A-1", 2).entries[-1].changes
    assert (after.option, change_kept["column"]) == (2, "address")


def test_rows_that_are_not_those_opened_are_refused(book: QuoteBook) -> None:
    quote = final(book)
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
            endorse(book, quote, values)


def test_an_effective_date_is_in_the_period_and_not_before_the_last_change(
    book: QuoteBook,
) -> None:
    quote = bind(book, final(book))
    values = sheets(book, quote)
    values["policy"][0]["address"] = "2 Low Rd"
    for day in (date(2026, 12, 31), date(2028, 1, 1)):
        _refused(book, quote, values, "must be from 1 January 2027 to 31 December 2027", day)

    first = endorse(book, quote, values).quote
    assert (first.earliest, first.endorsed_from) == ("2027-09-01", "2027-09-01")
    values = sheets(book, first)
    values["policy"][0]["address"] = "3 Mid Ln"
    _refused(book, first, values, "A-1/1 was amended from 1 September 2027", date(2027, 8, 31))
    # An MTA would carry the wording early, and says why it is refused.
    with pytest.raises(QuoteStoreError, match="A-1/1 was amended from 1 September 2027"):
        change(book, first, effective_date="2027-08-15")
    assert change(book, first, effective_date="2027-09-01").earliest == "2027-09-01"
    assert endorse(book, first, values).quote.endorsed_from == "2027-09-01"


def test_a_final_quote_saved_again_is_held_to_its_own_dates_alone(book: QuoteBook) -> None:
    quote = final(book)
    values = sheets(book, quote)
    values["policy"][0]["address"] = "2 Low Rd"
    endorsed = endorse(book, quote, values).quote
    assert endorsed.endorsed_from == "2027-09-01"

    draft = book.amend("A-1", 1, version=endorsed.version, actor=ANA, reason="Dates")
    assert draft.endorsed_from == "2027-09-01"
    saved = save(book, draft, values=VALUES, document=DOCUMENT)

    assert (saved.endorsed_from, saved.earliest) == (None, POLICY_YEAR["inception_date"])
    assert (quote.endorsements, endorsed.endorsements, saved.endorsements) == (0, 1, 1)


# ── Which quotes take one ───────────────────────────────────────────────────


def _alternative(book: QuoteBook) -> Any:
    first = final(book)
    made = make(book, None, source=Source("A-1", 1, "alternative"), values=VALUES)  # type: ignore[arg-type]
    second = save(book, made, values=VALUES, document=DOCUMENT)
    second = book.finalise("A-1", 2, version=second.version, actor=ANA, release=RELEASE)
    return first, second


def test_the_policys_current_version_and_a_final_option_before_a_bind_take_one(
    book: QuoteBook,
) -> None:
    def take(quote: Any, why: str) -> None:
        with pytest.raises(QuoteLockedError, match=why):
            book.endorsing(quote.reference, quote.option)

    draft = make(book, "D-1", values=VALUES)
    take(draft, "D-1/1 still takes changes: save it instead")
    first, second = _alternative(book)
    assert book.endorsing("A-1", 2).opened.quote == second
    bound = bind(book, first)
    take(second, "amend it rather than A-1/2")
    changed = change(book, bound)
    take(changed, "A-1/3 still takes changes")
    typed = {**VALUES, **entry_rows(AS_AN_MTA)}
    mta = action(book, save(book, changed, values=typed, document=DOCUMENT))
    take(book.get("A-1", 1), "amend it rather than A-1/1")
    ends = {"effective_date": MIDYEAR, "cancellation_reason": "Sold"}
    ended = {**typed, "transaction_details": [ends]}
    over = change(book, mta, "cancellation")
    action(book, save(book, over, values=ended, document=DOCUMENT))
    take(book.get("A-1", 3), "amend it rather than A-1/3")
    take(book.get("A-1", 4), "A-1/4 cancels the policy")

    other = final(book, "E-1")
    archived = book.archive("E-1", 1, version=other.version, actor=ANA)
    take(archived, "archived")


def test_an_endorsement_leaves_a_change_at_quote_out_of_date_and_names_it_first(
    book: QuoteBook,
) -> None:
    bound = bind(book, final(book))
    changed = change(book, bound)
    archived = change(book, bound)
    book.archive("A-1", archived.option, version=archived.version, actor=ANA)

    assert book.endorsing("A-1", 1).leaves == ["A-1/2"]
    values = sheets(book, bound)
    values["policy"][0]["address"] = "2 Low Rd"
    endorsed = endorse(book, bound, values).quote

    with pytest.raises(QuoteOutOfDateError):
        save(book, changed, values=VALUES, document=DOCUMENT)
    # It is out of date already, so the next endorsement leaves nothing.
    assert book.endorsing("A-1", 1).leaves == []
    assert change(book, endorsed, effective_date="2027-09-01").out_of_date is None


# ── Two at once, and one sent twice ─────────────────────────────────────────


def test_an_endorsement_sent_again_writes_once_and_one_overtaken_writes_nothing(
    book: QuoteBook, store: Target
) -> None:
    quote = final(book)
    values = sheets(book, quote)
    values["policy"][0]["address"] = "2 Low Rd"
    key = op()
    first = endorse(book, quote, values, operation=key)
    work = first.quote

    replayed = book.replayed(key, JO, "endorsed", "A-1", 1)
    again = book.endorse(
        "A-1",
        1,
        operation=key,
        version=quote.version,
        actor=JO,
        values=values,
        effective_date=AUTUMN,
        changes=[],
    )
    assert replayed is not None
    assert replayed.quote == again.quote == work
    assert sql(store, "SELECT COUNT(*) FROM haute_activity WHERE action = 'endorsed'") == [(1,)]

    with pytest.raises(StaleQuoteError):
        endorse(book, quote, values)
    values = sheets(book, work)
    values["policy"][0]["address"] = "3 Mid Ln"
    second = endorse(book, work, values).quote
    with pytest.raises(WriteSupersededError):
        book.replayed(key, JO, "endorsed", "A-1", 1)
    # What was priced is what is written, or nothing is.
    values = sheets(book, second)
    values["policy"][0]["address"] = "4 End Ct"
    with pytest.raises(StaleQuoteError):
        endorse(book, second, values, changes=[{"table": "policy", "row": None}])
    assert sql(store, "SELECT address FROM policy") == [("3 Mid Ln",)]


def _an_endorsement_and_an_action_at_once_never_lose_the_wording(target: Target) -> None:
    target.make(FORM)
    typed = {**VALUES, "quote_details": [AS_AN_MTA]}
    with opened_on(target, FORM) as setting:
        policies = []
        for reference in ("A-1", "B-1"):
            bound = bind(setting, final(setting, reference))
            made = save(setting, change(setting, bound), values=typed, document=DOCUMENT)
            values = sheets(setting, bound)
            values["policy"][0]["address"] = "2 Low Rd"
            over = {"version": bound.version, "values": values, "effective_date": AUTUMN}
            work = setting.endorsement(reference, 1, **over)
            policies.append((reference, {**over, "changes": work.changes}, made))

    def endorsed(app: QuoteBook, policy: Any) -> Any:
        return app.endorse(policy[0], 1, operation=op(), actor=JO, **policy[1]).quote

    # The endorsement first: the MTA priced on the wording before it is then out of date.
    done, refused = _sent_as_the_first_was_checked(
        target,
        "_refuse_endorse",
        lambda app: endorsed(app, policies[0]),
        lambda app: action(app, policies[0][2]),
        FORM,
    )
    assert done.endorsed_from == AUTUMN.isoformat()
    assert isinstance(refused, QuoteOutOfDateError), refused
    # The MTA first: the version endorsed is then the policy no longer.
    done, refused = _sent_as_the_first_was_checked(
        target,
        "_refuse_unready",
        lambda app: action(app, policies[1][2]),
        lambda app: endorsed(app, policies[1]),
        FORM,
    )
    assert done.stage == "actioned"
    assert isinstance(refused, QuoteStoreError), refused
    assert sql(target, "SELECT address FROM policy WHERE quote_reference = 'B-1'") == [
        ("1 High St",),
        ("1 High St",),
    ]


def test_an_endorsement_and_an_action_at_once_never_lose_the_wording(store: Target) -> None:
    _an_endorsement_and_an_action_at_once_never_lose_the_wording(store)


def test_an_endorsement_and_an_action_at_once_on_a_locking_sql_server(
    sqlserver_locking: Target,
) -> None:
    _an_endorsement_and_an_action_at_once_never_lose_the_wording(sqlserver_locking)
