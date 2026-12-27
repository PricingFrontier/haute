"""The history of a policy's entries (specs/workbench): a row for every step of each one's life, the
last of them the entry as it stands, with the premium at each and what that differs by. Each test
runs on SQLite and on each SQL Server or PostgreSQL server the environment names, as
tests/test_quote_book.py's do."""

# The fixtures the files share are imported, and each test names those it takes.
# ruff: noqa: F401, F811

from __future__ import annotations

from typing import Any

import pytest

from haute._quote_store import (
    AmendmentAnswer,
    EntryStep,
    Premium,
    PricedOutputs,
    QuoteBook,
    Source,
)
from haute._workbench_change import Priced
from haute._workbench_charge import FullTerm
from tests._store_servers import Target
from tests.test_quote_book import (
    AMOUNTS,
    ANA,
    JO,
    RELEASE,
    bind,
    book,
    document,
    make,
    op,
    policy_values,
    save,
    sqlserver_locking,
    store,
    undo,
)
from tests.test_quote_book_amend import amend, sheets
from tests.test_quote_book_changes import action, change, change_values, save_change

#: What nothing has: a premium not known, and nothing to compare one with.
NONE = Premium()


def steps(book: QuoteBook, option: int = 1, reference: str = "A-1") -> list[EntryStep]:
    return book.policy(reference).steps[option]


def said(book: QuoteBook, option: int = 1) -> list[tuple[Any, ...]]:
    """Each step of the *option* of ``A-1``: its stage and what was done, and its premiums, each
    beside what it differs by."""
    return [
        (
            step.stage,
            step.action,
            (step.premium.full_term, step.differs.full_term),
            (step.premium.charged, step.differs.charged),
        )
        for step in steps(book, option)
    ]


def priced(book: QuoteBook, quote: Any, premium: float, **kwargs: Any) -> Any:
    """*quote* saved at *premium* for the full term."""
    kwargs.setdefault("values", policy_values())
    held = {"transaction_details": {**AMOUNTS, "full_term_premium": premium}}
    return save(book, quote, document={**document(), **held}, **kwargs)


def finalised(book: QuoteBook, quote: Any, *, by: str = ANA) -> Any:
    return book.finalise(
        quote.reference, quote.option, version=quote.version, actor=by, release=RELEASE
    )


def reopened(book: QuoteBook, quote: Any, reason: str = "A higher limit") -> Any:
    return book.reopen(
        quote.reference, quote.option, version=quote.version, actor=JO, reason=reason
    )


def sold(book: QuoteBook, premium: float = 10_000) -> Any:
    """``A-1/1`` bound at *premium*."""
    made = make(book, values=policy_values())
    return bind(book, finalised(book, priced(book, made, premium)))


def adjusted(book: QuoteBook, version: Any, premium: float, old: float, **details: Any) -> Any:
    """An MTA of *version* saved at *premium*, what it changes pricing at *old*."""
    made = change(book, version, **details)
    return priced(book, made, premium, old=FullTerm(old), values=change_values(**details))


def test_each_step_of_a_quote_is_a_row_which_its_saves_write_over(book: QuoteBook) -> None:
    draft = make(book, values=policy_values())
    [made] = steps(book)
    assert (made.stage, made.action, made.by, made.reason) == ("draft", "created", ANA, None)
    assert (made.at, made.premium, made.differs) == (draft.saved_at, NONE, NONE)

    first = priced(book, draft, 9_000)
    saved = priced(book, first, 10_000, by=JO)
    # What is no step of its life begins no row: who it is with, a note, being put away and back.
    away = book.archive("A-1", 1, version=saved.version, actor=ANA)
    back = book.restore("A-1", 1, version=away.version, actor=ANA)
    given = book.assign("A-1", 1, version=back.version, actor=ANA, assignee=JO)
    [held] = steps(book)
    assert (held.stage, held.action, held.at, held.by) == ("draft", "created", saved.saved_at, JO)
    assert (held.premium, held.differs) == (Premium(10_000, 10_000), NONE)

    bind(book, finalised(book, given), by=JO)
    nothing = (10_000, 0)
    assert said(book) == [
        ("draft", "created", (10_000, None), (10_000, None)),
        ("final", "finalised", nothing, nothing),
        ("bound", "bound", nothing, nothing),
    ]
    assert [step.by for step in steps(book)] == [JO, ANA, JO]
    ats = [step.at for step in steps(book)]
    assert ats == sorted(set(ats))


def test_a_final_quote_reopened_keeps_the_row_it_was_offered_at(book: QuoteBook) -> None:
    final = finalised(book, priced(book, make(book, values=policy_values()), 10_000))
    draft = reopened(book, final)
    # Until it is saved it holds what was offered.
    assert said(book)[-1] == ("draft", "reopened", (10_000, 0), (10_000, 0))

    finalised(book, priced(book, draft, 10_500))

    assert said(book) == [
        ("draft", "created", (10_000, None), (10_000, None)),
        ("final", "finalised", (10_000, 0), (10_000, 0)),
        ("draft", "reopened", (10_500, 500), (10_500, 500)),
        ("final", "finalised", (10_500, 0), (10_500, 0)),
    ]
    assert [step.reason for step in steps(book)] == [None, None, "A higher limit", None]


def test_a_quote_saved_unpriced_has_no_premium_and_nothing_differs_from_it(
    book: QuoteBook,
) -> None:
    final = finalised(book, priced(book, make(book, values=policy_values()), 10_000))
    bare = save(book, reopened(book, final), priced=False, values=policy_values())
    assert said(book)[1:] == [
        ("final", "finalised", (10_000, 0), (10_000, 0)),
        ("draft", "reopened", (None, None), (None, None)),
    ]
    book.record_outcome(
        "A-1", 1, outcome="declined", version=bare.version, actor=ANA, reason="Too many losses"
    )
    last = steps(book)[-1]
    assert (last.stage, last.action, last.reason) == ("declined", "declined", "Too many losses")


def test_what_changes_a_policy_says_what_its_premium_comes_to_with_it(book: QuoteBook) -> None:
    bound = sold(book)
    # 146 of its 365 days are left: 40% of what its premium goes up by, then of what it comes down.
    day = {"effective_date": "2027-08-08"}
    first = action(book, adjusted(book, bound, 12_000, 10_000, **day))
    second = action(book, adjusted(book, first, 11_000, 12_000, **day))
    gone = action(
        book,
        save_change(
            book,
            change(book, second, "cancellation", **day),
            priced=False,
            values=change_values(cancellation_reason="Sold", **day),
        ),
    )

    assert gone.option == 4
    assert said(book, 2) == [
        ("quote", "created", (12_000, 2_000), (10_800, 800)),
        ("actioned", "actioned", (12_000, 2_000), (10_800, 800)),
    ]
    assert said(book, 3)[-1] == ("actioned", "actioned", (11_000, -1_000), (10_400, -400))
    # A cancellation has no premium for the full term, and gives back what is left of what was
    # charged: 40% of 10,000, and all of the 800 and the 400, which were for those days alone.
    assert said(book, 4)[-1] == ("actioned", "actioned", (None, None), (6_000, -4_400))
    # What the quote is bound at is as it was.
    assert said(book)[-1] == ("bound", "bound", (10_000, 0), (10_000, 0))


def test_an_mta_on_dearer_rates_differs_from_the_premium_the_policy_stands_at(
    book: QuoteBook,
) -> None:
    # What it changes stands at 10,000 and prices at 11,000 on the rates the MTA is at.
    adjusted(book, sold(book), 12_000, 11_000, effective_date="2027-08-08")

    # Up 2,000 on what the policy stands at, and charged for the 1,000 the change itself makes.
    assert said(book, 2) == [("quote", "created", (12_000, 2_000), (10_400, 400))]


def repriced(book: QuoteBook, quote: Any, premium: float, way: Any) -> Any:
    """*quote*, standing at 10,000 on the rates as they are, amended to what prices at *premium*,
    which it is given or not as *way* says."""

    def at(amount: float) -> PricedOutputs:
        amounts = {**AMOUNTS, "full_term_premium": amount}
        return PricedOutputs(RELEASE, Priced({**document(), "transaction_details": amounts}))

    values = sheets(book, quote)
    values["policy"][0]["region"] = f"south {quote.version}"
    priced = {"amended": at(premium), "stored": at(10_000)}
    asked = amend(book, quote, values, **priced)
    answer = AmendmentAnswer(asked.confirm, way, f"To {way}")
    return amend(book, quote, values, **priced, answer=answer).quote


def test_an_amendment_is_a_row_at_the_premium_it_leaves_the_quote_at(book: QuoteBook) -> None:
    quote = finalised(book, priced(book, make(book, values=policy_values()), 10_000))
    quote = repriced(book, quote, 10_400, "change")
    quote = bind(book, repriced(book, quote, 11_000, "keep"))
    quote = repriced(book, quote, 10_900, "change")

    risen, same = (10_400, 400), (10_400, 0)
    assert said(book)[2:] == [
        ("final", "amended", risen, risen),
        ("final", "amended", same, same),
        ("bound", "bound", same, same),
        ("bound", "amended", (10_900, 500), (10_900, 500)),
    ]
    assert [step.reason for step in steps(book)][2:] == ["To change", "To keep", None, "To change"]
    # What changes the policy next changes it from there: 40% of the 1,100 it goes up by.
    adjusted(book, quote, 12_000, 10_900, effective_date="2027-08-08")
    assert said(book, 2) == [("quote", "created", (12_000, 1_100), (11_340, 440))]


def test_a_final_quote_amended_stays_final_and_is_bound_and_changed_at_its_premium(
    book: QuoteBook, store: Target
) -> None:
    final = finalised(book, priced(book, make(book, values=policy_values()), 10_000))
    values = sheets(book, final)
    values["policy"][0]["region"] = "south"
    amended = amend(book, final, values).quote
    nothing = (10_000, 0)
    held = [
        ("draft", "created", (10_000, None), (10_000, None)),
        ("final", "finalised", nothing, nothing),
        ("final", "amended", nothing, nothing),
    ]
    assert said(book) == held

    bound = bind(book, amended)
    assert said(book) == [*held, ("bound", "bound", nothing, nothing)]
    adjusted(book, bound, 12_000, 10_000, effective_date="2027-08-08")
    assert said(book, 2) == [("quote", "created", (12_000, 2_000), (10_800, 800))]

    # With no row before it, it is at the stage the quote is.
    store.run("DELETE FROM haute_activity WHERE action <> 'amended'")
    assert [step[:2] for step in said(book)] == [("bound", "amended")]


def test_an_undo_an_amendment_and_a_bind_again_each_keep_the_row_before(book: QuoteBook) -> None:
    bound = sold(book)
    values = sheets(book, bound)
    values["policy"][0]["region"] = "south"
    amended = amend(book, bound, values).quote
    final = undo(book, amended, reason="Wrong option")
    bind(book, finalised(book, priced(book, reopened(book, final), 9_500)))

    nothing = (10_000, 0)
    assert said(book)[2:] == [
        ("bound", "bound", nothing, nothing),
        ("bound", "amended", nothing, nothing),
        ("final", "undone", nothing, nothing),
        ("draft", "reopened", (9_500, -500), (9_500, -500)),
        ("final", "finalised", (9_500, 0), (9_500, 0)),
        ("bound", "bound", (9_500, 0), (9_500, 0)),
    ]
    assert steps(book)[4].reason == "Wrong option"


def test_an_mta_undone_is_at_quote_again_and_charges_what_it_is_saved_to(book: QuoteBook) -> None:
    bound = sold(book)
    day = {"effective_date": "2027-08-08"}
    done = action(book, adjusted(book, bound, 12_000, 10_000, **day))
    quote = undo(book, done, reason="Wrong day")
    priced(book, quote, 13_000, old=FullTerm(10_000), values=change_values(**day))

    assert said(book, 2) == [
        ("quote", "created", (12_000, 2_000), (10_800, 800)),
        ("actioned", "actioned", (12_000, 2_000), (10_800, 800)),
        ("quote", "undone", (13_000, 3_000), (11_200, 1_200)),
    ]


def test_what_an_mta_came_to_stands_whatever_is_done_since_to_what_it_changed(
    book: QuoteBook,
) -> None:
    """Each of its rows is told from the policy as it was when the MTA was made."""
    day = {"effective_date": "2027-08-08"}
    bound = sold(book)
    done = action(book, adjusted(book, bound, 12_000, 10_000, **day))
    second = adjusted(book, done, 11_000, 12_000, **day)
    made, then = said(book, 2), said(book, 3)
    assert made == [
        ("quote", "created", (12_000, 2_000), (10_800, 800)),
        ("actioned", "actioned", (12_000, 2_000), (10_800, 800)),
    ]
    assert then == [("quote", "created", (11_000, -1_000), (10_400, -400))]

    # The first is taken back and saved to another premium, which the second was not made from.
    book.archive("A-1", 3, version=second.version, actor=ANA)
    quote = undo(book, done, reason="Wrong limit")
    dearer = priced(book, quote, 13_000, old=FullTerm(10_000), values=change_values(**day))
    undone = ("quote", "undone", (13_000, 3_000), (11_200, 1_200))
    assert (said(book, 2), said(book, 3)) == ([*made, undone], then)

    # Then the policy both were made of is amended.
    book.archive("A-1", 2, version=dearer.version, actor=ANA)
    repriced(book, book.get("A-1", 1), 11_000, "change")
    assert said(book)[-1] == ("bound", "amended", (11_000, 1_000), (11_000, 1_000))
    assert (said(book, 2), said(book, 3)) == ([*made, undone], then)
    # One made now is told from what it is amended to.
    adjusted(book, book.get("A-1", 1), 12_000, 11_000, **day)
    assert said(book, 4) == [("quote", "created", (12_000, 1_000), (11_400, 400))]


def test_what_a_change_was_made_from_before_its_history_begins_is_not_known(
    book: QuoteBook, store: Target
) -> None:
    adjusted(book, sold(book), 12_000, 10_000, effective_date="2027-08-08")
    store.run("DELETE FROM haute_activity WHERE quote_option = 1 AND action <> 'bound'")
    assert said(book, 2) == [("quote", "created", (12_000, None), (None, 800))]


def test_an_entry_its_history_says_nothing_of_has_a_row_as_it_stands(
    book: QuoteBook, store: Target
) -> None:
    quote = priced(book, make(book, values=policy_values()), 10_000)
    store.run("UPDATE quote_details SET stage = 'final'")
    assert said(book) == [
        ("draft", "created", (10_000, None), (10_000, None)),
        ("final", None, (10_000, 0), (10_000, 0)),
    ]
    store.run("DELETE FROM haute_activity")
    [only] = steps(book)
    assert (only.stage, only.action, only.at, only.by) == ("final", None, quote.saved_at, ANA)
    assert only.premium == Premium(10_000, 10_000)


def test_a_step_whose_charge_was_not_kept_or_cannot_be_read_says_no_premium(
    book: QuoteBook, store: Target
) -> None:
    final = finalised(book, priced(book, make(book, values=policy_values()), 10_000))
    priced(book, reopened(book, final), 10_500)
    for kept in ("NULL", "'none of ours'"):
        store.run(f"UPDATE haute_activity SET charge = {kept} WHERE quote_version = 2")
        assert said(book) == [
            ("draft", "created", (None, None), (None, None)),
            ("final", "finalised", (None, None), (None, None)),
            ("draft", "reopened", (10_500, None), (10_500, None)),
        ]
