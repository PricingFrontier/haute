"""What is under one reference (specs/workbench): its terms, each with options, one bound, and a
current version of its own; the renewals that continue it; the policy's page; and the Quotes page's
list, each reference once. Each test runs on SQLite and on each SQL Server or PostgreSQL server the
environment names, as tests/test_quote_book.py's do."""

# The fixtures the files share are imported, and each test names those it takes.
# ruff: noqa: F401, F811

from __future__ import annotations

import random
import re
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import event, insert, text

from haute._quote_store import (
    PolicyEntry,
    PolicyRow,
    QuoteBook,
    QuoteLockedError,
    QuoteNotFoundError,
    QuoteNotReadyError,
    QuoteStoreError,
    ReferenceTakenError,
    Source,
    StaleQuoteError,
    _book,
    _policy_list,
    open_book,
)
from haute._quote_store._policy_list import policy_standings, read_cursor
from haute._quote_store._store import run_again
from tests._store_servers import Target
from tests._workbench_helpers import documented_sql
from tests.test_quote_book import (
    ANA,
    FORM,
    HAUTE,
    JO,
    POLICY_YEAR,
    RELEASE,
    Clock,
    _sent_as_the_first_was_checked,
    bind,
    book,
    final_quote,
    make,
    policy_values,
    save,
    sql,
    sqlserver_locking,
    store,
    undo,
)
from tests.test_quote_book_amend import DEARER_RATES, amend, sheets
from tests.test_quote_book_changes import (
    MIDYEAR,
    _opened,
    action,
    actioned,
    bound,
    change,
    change_values,
    save_change,
)

#: The year after the policy's, from the day its own ends and from the day after.
SAME_DAY = {"inception_date": "2027-12-31", "expiry_date": "2028-12-30"}
NEXT_YEAR = {"inception_date": "2028-01-01", "expiry_date": "2028-12-31"}


#: What a quote opened alone is given from its activity.
BY_ACTIVITY = (
    "final_by",
    "final_at",
    "closed_by",
    "closed_at",
    "closed_reason",
    "archived_by",
    "archived_at",
)


def listed(book: QuoteBook, reference: str = "A-1") -> int:
    """The version the list gives *reference*, which archiving it whole names."""
    return book.policy(reference).row.version


def continued(option: int, reference: str = "A-1") -> Source:
    """A renewal of *option* that keeps its reference."""
    return Source(reference, option, "renewal", continues=True)


def on(book: QuoteBook, monkeypatch: pytest.MonkeyPatch, day: str) -> None:
    """The store's day from here on."""
    monkeypatch.setattr(book, "_clock", lambda: datetime.fromisoformat(f"{day}T12:00:00+00:00"))


# ── Terms ───────────────────────────────────────────────────────────────────


def test_a_renewal_that_continues_is_the_next_option_in_the_term_after(
    book: QuoteBook, bound: Any, store: Target
) -> None:
    renewal = make(book, None, source=continued(1), values=policy_values(**NEXT_YEAR))

    assert (renewal.label, renewal.stage, renewal.kind, renewal.term) == (
        "A-1/2",
        "draft",
        "quote",
        2,
    )
    assert renewal.source == Source("A-1", 1, "renewal", bound.content_version)
    assert (renewal.bound_option, renewal.current_option) == (None, None)
    assert (renewal.earliest_inception, renewal.next_bound) == ("2028-01-01", None)
    assert book.get("A-1", 1) == bound
    # Another option of it is in its term, whether renewed again or made beside it.
    assert make(book, None, source=continued(1)).term == 2
    assert make(book, None, source=Source("A-1", 2, "alternative")).term == 2
    # One under a reference of its own begins that.
    assert make(book, "R-1", source=Source("A-1", 1, "renewal")).term == 1
    assert sql(
        store,
        "SELECT quote_option, term, source_relation FROM quote_details "
        "WHERE quote_reference = 'A-1' ORDER BY quote_option",
    ) == [(1, 1, None), (2, 2, "renewal"), (3, 2, "renewal"), (4, 2, "alternative")]


#: Where a renewal goes, by the reference it is made under: its policy's, or one of its own.
RENEWED_UNDER = pytest.mark.parametrize("under", [None, "R-1"], ids=["continued", "of-its-own"])


@RENEWED_UNDER
def test_what_renew_makes_is_a_renewal_whatever_a_page_sends(
    book: QuoteBook, bound: Any, under: str | None
) -> None:
    """The quote, every alternative of it and every change of either: nobody unticks one."""

    def ticked(quote: Any) -> bool:
        return quote.details["is_renewal"] is True and quote.renewed_from == ("A-1", 1)

    unticked = policy_values(**NEXT_YEAR)
    source = Source("A-1", 1, "renewal", continues=under is None)
    renewal = make(book, under, source=source, values=unticked)
    of = (renewal.reference, renewal.option)
    beside = make(book, None, source=Source(*of, "alternative"), values=unticked)
    assert ticked(renewal) and ticked(beside)
    # It is priced as one, and saved as one.
    [priced] = book.written(renewal, unticked, at=book.now(), actor=ANA)["quote_details"]
    assert priced["is_renewal"] is True
    ready = save(book, renewal, values=unticked)
    assert ticked(ready)

    renewed = bind(book, book.finalise(*of, version=ready.version, actor=ANA, release=RELEASE))
    day = {"effective_date": "2028-06-01"}
    mta, cancelling = (change(book, renewed, kind, **day) for kind in ("mta", "cancellation"))
    again = Source(mta.reference, mta.option, "alternative")
    other = make(book, None, source=again, values=change_values(**day))
    assert ticked(mta) and ticked(cancelling) and ticked(other)
    adjusted = actioned(book, renewed, **day)
    cancelled = actioned(book, adjusted, "cancellation", effective_date="2028-07-01")
    assert ticked(adjusted) and ticked(cancelled)

    # A duplicate is a quote of its own, which the underwriter says it of.
    copied = make(book, "D-1", source=Source(*of, "duplicate"), values=unticked)
    assert not copied.details.get("is_renewal") and copied.renewed_from is None
    assert save(book, copied, values=policy_values(is_renewal=True)).details["is_renewal"] is True


@RENEWED_UNDER
def test_an_amendment_unticks_nothing_made_with_renew(
    book: QuoteBook, bound: Any, under: str | None
) -> None:
    source = Source("A-1", 1, "renewal", continues=under is None)
    renewed = bind(book, final_quote(book, under, source, **NEXT_YEAR))
    # Whether it is priced again or keeps its price.
    for rates in ({}, DEARER_RATES):
        sent = sheets(book, renewed)
        [details] = sent["quote_details"]
        assert details.pop("is_renewal") is True
        with pytest.raises(QuoteStoreError, match=f"Nothing of {renewed.label} has changed"):
            amend(book, renewed, sent)
        details["broker"] = f"Marsh {renewed.version}"
        renewed = amend(book, renewed, sent, **rates).quote
        assert renewed.details["is_renewal"] is True

    # Of any other the underwriter says it, one bound as new business among them.
    first = sheets(book, bound)
    first["quote_details"][0]["is_renewal"] = True
    assert amend(book, bound, first).quote.details["is_renewal"] is True


def test_a_quote_written_before_the_column_is_in_the_first_term(
    book: QuoteBook, bound: Any, store: Target
) -> None:
    store.script("UPDATE quote_details SET term = NULL;")

    assert book.get("A-1", 1) == bound
    assert make(book, None, source=continued(1)).term == 2
    # Its rests are told from it as from any other.
    with pytest.raises(QuoteLockedError, match="A-1/2 is of the next term: archive A-1/2 before"):
        undo(book, bound)


def test_nothing_but_a_renewal_continues_and_one_that_does_names_no_reference(
    book: QuoteBook, bound: Any
) -> None:
    with pytest.raises(QuoteStoreError, match="Nothing but a renewal continues"):
        make(book, None, source=Source("A-1", 1, "duplicate", continues=True))
    with pytest.raises(QuoteStoreError):
        make(book, "A-2", source=continued(1))


def test_each_term_has_a_bound_option_and_changes_of_its_own(book: QuoteBook, bound: Any) -> None:
    adjusted = actioned(book, bound)
    renewed = bind(book, final_quote(book, None, continued(2), **NEXT_YEAR))

    assert (renewed.label, renewed.bound_option, renewed.current_option) == ("A-1/3", 3, 3)
    # The term before still stands at its MTA, and takes another once the next is bound.
    before = book.get("A-1", 2)
    assert (before.bound_option, before.current_option, before.next_bound) == (1, 2, 3)
    late = actioned(book, before, effective_date="2027-09-01")
    assert (late.label, late.term, late.current_option) == ("A-1/4", 1, 4)
    assert book.get("A-1", 3).current_option == 3
    assert book.get("A-1", 3).earliest_inception == "2028-01-01"
    after = actioned(book, renewed, effective_date="2028-06-01")
    assert (after.term, after.current_option, adjusted.term) == (2, 5, 1)


def test_a_term_is_bound_from_the_first_day_the_one_before_it_does_not_cover(
    store: Target, book: QuoteBook, bound: Any
) -> None:
    """No day is covered twice: from the day after its expiry where cover ends with that, and from
    that where cover ends as it starts, as some policies run to the day the next begins."""
    same = final_quote(book, None, continued(1), **SAME_DAY)
    after = final_quote(book, None, continued(1), **NEXT_YEAR)
    first = "Inception date before 1 January 2028, the first day the term before it does not cover"
    with pytest.raises(QuoteNotReadyError, match=f"A-1/2 cannot be bound with its {first}: amend"):
        bind(book, same)

    with open_book(
        store.url,
        FORM.model_copy(update={"cover_ends": "start_of_day"}),
        environment=store.environment,
        haute_version=HAUTE,
        clock=Clock(),
        sign_in=store.sign_in,
    ) as other:
        assert other.get("A-1", 2).earliest_inception == "2027-12-31"
        undo(other, bind(other, same))
        early = final_quote(
            other, None, continued(1), inception_date="2027-12-30", expiry_date="2028-12-30"
        )
        with pytest.raises(QuoteNotReadyError, match="Inception date before 31 December 2027"):
            bind(other, early)

    taken = bind(book, after)
    assert taken.term == 2
    with pytest.raises(QuoteLockedError, match="A-1/3 is bound already: a term has one"):
        bind(book, book.get("A-1", 2))
    third = {"inception_date": "2029-01-01", "expiry_date": "2029-12-31"}
    assert bind(book, final_quote(book, None, continued(3), **third)).term == 3


def test_no_option_of_a_term_is_bound_before_one_of_the_term_before(book: QuoteBook) -> None:
    first = final_quote(book)
    renewal = final_quote(book, None, continued(1), **NEXT_YEAR)

    with pytest.raises(
        QuoteLockedError, match="A-1/2 is in term 2 of A-1: bind an option of term 1 first"
    ):
        bind(book, renewal)

    bind(book, first)
    assert bind(book, renewal).stage == "bound"


def test_the_next_term_begins_from_the_day_a_cancellation_takes_effect(
    book: QuoteBook, bound: Any
) -> None:
    renewal = final_quote(
        book, None, continued(1), inception_date=MIDYEAR, expiry_date="2028-02-29"
    )
    with pytest.raises(QuoteNotReadyError, match="Inception date before 1 January 2028"):
        bind(book, renewal)

    actioned(book, bound, "cancellation", effective_date=MIDYEAR)

    assert book.get("A-1", 2).earliest_inception == MIDYEAR
    assert bind(book, renewal).stage == "bound"


def test_a_term_whose_next_is_bound_is_continued_no_more(book: QuoteBook, bound: Any) -> None:
    bind(book, final_quote(book, None, continued(1), **NEXT_YEAR))

    with pytest.raises(
        QuoteLockedError, match="A-1/2 is bound for the next term: renew it rather than A-1/1"
    ):
        make(book, None, source=continued(1))

    assert make(book, None, source=continued(2)).term == 3
    # Under a reference of its own it is another policy.
    assert make(book, "R-1", source=Source("A-1", 1, "renewal")).term == 1


def test_a_version_is_not_undone_while_an_entry_of_the_next_term_is_in_use(
    book: QuoteBook, bound: Any
) -> None:
    renewal = final_quote(book, None, continued(1), **NEXT_YEAR)
    beside = final_quote(book, None, Source("A-1", 2, "alternative"), **NEXT_YEAR)
    book.archive("A-1", 2, version=renewal.version, actor=ANA)
    with pytest.raises(QuoteLockedError, match="A-1/3 is of the next term: archive A-1/3 before"):
        undo(book, bound)
    term = bind(book, beside)
    # One bound takes no archiving until it is undone.
    said = "A-1/3 is of the next term: undo and archive A-1/3 before undoing A-1/1"
    with pytest.raises(QuoteLockedError, match=said):
        undo(book, bound)
    # A change of the first term, which nothing was renewed from, is held back alike.
    adjusted = actioned(book, bound)
    with pytest.raises(QuoteLockedError, match=said.replace("undoing A-1/1", "undoing A-1/4")):
        undo(book, adjusted)

    # The later term undone and put by, the earlier one is undone, its last change first.
    back = undo(book, term)
    book.archive("A-1", 3, version=back.version, actor=ANA)
    back = undo(book, adjusted)
    book.archive("A-1", 4, version=back.version, actor=ANA)
    assert undo(book, bound).stage == "final"


def test_an_option_renewed_from_an_mta_undone_goes_no_further_and_those_beside_it_do(
    book: QuoteBook, bound: Any
) -> None:
    """Options of one term can be renewed from different versions of the term before."""
    earlier = final_quote(book, None, continued(1), **NEXT_YEAR)
    adjusted = actioned(book, bound)
    renewal = final_quote(book, None, continued(3), **NEXT_YEAR)
    beside = final_quote(book, None, Source("A-1", 4, "alternative"), **NEXT_YEAR)
    put_by = {
        quote.option: book.archive("A-1", quote.option, version=quote.version, actor=ANA)
        for quote in (earlier, renewal, beside)
    }
    back = undo(book, adjusted)

    for option in (4, 5):
        said = f"A-1/{option} was renewed from A-1/3, which was undone since: action A-1/3 first"
        with pytest.raises(QuoteLockedError, match=said):
            book.restore("A-1", option, version=put_by[option].version, actor=ANA)
    restored = book.restore("A-1", 2, version=put_by[2].version, actor=ANA)
    assert bind(book, restored).stage == "bound"

    action(book, back)
    assert book.restore("A-1", 5, version=put_by[5].version, actor=ANA).stage == "final"


def test_a_reference_is_archived_and_restored_whole(book: QuoteBook) -> None:
    """What was archived before stays so, and each entry keeps its stage and its activity."""
    draft = make(book)
    declined = make(book, None, source=Source("A-1", 1, "alternative"))
    declined = book.record_outcome(
        "A-1", 2, outcome="declined", version=declined.version, actor=ANA, reason="Too large"
    )
    make(book, None, source=Source("A-1", 1, "alternative"))
    before = book.archive("A-1", 3, version=1, actor=ANA)

    assert book.open_entries("A-1") == [1, 2]
    made = book.archive_reference("A-1", version=listed(book), actor=JO)

    assert made == {1: draft.version + 1, 2: declined.version + 1}
    held = [book.get("A-1", option) for option in (1, 2, 3)]
    assert [(q.archived, q.stage, q.archived_by) for q in held] == [
        (True, "draft", JO),
        (True, "declined", JO),
        (True, "draft", ANA),
    ]
    assert held[2].version == before.version
    assert book.open_entries("A-1") == []
    with pytest.raises(QuoteLockedError, match="A-1 is archived already"):
        book.archive_reference("A-1", version=listed(book), actor=ANA)

    back = book.restore_reference("A-1", versions=made, actor=ANA)

    assert back == {option: version + 1 for option, version in made.items()}
    held = [book.get("A-1", option) for option in (1, 2, 3)]
    assert [(q.archived, q.stage) for q in held] == [
        (False, "draft"),
        (False, "declined"),
        (True, "draft"),
    ]
    for option in (1, 2):
        entries = book.activity("A-1", option).entries
        assert [(e.action, e.actor, e.version) for e in entries][-2:] == [
            ("archived", JO, made[option]),
            ("restored", ANA, back[option]),
        ]


def test_a_reference_is_archived_only_as_a_draft_and_all_or_nothing(book: QuoteBook) -> None:
    with pytest.raises(QuoteNotFoundError, match="nothing under the reference A-1"):
        book.open_entries("A-1")
    draft = make(book)
    alone = listed(book)
    beside = make(book, None, source=Source("A-1", 1, "alternative"))
    read = listed(book)

    # Joined by another, or moved on, since it was listed.
    noticed = book.assign("A-1", 2, version=beside.version, actor=JO, assignee=JO)
    for version in (alone, read):
        with pytest.raises(StaleQuoteError, match="A-1 has changed since it was listed"):
            book.archive_reference("A-1", version=version, actor=ANA)
    assert book.open_entries("A-1") == [1, 2]

    # Closed alone, or beside one past Draft.
    closed = [
        book.record_outcome(
            "A-1", q.option, outcome="declined", version=q.version, actor=ANA, reason="Too large"
        )
        for q in (draft, noticed)
    ]
    with pytest.raises(QuoteLockedError, match="Only a draft .*: A-1/1 is declined"):
        book.archive_reference("A-1", version=listed(book), actor=ANA)
    book.reopen("A-1", 1, version=closed[0].version, actor=ANA, reason="Back again")
    final = final_quote(book, None, Source("A-1", 1, "alternative"))
    version = listed(book)
    with pytest.raises(QuoteLockedError, match="Only a draft can be archived: A-1/3 is final"):
        book.archive_reference("A-1", version=version, actor=ANA)
    assert (book.open_entries("A-1"), listed(book)) == ([1, 2, 3], version)
    assert not book.get("A-1", final.option).archived


def test_an_old_list_archives_nothing_of_the_quote_that_has_the_reference_since(
    book: QuoteBook,
) -> None:
    """As when the answer to archiving it is lost and it is archived again, its reference by then
    another insured's."""
    make(book, values=policy_values(insured="Acme Haulage"))
    before = listed(book)
    book.archive_reference("A-1", version=before, actor=ANA)
    again = make(book, values=policy_values(insured="Baltic Lines"))

    with pytest.raises(StaleQuoteError, match="A-1 has changed since it was listed"):
        book.archive_reference("A-1", version=before, actor=ANA)

    assert book.get("A-1", again.option) == again
    assert book.archive_reference("A-1", version=listed(book), actor=ANA) == {2: 2}


def test_a_reference_restored_is_restored_as_it_was_archived_or_not_at_all(
    book: QuoteBook, bound: Any
) -> None:
    """One entry restored or moved on since, and one renewed from what was undone since, keep all
    of them archived."""
    adjusted = actioned(book, bound)
    make(book, "R-1", source=Source("A-1", adjusted.option, "renewal"), values=policy_values())
    make(book, None, source=Source("R-1", 1, "alternative"))
    made = book.archive_reference("R-1", version=listed(book, "R-1"), actor=ANA)
    for versions in ({**made, 2: made[2] - 1}, {**made, 3: 1}):
        with pytest.raises(StaleQuoteError, match="R-1 has changed since it was archived"):
            book.restore_reference("R-1", versions=versions, actor=ANA)

    undo(book, adjusted)
    with pytest.raises(QuoteLockedError, match="was renewed from A-1/2, which was undone since"):
        book.restore_reference("R-1", versions=made, actor=ANA)
    assert book.open_entries("R-1") == []

    action(book, book.get("A-1", adjusted.option))
    book.restore("R-1", 2, version=made[2], actor=ANA)
    with pytest.raises(StaleQuoteError):
        book.restore_reference("R-1", versions=made, actor=ANA)
    assert book.get("R-1", 1).archived


def test_no_term_of_a_reference_renewed_from_an_mta_undone_goes_further(
    book: QuoteBook, bound: Any
) -> None:
    """An Undo asks after every option of the reference, so each asks after what was undone."""
    adjusted = actioned(book, bound)
    made = [final_quote(book, "R-1", Source("A-1", 2, "renewal"), **NEXT_YEAR)]
    made.append(final_quote(book, None, continued(1, "R-1"), **NEXT_YEAR))
    for quote in made:
        with pytest.raises(QuoteLockedError, match=f"A-1/2 was renewed to R-1/{quote.option}"):
            undo(book, adjusted)
        book.archive("R-1", quote.option, version=quote.version, actor=ANA)
    back = undo(book, adjusted)

    def restored() -> Any:
        held = book.get("R-1", 2)
        return book.restore("R-1", 2, version=held.version, actor=ANA)

    ways = [
        restored,
        lambda: make(book, None, source=Source("R-1", 2, "alternative")),
        lambda: make(book, None, source=continued(1, "R-1")),
        lambda: make(book, None, source=continued(2, "R-1")),
        lambda: make(book, "R-2", source=Source("R-1", 1, "renewal")),
    ]
    for way in ways:
        with pytest.raises(
            QuoteLockedError, match="R-1.* was renewed from A-1/2, which was undone"
        ):
            way()
    # A duplicate is a quote of its own.
    assert make(book, "R-3", source=Source("R-1", 1, "duplicate")).term == 1

    action(book, back)
    assert [way() for way in ways][0].stage == "final"


def _worded(book: QuoteBook) -> Any:
    held = book.get("A-1", 1)
    sheets = book.amending("A-1", 1).opened.values
    sheets["quote_details"][0]["broker"] = f"Marsh {held.version}"
    return amend(book, held, sheets)


def _changed(book: QuoteBook) -> Any:
    return actioned(book, book.get("A-1", book.get("A-1", 1).current_option or 1))


@pytest.mark.every_case_on_store_servers
@pytest.mark.parametrize("write", [_worded, _changed])
def test_a_policy_is_of_one_set_of_entries_whichever_read_a_write_lands_before(
    book: QuoteBook, bound: Any, store: Target, write: Any
) -> None:
    """Each of its statements reads what is committed as it runs, but on SQLite, which reads them
    in one transaction: a write lands before the first or after the last."""
    change(book, bound)
    make(book, "R-1", source=Source("A-1", 1, "renewal"))
    ran: list[str] = []
    due = -1

    def landing(_c: Any, _cursor: Any, statement: str, *_: Any) -> None:
        nonlocal due
        ran.append(statement)
        if len(ran) - 1 == due:
            due = -1
            write(book)

    event.listen(book._engine, "before_cursor_execute", landing)
    book.policy("A-1")
    statements = len(ran)
    assert statements > 5
    for each in range(1 if store.backend == "sqlite" else statements):
        ran.clear()
        due = each
        seen = book.policy("A-1")
        assert due == -1
        assert seen == book.policy("A-1"), each


def test_the_list_is_of_one_moment_whichever_read_a_write_lands_before(
    book: QuoteBook, store: Target
) -> None:
    """Its rows, its counts and its cursor: an entry archived, or named anew, as the list is read is
    listed, counted and ordered as it was or as it is, never a part of each."""
    for number, insured in enumerate(("Acme", "Bravo", "Crown"), 1):
        make(book, f"L-{number}", values=policy_values(insured=insured))
    due = -1
    ran = 0

    def landing(*_: Any) -> None:
        nonlocal due, ran
        ran += 1
        if ran - 1 == due:
            due = -1
            quote = book.get("L-1", 1)
            write = book.restore if quote.archived else book.archive
            write("L-1", 1, version=quote.version, actor=ANA)

    def read() -> Any:
        return book.policies(actor=ANA, statuses=["draft"], sort="insured", limit=2)

    assert [row.reference for row in read().policies] == ["L-1", "L-2"]
    event.listen(book._engine, "before_cursor_execute", landing)
    read()
    statements = ran
    for each in range(1 if store.backend == "sqlite" else statements):
        for _ in range(2):
            ran, due = 0, each
            page = read()
            assert due == -1
            shown = [(row.reference, row.archived) for row in page.policies]
            expected = [
                ([("L-1", False), ("L-2", False)], 3, 0, "bravo"),
                ([("L-2", False), ("L-3", False)], 2, 1, None),
            ]
            cursor = None if page.next_cursor is None else read_cursor(page.next_cursor, str, str)
            last = None if cursor is None else cursor[0]
            assert (shown, page.counts["draft"], page.counts["archived"], last) in expected, each


def _until_waiting(watching: Any, statements: int) -> None:
    """Wait, on SQL Server, until this many statements in *watching*'s database wait for
    another's locks."""
    waiting = text(
        "SELECT COUNT(*) FROM sys.dm_exec_requests "
        "WHERE blocking_session_id <> 0 AND database_id = DB_ID()"
    )
    until = time.monotonic() + 20
    while watching.execute(waiting).scalar_one() < statements:
        assert time.monotonic() < until, f"fewer than {statements} waited"
        time.sleep(0.02)


def test_the_list_is_of_one_moment_on_a_sql_server_whose_reads_lock(
    sqlserver_locking: Target,
) -> None:
    """Its scan waiting part of the way down for an entry being written, while the entry it has
    read is archived and then one it has not: never the second archived and not the first."""
    sqlserver_locking.make(FORM)

    def opened() -> Any:
        return open_book(
            sqlserver_locking.url,
            FORM,
            environment=sqlserver_locking.environment,
            haute_version=HAUTE,
            sign_in=sqlserver_locking.sign_in,
        )

    with opened() as reader, opened() as writer, ThreadPoolExecutor(2) as apps:
        made = {name: make(writer, name) for name in ("L-1", "L-2", "L-3")}

        def archived() -> None:
            for name in ("L-1", "L-3"):
                writer.archive(name, 1, version=made[name].version, actor=ANA)

        with writer._engine.connect() as holding, writer._engine.connect() as watching:
            holding.execute(
                text("UPDATE quote_details SET insured = 'B' WHERE quote_reference = 'L-2'")
            )
            listed = apps.submit(reader.policies, actor=ANA, statuses=["archived"])
            _until_waiting(watching, 1)
            written = apps.submit(archived)
            # They land first, or wait behind the list for the table.
            wait([written], timeout=1)
            holding.rollback()
        page = listed.result(60)
        written.result(60)

    shown = [row.reference for row in page.policies]
    assert (shown, page.counts["draft"], page.counts["archived"]) in [
        ([], 3, 0),
        (["L-1"], 2, 1),
        (["L-3", "L-1"], 1, 2),
        (["L-1", "L-3"], 1, 2),
    ]


def test_the_list_and_a_renewals_bind_end_neither_on_a_sql_server_whose_reads_lock(
    sqlserver_locking: Target, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The list has chosen its references and comes to the policy as a write of it ends, for
    which the Bind of its renewal waits too: having read the renewal's row, which the Bind
    writes next, it would hold that one as it waits."""
    sqlserver_locking.make(FORM)
    chosen, held, reading = threading.Event(), threading.Event(), _policy_list._rows

    def paused(*args: Any) -> Any:
        chosen.set()
        held.wait(20)
        return reading(*args)

    monkeypatch.setattr(_policy_list, "_rows", paused)

    def opened() -> Any:
        return open_book(
            sqlserver_locking.url,
            FORM,
            environment=sqlserver_locking.environment,
            haute_version=HAUTE,
            sign_in=sqlserver_locking.sign_in,
        )

    with opened() as reader, opened() as writer, ThreadPoolExecutor(2) as apps:
        bind(writer, final_quote(writer, "R-1"))
        # Kept under a reference that sorts before its policy's.
        renewal = final_quote(writer, "A-1", Source("R-1", 1, "renewal"), **NEXT_YEAR)
        listed = apps.submit(reader.policies, actor=ANA)
        assert chosen.wait(20)
        with writer._engine.connect() as holding, writer._engine.connect() as watching:
            holding.execute(
                text("UPDATE quote_details SET insured = 'B' WHERE quote_reference = 'R-1'")
            )
            bound = apps.submit(bind, writer, renewal)
            _until_waiting(watching, 1)
            held.set()
            _until_waiting(watching, 2)
            holding.rollback()
        assert [row.reference for row in listed.result(60).policies] == ["A-1", "R-1"]
        assert bound.result(60).stage == "bound"


def test_a_list_that_never_stands_still_is_refused(
    book: QuoteBook, monkeypatch: pytest.MonkeyPatch
) -> None:
    read: list[int] = []
    monkeypatch.setattr(_book, "policy_page", lambda *_, **__: read.append(1))

    with pytest.raises(QuoteStoreError, match="kept changing while they were read: try again"):
        book.policies(actor=ANA)

    assert len(read) == _book.READS


def test_a_search_takes_what_is_typed_as_it_is_written_whatever_its_case(
    book: QuoteBook,
) -> None:
    make(book, "ABC1", values=policy_values(insured="Øresund Line"))
    make(book, "ABC[12]", values=policy_values(insured="50% Shipping"))
    make(book, "CAFÉ-1", values=policy_values(insured="Acme"))
    finds = {
        "abc[12]": ["ABC[12]"],
        "abc[12]/1": ["ABC[12]"],
        "abc1": ["ABC1"],
        "café": ["CAFÉ-1"],
        "CAFÉ-1/1": ["CAFÉ-1"],
        "øresund": ["ABC1"],
        "ØRESUND": ["ABC1"],
        "50%": ["ABC[12]"],
        "5_%": [],
    }

    found = {}
    for typed in finds:
        page = book.policies(actor=ANA, search=typed, sort="reference")
        found[typed] = [row.reference for row in page.policies]

    assert found == finds


def test_a_search_finds_the_quotes_holding_a_word_and_no_other_in_any_alphabet(
    book: QuoteBook,
) -> None:
    """Some of these are letters that SQL Server's older collations do not know, and some have a
    small letter that the database and Python do not agree on."""
    words = ["Harbour", "Știința", "İstanbul", "ΑΙΓΑΙΟΣ", "ភ្នំពេញ", "አዲስአበባ", "\U0001f6a2", "\u2693"]
    for number, word in enumerate(words, 1):
        make(book, f"Q-{number}", values=policy_values(insured=f"{word} Line"))

    found = {
        word: [row.reference for row in book.policies(actor=ANA, search=word).policies]
        for word in words
    }

    assert found == {word: [f"Q-{number}"] for number, word in enumerate(words, 1)}


def test_a_policy_that_keeps_changing_as_it_is_read_is_read_again_and_then_refused(
    book: QuoteBook, bound: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    stale = [1]

    def before(*args: Any) -> Any:
        row, standings = policy_standings(*args)  # type: ignore[misc]
        if stale[0]:
            stale[0] -= 1
            standings[1] = replace(standings[1], version=standings[1].version - 1)
        return row, standings

    monkeypatch.setattr("haute._quote_store._book.policy_standings", before)
    assert [entry.version for entry in book.policy("A-1").entries] == [bound.version]
    assert stale == [0]

    stale[0] = 100
    with pytest.raises(QuoteStoreError, match="kept changing"):
        book.policy("A-1")


# ── A reference used again ──────────────────────────────────────────────────


def put_by(book: QuoteBook, quote: Any) -> Any:
    """*quote* archived."""
    return book.archive(quote.reference, quote.option, version=quote.version, actor=ANA)


def restored(book: QuoteBook, quote: Any) -> Any:
    """*quote*, archived, restored."""
    return book.restore(quote.reference, quote.option, version=quote.version, actor=ANA)


def test_a_new_quote_takes_a_reference_once_everything_under_it_is_archived(
    book: QuoteBook,
) -> None:
    first = make(book)
    beside = make(book, None, source=Source("A-1", 1, "alternative"))
    first = put_by(book, first)
    with pytest.raises(ReferenceTakenError, match="A-1/2 already holds the reference A-1") as taken:
        make(book)
    assert (taken.value.reference, taken.value.option) == ("A-1", 2)
    beside = put_by(book, beside)

    again = make(book, values=policy_values(insured="Bode Shipping"))

    assert (again.label, again.term, again.stage) == ("A-1/3", 1, "draft")
    assert (again.source, again.taken_by) == (None, None)
    # What was archived is kept as it was, and says who has its reference.
    for option, held in ((1, first), (2, beside)):
        assert book.get("A-1", option) == replace(held, taken_by=3)
    policy = book.policy("A-1")
    assert (policy.leads, policy.row.insured, policy.row.archived) == (3, "Bode Shipping", False)
    assert policy.row.in_progress == [PolicyEntry(3, 1, "quote", "draft", ANA)]
    # It holds the reference as any quote in use does.
    with pytest.raises(ReferenceTakenError, match="A-1/3 already holds the reference A-1"):
        make(book)
    ready = save(book, again, values=policy_values(insured="Bode Shipping"))
    sold = book.finalise("A-1", 3, version=ready.version, actor=ANA, release=RELEASE)
    sold = bind(book, sold)
    assert (sold.bound_option, sold.current_option) == (3, 3)
    assert book.get("A-1", 1).bound_option is None


@pytest.mark.parametrize("closed", ["declined", "not_taken_up"])
def test_a_quote_closed_keeps_its_reference_until_it_is_archived(
    book: QuoteBook, closed: Any
) -> None:
    quote = final_quote(book)
    done = book.record_outcome(
        "A-1", 1, outcome=closed, version=quote.version, actor=ANA, reason="Too large"
    )
    with pytest.raises(ReferenceTakenError):
        make(book)
    put_by(book, done)
    assert make(book).label == "A-1/2"


def test_a_copy_and_a_renewal_take_the_reference_their_archived_source_had(
    book: QuoteBook,
) -> None:
    """Whatever they are made from, they are the first of a new quote's, not more of the old."""
    put_by(book, make(book))
    copied = make(book, source=Source("A-1", 1, "duplicate"))
    assert (copied.label, copied.term, copied.renewed_from) == ("A-1/2", 1, None)
    assert copied.source == Source("A-1", 1, "duplicate", 1)
    put_by(book, copied)

    renewal = make(book, source=Source("A-1", 2, "renewal"))
    assert (renewal.label, renewal.term, renewal.renewed_from) == ("A-1/3", 1, ("A-1", 2))
    beside = make(book, None, source=Source("A-1", 3, "alternative"))
    assert (beside.label, beside.renewed_from) == ("A-1/4", ("A-1", 2))
    assert [book.get("A-1", option).taken_by for option in (1, 2, 3, 4)] == [3, 3, None, None]


def test_an_archived_quote_whose_reference_was_taken_stays_so_until_that_is_archived(
    book: QuoteBook,
) -> None:
    first = make(book)
    beside = make(book, None, source=Source("A-1", 1, "alternative"))
    first, beside = put_by(book, first), put_by(book, beside)
    again = make(book)

    said = "A-1 is now used by A-1/3, so A-1/{} stays archived"
    for quote in (first, beside):
        with pytest.raises(QuoteLockedError, match=said.format(quote.option)):
            restored(book, quote)
    both = {1: first.version, 2: beside.version}
    with pytest.raises(QuoteLockedError, match=said.format(1)):
        book.restore_reference("A-1", versions=both, actor=ANA)
    for source in (Source("A-1", 1, "alternative"), continued(1)):
        said = "A-1 is now used by A-1/3, so nothing more is made under it from A-1/1"
        with pytest.raises(QuoteLockedError, match=said):
            make(book, None, source=source)
    # Under another reference it is copied and renewed as any archived quote is.
    assert make(book, "D-1", source=Source("A-1", 1, "duplicate")).term == 1
    assert make(book, "R-1", source=Source("A-1", 1, "renewal")).renewed_from == ("A-1", 1)

    # That archived in its turn, whichever is restored first has the reference.
    again = put_by(book, again)
    with pytest.raises(QuoteLockedError, match="A-1/1 and A-1/3 had the reference A-1 one after"):
        book.restore_reference("A-1", versions={**both, 3: again.version}, actor=ANA)
    assert book.open_entries("A-1") == []
    assert not restored(book, first).archived
    with pytest.raises(QuoteLockedError, match="A-1 is now used by A-1/1, so A-1/3 stays"):
        restored(book, again)
    # Those made with it come back beside it.
    assert not restored(book, beside).archived


def test_a_renewal_is_told_from_the_quote_that_has_its_reference_now(
    book: QuoteBook, bound: Any
) -> None:
    """Whichever of those that had the reference in turn was the renewal."""
    renewal = put_by(book, make(book, "R-1", source=Source("A-1", 1, "renewal")))
    make(book, "R-1")
    # The renewal archived, what has its reference now is none of this policy's.
    assert book.policy("A-1").renewed_to == []
    assert undo(book, bound).stage == "final"
    bound = bind(book, book.get("A-1", 1))

    put_by(book, make(book, "S-1"))
    renewal = make(book, "S-1", source=Source("A-1", 1, "renewal"))
    assert renewal.label == "S-1/2"
    assert book.policy("A-1").renewed_to == [_book.RenewedTo("S-1", 1)]
    with pytest.raises(QuoteLockedError, match="A-1/1 was renewed to S-1/2: archive S-1/2 before"):
        undo(book, bound)


def test_a_reference_rests_on_what_the_quote_that_has_it_was_renewed_from(
    book: QuoteBook, bound: Any
) -> None:
    adjusted = actioned(book, bound)
    first = put_by(book, make(book, "R-1"))
    renewal = make(book, "R-1", source=Source("A-1", 2, "renewal"))
    later = make(book, None, source=continued(2, "R-1"))
    archived = book.archive_reference("R-1", version=listed(book, "R-1"), actor=ANA)
    assert archived.keys() == {renewal.option, later.option}
    undo(book, adjusted)

    # Neither it nor the term after it goes on, together or apart.
    said = "was renewed from A-1/2, which was undone since: action A-1/2 first"
    with pytest.raises(QuoteLockedError, match=said):
        book.restore_reference("R-1", versions=archived, actor=ANA)
    for option in archived:
        with pytest.raises(QuoteLockedError, match=said):
            restored(book, book.get("R-1", option))
    # The one that had the reference before it was renewed from nothing.
    assert not restored(book, first).archived


def _two_new_quotes_of_a_freed_reference_at_once_leave_one(target: Target) -> None:
    target.make(FORM)
    with _opened(target) as setting:
        for name in ("A-1", "B-1"):
            put_by(setting, make(setting, name))

    # The first holds it: the second then reads what that made.
    made, refused = _sent_as_the_first_was_checked(target, "_hold_one", make, make)
    assert made.label == "A-1/2"
    assert isinstance(refused, ReferenceTakenError) and refused.label == "A-1/2"
    # The first found it free before the second took it: it is read again, held.
    refused, made = _sent_as_the_first_was_checked(
        target, "_refuse_taken", lambda app: make(app, "B-1"), lambda app: make(app, "B-1")
    )
    assert made.label == "B-1/2"
    assert isinstance(refused, ReferenceTakenError) and refused.label == "B-1/2"


def _a_new_quote_and_a_restored_one_at_once_leave_one(target: Target) -> None:
    target.make(FORM)
    with _opened(target) as setting:
        first, second = (put_by(setting, make(setting, name)) for name in ("A-1", "B-1"))

    made, refused = _sent_as_the_first_was_checked(
        target, "_hold_one", make, lambda app: restored(app, first)
    )
    assert made.label == "A-1/2"
    assert isinstance(refused, QuoteLockedError) and "now used by A-1/2" in str(refused)
    back, refused = _sent_as_the_first_was_checked(
        target,
        "_refuse_restore",
        lambda app: restored(app, second),
        lambda app: make(app, "B-1"),
    )
    assert (back.label, back.archived) == ("B-1/1", False)
    assert isinstance(refused, ReferenceTakenError) and refused.label == "B-1/1"


def _two_copies_each_under_the_others_reference_at_once_both_land(target: Target) -> None:
    """Each holds its source's and waits for the other's: the database ends one, which lands
    run again as the app runs it."""
    target.make(FORM)
    with _opened(target) as setting:
        for name in ("A-1", "B-1"):
            put_by(setting, make(setting, name))

    def copied(reference: str, source: str) -> Any:
        of = Source(source, 1, "duplicate")
        return lambda app: run_again(lambda: make(app, reference, source=of))

    made = _sent_as_the_first_was_checked(
        target, "_hold", copied("B-1", "A-1"), copied("A-1", "B-1")
    )

    assert [quote.label for quote in made] == ["B-1/2", "A-1/2"]


REFERENCES_AT_ONCE = pytest.mark.parametrize(
    "sent",
    [
        _two_new_quotes_of_a_freed_reference_at_once_leave_one,
        _a_new_quote_and_a_restored_one_at_once_leave_one,
        _two_copies_each_under_the_others_reference_at_once_both_land,
    ],
)


@pytest.mark.every_case_on_store_servers
@REFERENCES_AT_ONCE
def test_a_reference_is_never_in_use_twice_whatever_lands_at_once(store: Target, sent: Any) -> None:
    sent(store)


@REFERENCES_AT_ONCE
def test_a_reference_is_never_in_use_twice_on_a_locking_sql_server(
    sqlserver_locking: Target, sent: Any
) -> None:
    sent(sqlserver_locking)


# ── The policy's page ───────────────────────────────────────────────────────


def test_a_policy_is_every_entry_under_its_reference_and_what_it_was_renewed_to(
    book: QuoteBook, bound: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    make(book, "B-1")
    adjusted = actioned(book, bound)
    renewal = make(book, None, source=continued(2), values=policy_values(**NEXT_YEAR))
    second = change(book, adjusted, effective_date="2027-06-01")
    beside = make(
        book, None, source=Source("A-1", 3, "alternative"), values=policy_values(**NEXT_YEAR)
    )
    # Each option of one archived, which renews nothing now, and only the first of the other.
    for reference, archived in (("R-0", (1, 2)), ("R-1", (1,))):
        make(book, reference, source=Source("A-1", 2, "renewal"))
        make(book, None, source=Source(reference, 1, "alternative"))
        for option in archived:
            book.archive(reference, option, version=1, actor=ANA)
    make(book, "R-2", source=Source("A-1", 2, "duplicate"))
    on(book, monkeypatch, "2027-07-01")

    policy = book.policy("A-1")

    for option, entry in enumerate(policy.entries, 1):
        # As a list has it, without who marked it final, closed it or archived it.
        opened = book.get("A-1", option)
        assert entry == replace(opened, **dict.fromkeys(BY_ACTIVITY))
    assert (policy.leads, policy.row.status) == (2, "bound")
    assert policy.renewed_to == [_book.RenewedTo("R-1", 2)]
    assert policy.row.in_progress == [
        PolicyEntry(3, 2, "quote", "draft", ANA),
        PolicyEntry(4, 1, "mta", "quote", ANA),
        PolicyEntry(5, 2, "quote", "draft", ANA),
    ]
    assert policy.row.term == 1
    assert (renewal.term, second.term, beside.term) == (2, 1, 2)
    assert policy.row == next(
        row for row in book.policies(actor=ANA).policies if row.reference == "A-1"
    )
    with pytest.raises(QuoteNotFoundError, match="keeps nothing under the reference Z-1"):
        book.policy("Z-1")


@pytest.mark.every_case_on_store_servers
@pytest.mark.parametrize(
    ("cover_ends", "year", "first", "ran"),
    [
        ("end_of_day", NEXT_YEAR, "2028-01-01", 152 / 366),
        ("start_of_day", SAME_DAY, "2027-12-31", 153 / 365),
    ],
)
def test_the_docs_sql_reads_the_version_in_force_on_every_day_of_two_terms(
    book: QuoteBook,
    bound: Any,
    store: Target,
    cover_ends: str,
    year: dict[str, str],
    first: str,
    ran: float,
) -> None:
    in_force, cost = documented_sql("Policies and their changes")
    if cover_ends == "start_of_day":
        # As the page says to write it where a policy covers no part of its expiry date.
        assert in_force.count("d.expiry_date >= '") == 1
        in_force = in_force.replace("d.expiry_date >= '", "d.expiry_date > '")
    form = FORM.model_copy(update={"cover_ends": cover_ends})
    with _opened(store, form) as book:
        adjusted = actioned(book, bound)
        # The next term's first option is made before the first's last MTA.
        renewed = bind(book, final_quote(book, None, continued(2), **year))
        actioned(book, book.get("A-1", adjusted.option), effective_date="2027-09-01")
        actioned(book, renewed, "cancellation", effective_date="2028-06-01")

    last = (date.fromisoformat(first) - timedelta(days=1)).isoformat()
    for day, option in {
        "2026-12-31": None, "2027-01-01": 1, "2027-02-28": 1, MIDYEAR: 2, "2027-08-31": 2,
        "2027-09-01": 4, last: 4, first: 3, "2028-05-31": 3, "2028-06-01": None,
        "2028-12-31": None,
    }.items():  # fmt: skip
        listed = [] if option is None else [("A-1", option)]
        assert sql(store, in_force.replace("2026-08-08", day)) == listed, day
    # The first term's MTAs change no price, and the second ran for some of its days.
    cancelled = pytest.approx(round(500.0 * ran, 2))
    assert sorted(sql(store, cost)) == [("A-1", 1, 500.0, 500.0), ("A-1", 2, cancelled, cancelled)]


def test_a_policy_is_led_by_the_term_the_day_is_in_at_the_version_it_stands_at(
    book: QuoteBook, bound: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    adjusted = actioned(book, bound, effective_date=MIDYEAR)
    renewed = bind(
        book,
        final_quote(
            book, None, continued(2), inception_date="2028-02-01", expiry_date="2029-01-31"
        ),
    )
    actioned(book, renewed, "cancellation", effective_date="2028-10-01")
    assert adjusted.option == 2

    def standing(day: str) -> tuple[Any, ...]:
        on(book, monkeypatch, day)
        policy = book.policy("A-1")
        return (
            policy.leads,
            policy.row.status,
            policy.row.renews_on,
        )

    begins = date(2028, 2, 1)
    # Before it begins its first term leads all the same, at the version it stands at.
    assert standing("2026-12-31") == (2, "bound", begins)
    assert standing("2027-01-01") == (2, "bound", begins)
    assert standing("2027-12-31") == (2, "bound", begins)
    # Between the two terms the first leads yet.
    assert standing("2028-01-01") == (2, "bound", begins)
    # The second is cancelled from when it leads, before the day that takes effect as on it.
    assert standing("2028-02-01") == (4, "cancelled", None)
    assert standing("2028-10-01") == (4, "cancelled", None)


def test_the_docs_sql_finds_what_each_policy_was_renewed_as_whichever_option_was_bound(
    book: QuoteBook, bound: Any, store: Target
) -> None:
    [renewals] = documented_sql("Which policies were renewed", store.backend)

    def renewed() -> list[tuple[Any, ...]]:
        """Each term of a policy with what it was renewed as, by its label."""
        rows = sql(store, renewals)
        return [(row[0], row[1], row[3] and f"{row[3]}/{row[4]}") for row in rows]

    # Offered and not bound, a renewal is none yet.
    final_quote(book, None, continued(1), **NEXT_YEAR)
    assert renewed() == [("A-1", 1, None)]

    # Under a reference of its own, what was bound is an alternative of what was renewed.
    bind(book, final_quote(book, "B-1"))
    make(book, "R-1", source=Source("B-1", 1, "renewal"))
    bind(book, final_quote(book, None, Source("R-1", 1, "alternative"), **NEXT_YEAR))
    # Under the policy's own, it is the option bound in the next term.
    bind(book, final_quote(book, None, continued(1), **NEXT_YEAR))

    assert renewed() == [
        ("A-1", 1, "A-1/3"),
        ("A-1", 2, None),
        ("B-1", 1, "R-1/2"),
        ("R-1", 1, None),
    ]


def test_the_docs_sql_tells_a_renewal_from_what_had_its_reference_before_or_since(
    book: QuoteBook, store: Target
) -> None:
    [renewals] = documented_sql("Which policies were renewed", store.backend)

    def renewed_as(reference: str) -> Any:
        [row] = [each for each in sql(store, renewals) if each[0] == reference]
        return row[3] and f"{row[3]}/{row[4]}"

    def renewal_of(reference: str) -> Source:
        return Source(reference, 1, "renewal")

    def alternative_of(reference: str, option: int) -> Source:
        return Source(reference, option, "alternative")

    for reference in ("A-1", "B-1", "C-1"):
        bind(book, final_quote(book, reference))

    # Under a reference another quote had before it, an alternative of the renewal is bound.
    put_by(book, make(book, "R-1"))
    make(book, "R-1", source=renewal_of("A-1"))
    bind(book, final_quote(book, None, alternative_of("R-1", 2), **NEXT_YEAR))
    assert renewed_as("A-1") == "R-1/3"

    # The renewal put by, a quote that is none of the policy's is bound under its reference.
    first = put_by(book, make(book, "S-1", source=renewal_of("B-1")))
    since = final_quote(book, "S-1", **NEXT_YEAR)
    bound = bind(book, since)
    assert (renewed_as("B-1"), renewed_as("S-1")) == (None, None)
    # That put by in its turn, the renewal is taken up again, by an alternative made after both.
    put_by(book, undo(book, bound))
    restored(book, first)
    bind(book, final_quote(book, None, alternative_of("S-1", 1), **NEXT_YEAR))
    assert renewed_as("B-1") == "S-1/3"

    # A quote never bound was renewed, and its reference is another policy's now.
    draft = make(book, "D-1")
    bind(book, final_quote(book, "T-1", renewal_of("D-1"), **NEXT_YEAR))
    put_by(book, draft)
    bind(book, final_quote(book, "D-1"))
    assert (renewed_as("D-1"), renewed_as("T-1"), renewed_as("C-1")) == (None, None, None)


def test_a_policy_cancelled_and_renewed_since_is_listed_by_the_term_it_is_in(
    book: QuoteBook, bound: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    done = actioned(book, bound, "cancellation", effective_date="2027-11-01")
    draft = make(book, None, source=continued(2), values=policy_values(**NEXT_YEAR))

    def listed(day: str) -> tuple[Any, ...]:
        on(book, monkeypatch, day)
        [row] = book.policies(actor=ANA).policies
        return row.status, row.inception_date, [entry.option for entry in row.in_progress]

    first, second = date(2027, 1, 1), date(2028, 1, 1)
    # A renewal not bound leaves the policy listed as it was, whatever its dates.
    assert listed("2027-10-31") == ("cancelled", first, [3])
    assert listed("2027-11-01") == ("cancelled", first, [3])
    assert listed("2028-06-01") == ("cancelled", first, [3])

    ready = save(book, draft, values=policy_values(**NEXT_YEAR))
    bind(book, book.finalise("A-1", 3, version=ready.version, actor=ANA, release=RELEASE))
    assert listed("2027-10-31") == ("cancelled", first, [])
    assert listed("2027-12-31") == ("cancelled", first, [])
    assert listed("2028-01-01") == ("bound", second, [])
    assert done.option == 2


def test_a_policy_cancelled_from_inception_leaves_every_other_term(
    book: QuoteBook, bound: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The next year's renewal, cancelled from inception before it begins, and written again."""

    def standing(day: str) -> tuple[Any, ...]:
        on(book, monkeypatch, day)
        policy = book.policy("A-1")
        row = policy.row
        [listed] = book.policies(actor=ANA).policies
        assert listed == row
        said = (row.status, row.cancelled_from_inception, row.renews_on)
        return policy.leads, *said

    first, begins = "2027-06-01", date(2028, 1, 1)
    renewed = bind(book, final_quote(book, None, continued(1), **NEXT_YEAR))
    assert standing(first) == (1, "bound", False, begins)

    ended = actioned(book, renewed, "cancellation", cancelled_from_inception=True)
    assert (ended.details["effective_date"], ended.current_option) == ("2028-01-01", 3)
    # This year's cover stands as it did, and is renewed by nothing.
    assert standing(first) == (1, "bound", False, None)
    assert standing("2028-06-01") == (3, "cancelled", True, None)

    # The next term can begin from the same day, and is what this one is renewed by.
    again = bind(book, final_quote(book, None, continued(3), **NEXT_YEAR))
    assert (again.term, again.earliest_inception) == (3, "2028-01-01")
    assert standing(first) == (1, "bound", False, begins)
    assert standing("2028-06-01") == (4, "bound", False, None)


@pytest.mark.parametrize(
    "details", [{"cancelled_from_inception": True}, {"effective_date": "2027-11-01"}]
)
def test_a_policy_is_cancelled_as_soon_as_its_cancellation_is_actioned(
    book: QuoteBook, bound: Any, monkeypatch: pytest.MonkeyPatch, details: dict[str, Any]
) -> None:
    def listed() -> tuple[Any, ...]:
        page = book.policies(actor=ANA, statuses=["cancelled"])
        rows = [(row.reference, row.status) for row in page.policies]
        return rows, page.counts["cancelled"], page.counts["bound"]

    on(book, monkeypatch, "2026-12-01")
    quoted = change(book, bound, "cancellation", **details)
    assert listed() == ([], 0, 1)

    done = action(book, quoted)
    assert listed() == ([("A-1", "cancelled")], 1, 0)
    assert book.policy("A-1").row.cancelled_from_inception is ("effective_date" not in details)

    undo(book, done)
    assert listed() == ([], 0, 1)


# ── The Quotes page's list ──────────────────────────────────────────────────

TODAY = date(2026, 6, 15)
_COMMON: dict[str, Any] = {
    "created_date": TODAY,
    "created_by": ANA,
    "modified_date": TODAY,
    "modified_by": ANA,
    "saved_by": ANA,
}


def _reference(rng: random.Random, name: str) -> Iterator[dict[str, Any]]:
    """The rows of a reference the rules could have left: terms, one bound option in each but
    perhaps the last, others closed or not, changes of it in a line, and changes at quote, in date
    and out."""
    options = iter(range(1, 100))
    versions = random.Random(name)
    began = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=rng.randrange(100_000))
    start = TODAY + timedelta(days=rng.choice([-400, -100, 0, 1, 90]))

    def entry(**held: Any) -> dict[str, Any]:
        return {
            "quote_reference": name,
            "quote_option": next(options),
            "archived": rng.random() < 0.3,
            "assignee": rng.choice([ANA, JO]),
            "saved_at": began + timedelta(minutes=rng.randrange(5000)),
            "quote_version": versions.randrange(1, 9),
            "saved_by": versions.choice([ANA, JO]),
            "quote_name": rng.choice([None, "Fleet", "Hull "]),
            "insured": rng.choice([None, "Acme", "acme", "Zed", "Éclair"]),
            "broker": rng.choice([None, "Marsh_1"]),
            "content_version": rng.choice([None, 1, 2]),
            "inception_date": start,
            "expiry_date": start + timedelta(days=364),
            "change_date": None,
            "change_from_inception": None,
            "source_option": None,
            "source_relation": None,
            "source_version": None,
            **held,
        }

    for term in range(1, rng.choice([1, 1, 2, 3]) + 1):
        written = None if term == 1 and rng.random() < 0.5 else term
        made = [
            entry(term=written, stage=rng.choice(["draft", "final", "declined", "not_taken_up"]))
            for _ in range(rng.choice([1, 1, 2, 3]))
        ]
        stands = rng.choice(made) if rng.random() < 0.7 else None
        if stands is not None:
            stands.update(stage="bound", archived=False)
        yield from made
        if stands is None:
            return
        for _ in range(rng.choice([0, 0, 1, 2, 3])):
            relation, stage = (
                rng.choice(["mta", "mta", "cancellation"]),
                rng.choice(["quote", "actioned"]),
            )
            in_date = stage == "actioned" or rng.random() < 0.8
            changed = entry(
                term=written,
                stage=stage,
                source_option=stands["quote_option"],
                source_relation=relation,
                source_version=stands["content_version"] if in_date else 9,
                change_date=start + timedelta(days=rng.randrange(364)),
            )
            if relation == "cancellation" and rng.random() < 0.4:
                changed.update(change_from_inception=True, change_date=start)
            if stage == "actioned":
                changed["archived"], stands = False, changed
            yield changed
            if stage == "actioned" and relation == "cancellation":
                break
        start += timedelta(days=365)


def _expected(name: str, entries: list[dict[str, Any]]) -> PolicyRow:
    """The row of the reference *name* as the rules say it, one entry at a time."""

    def term(entry: dict[str, Any]) -> int:
        return entry["term"] or 1

    def kind(entry: dict[str, Any]) -> Any:
        return entry["source_relation"] if entry["stage"] in ("quote", "actioned") else "quote"

    closed = ("declined", "not_taken_up")
    versions: dict[int, list[dict[str, Any]]] = {}
    for entry in entries:
        if entry["stage"] in ("bound", "actioned"):
            versions.setdefault(term(entry), []).append(entry)

    def in_progress(entry: dict[str, Any]) -> bool:
        stands = versions.get(term(entry), [])[-1:]
        if entry["archived"] or entry["stage"] in ("bound", "actioned", *closed):
            return False
        if entry["stage"] != "quote":
            return not stands
        return (entry["source_option"], entry["source_version"] or 0) == (
            stands[0]["quote_option"],
            stands[0]["content_version"] or 0,
        )

    if versions:
        begun = [each for each, held in versions.items() if held[0]["inception_date"] <= TODAY]
        leads = versions[max(begun) if begun else min(versions)][-1]
    else:
        live = [entry for entry in entries if not entry["archived"]] or entries
        live = [entry for entry in live if entry["stage"] not in closed] or live
        leads = max(live, key=lambda entry: (entry["saved_at"], entry["quote_option"]))
    cancelled = leads["stage"] == "actioned" and kind(leads) == "cancellation"

    def void(held: list[dict[str, Any]]) -> bool:
        return kind(held[-1]) == "cancellation" and bool(held[-1]["change_from_inception"])

    stage = leads["stage"] if leads["stage"] in ("draft", "final", *closed) else "bound"
    following = [
        held for each, held in sorted(versions.items()) if each > term(leads) and not void(held)
    ]
    named = [leads[column] for column in ("quote_name", "insured") if leads[column]]
    newest = max(entries, key=lambda entry: (entry["saved_at"], entry["quote_option"]))
    return PolicyRow(
        reference=name,
        title=named[0].strip() if named else f"{name}/{leads['quote_option']}",
        insured=leads["insured"],
        broker=leads["broker"],
        inception_date=leads["inception_date"],
        term=term(leads),
        status="cancelled" if cancelled else stage,
        cancelled_from_inception=cancelled and bool(leads["change_from_inception"]),
        renews_on=following[0][0]["inception_date"] if following else None,
        archived=leads["archived"],
        in_progress=[
            PolicyEntry(e["quote_option"], term(e), kind(e), e["stage"], e["assignee"])
            for e in entries
            if in_progress(e)
        ],
        saved_at=newest["saved_at"],
        saved_by=newest["saved_by"],
        version=sum(entry["quote_version"] for entry in entries),
    )


def _found(entry: dict[str, Any], word: str) -> bool:
    option = re.fullmatch(r"(.+)/(\d+)", word)
    if option is not None:
        named = option[1].lower() in entry["quote_reference"].lower()
        return named and entry["quote_option"] == int(option[2])
    searched = ("quote_reference", "quote_name", "insured", "broker")
    return any(word.lower() in (entry[column] or "").lower() for column in searched)


@pytest.mark.every_case_on_store_servers
@pytest.mark.parametrize("seed", range(3))
def test_the_list_is_what_the_rules_say_of_each_reference(
    book: QuoteBook, monkeypatch: pytest.MonkeyPatch, seed: int
) -> None:
    rng = random.Random(seed)
    names = [f"R-{at:03d}" if at % 5 else f"r_{at}%x" for at in range(60)]
    held = {name: list(_reference(rng, name)) for name in names}
    with book._engine.begin() as connection:
        rows = [{**_COMMON, **row} for entries in held.values() for row in entries]
        connection.execute(insert(book._details), rows)
    on(book, monkeypatch, TODAY.isoformat())
    want = {name: _expected(name, entries) for name, entries in held.items()}

    def at(row: PolicyRow) -> str:
        return "archived" if row.archived else row.status

    filters = ("draft", "final", "bound", "cancelled", "declined", "not_taken_up", "archived")
    assert set(filters) == {at(row) for row in want.values()}
    assert {"declined", "not_taken_up"} <= {row.status for row in want.values()}
    # Some before that inception and some after it.
    assert {
        row.inception_date > TODAY for row in want.values() if row.cancelled_from_inception
    } == {
        True,
        False,
    }
    mine = sum(any(e.assignee == ANA for e in row.in_progress) for row in want.values())
    searches = ["", "acme", "r_ x", "R-00/1", "fleet MARSH_1", "nothing"]
    for search in searches:
        for assignee in (None, ANA, JO):
            narrowed = [
                want[name]
                for name in names
                if any(all(_found(e, word) for word in search.split()) for e in held[name])
                and (
                    assignee is None or any(e.assignee == assignee for e in want[name].in_progress)
                )
            ]
            counts = {each: sum(at(row) == each for row in narrowed) for each in filters}
            sort = rng.choice(["saved", "reference", "insured"])
            some = rng.sample(filters, 3)
            for statuses in (filters, ("draft", "final", "bound"), ("archived",), some, ()):
                said = (search, assignee, sort, statuses)
                got: list[PolicyRow] = []
                cursor = None
                while True:
                    page = book.policies(
                        actor=ANA, statuses=statuses, search=search, assignee=assignee,
                        sort=sort, cursor=cursor, limit=7,
                    )  # fmt: skip
                    assert len(page.policies) <= 7, said
                    got += page.policies
                    assert page.counts == {"mine": mine, **counts}, said
                    cursor = page.next_cursor
                    if cursor is None:
                        break
                by_reference = {row.reference: row for row in got}
                assert len(by_reference) == len(got), said
                assert by_reference == {
                    row.reference: row for row in narrowed if at(row) in statuses
                }, said
                if sort == "saved":
                    # The others are in the database's own order of letters.
                    moments = [row.saved_at for row in got]
                    assert moments == sorted(moments, reverse=True), said
    for name in names[:12]:
        policy = book.policy(name)
        assert policy.row == want[name]
        assert [entry.option for entry in policy.entries] == [e["quote_option"] for e in held[name]]
        assert policy.entries[policy.leads - 1].archived == want[name].archived


def test_the_list_is_in_order_and_one_page_after_another(book: QuoteBook) -> None:
    for reference, insured in (("Q-2", "Beta"), ("Q-1", "acme"), ("Q-3", "Acme")):
        make(book, reference, values=policy_values(insured=insured))
    jo = make(book, "JO-1", values=policy_values(insured="Zed"))
    book.assign("JO-1", 1, version=jo.version, actor=ANA, assignee=JO)
    # Saved last as an option of an earlier reference, which it brings to the top.
    make(book, None, source=Source("Q-2", 1, "alternative"), values=policy_values(insured="Beta"))

    def listed(sort: Any, **narrowed: Any) -> list[str]:
        found: list[str] = []
        cursor = None
        while True:
            page = book.policies(actor=ANA, sort=sort, limit=1, cursor=cursor, **narrowed)
            found += [row.reference for row in page.policies]
            cursor = page.next_cursor
            if cursor is None:
                return found

    assert listed("saved") == ["Q-2", "JO-1", "Q-3", "Q-1"]
    assert listed("reference") == ["JO-1", "Q-1", "Q-2", "Q-3"]
    # Whatever the case, ties in the references' order.
    assert listed("insured") == ["Q-1", "Q-3", "Q-2", "JO-1"]
    assert listed("saved", assignee=ANA) == ["Q-2", "Q-3", "Q-1"]
    assert listed("saved", assignee=JO) == ["JO-1"]
    given = book.policies(actor=ANA, sort="reference", limit=1).next_cursor
    for sort, cursor in (("saved", given), ("reference", "x"), ("reference", "W10=")):
        with pytest.raises(QuoteStoreError, match="not one this list gave"):
            book.policies(actor=ANA, sort=sort, cursor=cursor)  # type: ignore[arg-type]
