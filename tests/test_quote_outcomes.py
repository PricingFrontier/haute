"""How a quote that is never bound ends (specs/workbench): declined, or not taken up. Each test
runs on SQLite and on each SQL Server or PostgreSQL server the environment names, as
tests/test_quote_book.py's do."""

# The fixtures the files share are imported, and each test names those it takes.
# ruff: noqa: F401, F811

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from haute._quote_store import (
    QuoteBook,
    QuoteLockedError,
    QuoteNotReadyError,
    QuoteStoreError,
    Source,
    StaleQuoteError,
)
from tests._store_servers import Target
from tests.test_quote_book import (
    ANA,
    JO,
    RELEASE,
    bind,
    book,
    final_quote,
    make,
    policy_values,
    save,
    sql,
    store,
    undo,
)
from tests.test_quote_book_changes import actioned, bound, change
from tests.test_quote_book_endorse import endorse
from tests.test_quote_policies import NEXT_YEAR, continued

OUTCOMES = ("declined", "not_taken_up")
#: Each outcome as a refusal says it.
SAID = {"declined": "declined", "not_taken_up": "not taken up"}


def close(book: QuoteBook, quote: Any, outcome: Any, **given: Any) -> Any:
    asked = {"version": quote.version, "actor": ANA, "reason": "Outside our appetite", **given}
    return book.record_outcome(quote.reference, quote.option, outcome=outcome, **asked)


def draft_quote(book: QuoteBook, reference: str | None = "A-1", **kwargs: Any) -> Any:
    """A draft priced on the running release with every check passed."""
    made = make(book, reference, values=policy_values(), **kwargs)  # type: ignore[arg-type]
    return save(book, made, values=policy_values())


@pytest.mark.parametrize(
    ("made", "outcome"),
    [(draft_quote, "declined"), (final_quote, "declined"), (final_quote, "not_taken_up")],
)
def test_a_quote_is_closed_with_a_reason_holding_what_it_held(
    book: QuoteBook, store: Target, made: Any, outcome: str
) -> None:
    quote = made(book)
    held = book.read("A-1", 1)
    with pytest.raises(QuoteStoreError, match="Give a reason for"):
        close(book, quote, outcome, reason="  ")
    assert book.read("A-1", 1) == held

    closed = close(book, quote, outcome, actor=JO, reason=" Went with the holding insurer ")

    after = book.read("A-1", 1)
    assert (closed.stage, closed.archived, closed.version) == (outcome, False, quote.version + 1)
    assert (closed.closed_by, closed.closed_reason) == (JO, "Went with the holding insurer")
    assert closed.closed_at is not None and closed.closed_at > quote.saved_at
    # Who marked it final is still said of what was offered.
    assert closed.final_by == (ANA if outcome == "not_taken_up" else None)
    assert (after.outputs, after.values["policy"]) == (held.outputs, held.values["policy"])
    assert (closed.content_version, closed.priced_release) == (quote.content_version, RELEASE)
    assert closed.details["validation_passed"] is True
    assert sql(
        store, "SELECT action, actor, reason FROM haute_activity WHERE reason IS NOT NULL"
    ) == [(outcome, JO, "Went with the holding insurer")]
    assert (quote.closed_by, quote.closed_at, quote.closed_reason) == (None, None, None)


def test_a_draft_with_nothing_priced_is_declined(book: QuoteBook) -> None:
    assert close(book, make(book), "declined").stage == "declined"


def test_what_is_not_offered_or_is_no_quote_of_its_own_is_not_closed(
    book: QuoteBook, bound: Any
) -> None:
    draft = draft_quote(book, "D-1")
    adjusted = actioned(book, bound)
    waiting = change(book, adjusted, "cancellation")
    archived = book.archive("D-1", 1, version=draft.version, actor=ANA)
    beside = draft_quote(book, "D-2")
    refused = [
        (bound, "declined", "A-1/1 is bound: undo that, giving a reason, to change it"),
        (bound, "not_taken_up", "A-1/1 is bound: undo that, giving a reason, to change it"),
        (adjusted, "declined", "A-1/2 is actioned: undo that, giving a reason, to change it"),
        (waiting, "not_taken_up", "A-1/3 is a cancellation: archive it instead"),
        (archived, "declined", "D-1/1 is archived: restore it to change it"),
        (beside, "not_taken_up", "Mark D-2/1 final before marking it not taken up"),
    ]
    before = [book.get(quote.reference, quote.option) for quote, _, _ in refused]

    for quote, outcome, why in refused:
        with pytest.raises(QuoteLockedError, match=why):
            close(book, quote, outcome)

    assert [book.get(quote.reference, quote.option) for quote, _, _ in refused] == before


@pytest.mark.parametrize("outcome", OUTCOMES)
def test_a_closed_quote_takes_no_change_of_what_it_holds_until_it_is_amended(
    book: QuoteBook, outcome: Any
) -> None:
    closed = close(book, final_quote(book), outcome)
    held = book.read("A-1", 1)
    ways = [
        lambda: save(book, closed, values=policy_values()),
        lambda: book.finalise("A-1", 1, version=closed.version, actor=ANA, release=RELEASE),
        lambda: bind(book, closed),
        lambda: book.endorsing("A-1", 1),
        lambda: endorse(book, closed, held.values),
        *(lambda again=again: close(book, closed, again) for again in OUTCOMES),
    ]
    for way in ways:
        with pytest.raises(
            QuoteLockedError, match=f"A-1/1 is {SAID[outcome]}: amend it, giving a reason"
        ):
            way()
    assert book.read("A-1", 1) == held

    # Who it is with, its note, and what is made of it go on.
    assigned = book.assign("A-1", 1, version=closed.version, actor=ANA, assignee=JO)
    book.set_note("A-1", 1, actor=JO, note="Try again next year")
    assert make(book, None, source=Source("A-1", 1, "alternative")).stage == "draft"
    assert make(book, "D-1", source=Source("A-1", 1, "duplicate")).stage == "draft"
    assert make(book, "R-1", source=Source("A-1", 1, "renewal")).stage == "draft"
    archived = book.archive("A-1", 1, version=assigned.version, actor=ANA)
    restored = book.restore("A-1", 1, version=archived.version, actor=ANA)
    assert (restored.stage, restored.assignee) == (outcome, JO)
    assert restored.closed_reason == "Outside our appetite"


def test_a_closed_quote_amended_is_marked_final_and_bound_as_any_draft_is(book: QuoteBook) -> None:
    closed = close(book, final_quote(book), "not_taken_up")
    with pytest.raises(QuoteStoreError, match="Give a reason"):
        book.amend("A-1", 1, version=closed.version, actor=ANA, reason=" ")

    draft = book.amend("A-1", 1, version=closed.version, actor=JO, reason="They came back")

    assert (draft.stage, draft.closed_by, draft.final_by) == ("draft", None, None)
    # As it stands its price is of the release running, so it needs no save.
    with pytest.raises(QuoteNotReadyError, match="save it again before marking it final"):
        book.finalise("A-1", 1, version=draft.version, actor=ANA, release="another")
    final = book.finalise("A-1", 1, version=draft.version, actor=ANA, release=RELEASE)
    assert bind(book, final).stage == "bound"


def test_a_declined_quote_is_not_exported_and_one_not_taken_up_is(book: QuoteBook) -> None:
    declined = close(book, final_quote(book), "declined")
    offered = close(book, final_quote(book, "B-1"), "not_taken_up")

    with pytest.raises(QuoteLockedError, match="A-1/1 is declined, so it is not exported"):
        book.read_to_export("A-1", 1, release=RELEASE)
    with pytest.raises(QuoteLockedError, match="A-1/1 is declined, so it is not exported"):
        book.record_export("A-1", 1, version=declined.version, actor=ANA, release=RELEASE)
    # What was offered is exported whichever release runs now, as a final quote is.
    assert book.read_to_export("B-1", 1, release="another").outputs is not None
    book.record_export("B-1", 1, version=offered.version, actor=ANA, release="another")
    assert book.activity("B-1", 1).entries[-1].action == "exported"


def test_two_who_close_one_quote_at_one_version_close_it_once(book: QuoteBook) -> None:
    final = final_quote(book)
    close(book, final, "not_taken_up", actor=JO)

    with pytest.raises(
        StaleQuoteError, match=f"A-1/1 has changed since you opened it: {JO} marked it not taken up"
    ):
        close(book, final, "declined")
    actions = [entry.action for entry in book.activity("A-1", 1).entries]
    assert [action for action in actions if action in OUTCOMES] == ["not_taken_up"]


def _listed(book: QuoteBook, **asked: Any) -> dict[str, tuple[Any, ...]]:
    """Each reference listed for Ana: its status, its title and what is in progress."""
    return {
        row.reference: (row.status, row.title, [entry.option for entry in row.in_progress])
        for row in book.policies(**{"actor": ANA, **asked}).policies
    }


def test_a_closed_quote_never_hides_one_still_open(book: QuoteBook) -> None:
    first = draft_quote(book)
    second = final_quote(book, None, Source("A-1", 1, "alternative"), quote_name="Second")

    # The one saved last is declined: the other leads, whichever was saved last.
    gone = close(book, second, "not_taken_up")
    assert _listed(book) == {"A-1": ("draft", "Fleet", [1])}
    assert book.policy("A-1").leads == 1

    # With both closed the one saved last does, and nothing is in progress.
    close(book, first, "declined")
    assert _listed(book) == {"A-1": ("not_taken_up", "Second", [])}
    assert _listed(book, assignee=ANA) == {}
    assert _listed(book, statuses=["not_taken_up"]) == _listed(book)
    assert _listed(book, statuses=["bound"]) == {}
    counts = book.policies(actor=ANA).counts
    assert (counts["not_taken_up"], counts["declined"], counts["bound"]) == (1, 0, 0)

    # Archived, it leaves the other to say how the reference ended.
    book.archive("A-1", 2, version=gone.version, actor=ANA)
    assert _listed(book) == {"A-1": ("declined", "Fleet", [])}


def test_an_option_beside_a_bound_one_is_closed_and_the_policy_stays_bound(
    book: QuoteBook,
) -> None:
    beside = final_quote(book)
    taken = bind(book, final_quote(book, None, Source("A-1", 1, "alternative")))

    assert close(book, beside, "not_taken_up").stage == "not_taken_up"
    assert _listed(book)["A-1"][0] == "bound"
    for relation, name in (("alternative", None), ("renewal", "R-1")):
        with pytest.raises(QuoteLockedError, match="A-1/2 is bound"):
            make(book, name, source=Source("A-1", 1, relation))  # type: ignore[arg-type]

    # A renewal that is not taken up leaves the policy bound, and rests on it until archived.
    renewal = close(book, final_quote(book, None, continued(2), **NEXT_YEAR), "not_taken_up")
    assert _listed(book)["A-1"] == ("bound", "Fleet", [])
    with pytest.raises(QuoteLockedError, match="A-1/2 was renewed to A-1/3: archive A-1/3"):
        undo(book, taken)
    book.archive("A-1", 3, version=renewal.version, actor=ANA)
    assert undo(book, taken).stage == "final"


def test_the_docs_sql_counts_how_quotes_ended_and_reads_why(book: QuoteBook, store: Target) -> None:
    page = (
        Path(__file__).parents[1] / "docs/workbench-deployment/database/reading-quotes.md"
    ).read_text(encoding="utf-8")
    [section] = re.findall(r"^## How quotes ended\n(.*?)^## ", page, re.M | re.S)
    [counted, reasons] = re.findall(r"```sql\n(.*?);\n```", section, re.S)
    bind(book, final_quote(book, broker="Marsh"))
    # Declined, taken up again, and not taken up: the newest reason is the one it ended for.
    first = close(book, final_quote(book, "B-1", broker="Aon"), "not_taken_up", reason="No reply")
    again = book.amend("B-1", 1, version=first.version, actor=ANA, reason="They came back")
    again = book.finalise("B-1", 1, version=again.version, actor=ANA, release=RELEASE)
    close(book, again, "not_taken_up", actor=JO, reason="Too dear")
    close(book, draft_quote(book, "C-1"), "declined")
    draft_quote(book, "D-1")

    # Sorted here, as the databases differ on whether a quote with no broker comes first.
    assert sorted(sql(store, counted), key=str) == [
        ("Aon", "not_taken_up", 1),
        ("Marsh", "bound", 1),
        (None, "declined", 1),
    ]
    assert sorted(row[1:6] for row in sql(store, reasons)) == [
        ("B-1", 1, "not_taken_up", "Too dear", JO),
        ("C-1", 1, "declined", "Outside our appetite", ANA),
    ]
