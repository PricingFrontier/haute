"""What an amendment does to its quote's price, and what is asked about first (specs/workbench,
Amend): the ways each can be made, told from what the quote charges and from its details priced as
they would be amended and as they are stored. What is written is the book's
(tests/test_quote_book_amend.py)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

import pytest

from haute._quote_store import QuoteLockedError
from haute._quote_store._amend import Amended
from haute._quote_store._amend_check import AmendmentAnswer, AmendmentCheck, PricedRows, checked
from haute._workbench_checks import Check
from tests._workbench_helpers import form_table, tables_form

PLACED = {"name": "placed", "type": "bool", "validation": True}
FORM = tables_form([form_table("layers", outputs=[("share", "float"), PLACED], many=True)])
CHANGE = {"table": "policy", "row": None, "column": "limit", "before": 10, "after": 12}
#: A row the quote holds that the form allows no more.
FIRE = "covers row 3 (Fire)"
GONE = f"{FIRE} is no longer on the form"
NO_STATE = "No rate for ZZ."


def priced(premium: float | None = 500.0, *fails: str, fee: float | None = 0.0) -> PricedRows:
    """A quote charged *premium* and *fee*, whose layers *fails* are not placed."""
    total = None if premium is None or fee is None else premium + fee
    charged = {"premium_charged": premium, "fee_charged": fee, "total_charged": total}
    failed = [Check("validation", "layers", "placed", passed=False, rows=fails)] if fails else []
    return PricedRows({"transaction_details": [charged]}, failed)


def check(
    amended: PricedRows | str,
    stored: PricedRows | str,
    *,
    final: bool = False,
    keeps: bool = True,
    dropped: Sequence[str] = (),
    held: PricedRows | None = None,
    after: int = 12,
) -> AmendmentCheck:
    work = Amended([{**CHANGE, "after": after}], [], [], {}, keeps)
    return checked(FORM, "M-1/1", final, work, dropped, held or priced(), amended, stored)


def unplaced(*rows: str) -> str:
    return f"layers row{'s' if len(rows) > 1 else ''} {', '.join(rows)}.placed does not pass"


def moved(name: str, before: float | None, after: float | None) -> dict[str, Any]:
    row = {"table": "transaction_details", "row": None}
    return {**row, "column": name, "before": before, "after": after}


@pytest.mark.parametrize("final", [False, True], ids=["bound", "final"])
@pytest.mark.parametrize(
    ("amended", "stored", "more", "way"),
    [
        (priced(), priced(), {}, "change"),
        # The changes bring it back to what is charged, or what is stored prices no more.
        (priced(), priced(550.0), {}, "change"),
        (priced(), NO_STATE, {}, "change"),
        (priced(), priced(), {"keeps": False}, "change"),
        # Only the rates have moved it since, or the release fails it whatever its details.
        (priced(600.0), priced(600.0), {}, "keep"),
        (priced(500.0, "2"), priced(500.0, "2"), {}, "keep"),
        (priced(600.0, "2"), priced(600.0, "2"), {}, "keep"),
        # A row the form allows no more would go with the price.
        (priced(), priced(), {"dropped": [FIRE]}, "keep"),
        # One SQL brought in without its amounts.
        (priced(), priced(), {"held": PricedRows({"transaction_details": []}, [])}, "keep"),
    ],
    ids=[
        "nothing moves",
        "moved back",
        "stored without a price",
        "a priced row changed",
        "dearer rates",
        "failing already",
        "dearer rates and failing already",
        "a row no longer allowed",
        "no amounts",
    ],
)
def test_what_the_changes_do_nothing_to_is_not_asked_about(
    final: bool,
    amended: PricedRows,
    stored: PricedRows | str,
    more: dict[str, Any],
    way: str,
) -> None:
    done = check(amended, stored, final=final, **more)

    assert (done.charges, done.fails, done.problem) == ([], [], None)
    assert done.ways == (way,)
    assert done.way(None) == way


BOTH = ("change", "keep")
PREMIUM = [moved("full_term_premium", 500.0, 600.0)]


@pytest.mark.parametrize(
    ("amended", "stored", "more", "charges", "fails", "bound", "final"),
    [
        (priced(600.0), priced(), {}, PREMIUM, [], BOTH, BOTH),
        (priced(600.0), priced(550.0), {}, PREMIUM, [], BOTH, BOTH),
        (priced(600.0), NO_STATE, {}, PREMIUM, [], BOTH, BOTH),
        (priced(fee=40.0), priced(), {}, [moved("fee", 0.0, 40.0)], [], BOTH, BOTH),
        # With another row, the price is not of the rows it was made on.
        (priced(600.0), priced(600.0), {"keeps": False}, PREMIUM, [], ("change",), ("change",)),
        (
            priced(600.0),
            priced(),
            {"dropped": [FIRE]},
            PREMIUM,
            [GONE],
            ("keep",),
            ("keep",),
        ),
        # What fails with a new price is told of whether or not the changes break it, and a
        # final quote is given none that fails.
        (
            priced(600.0, "2"),
            priced(500.0, "2"),
            {},
            PREMIUM,
            [unplaced("2")],
            BOTH,
            ("keep",),
        ),
        (priced(600.0, "2"), priced(), {}, PREMIUM, [unplaced("2")], BOTH, None),
        (priced(500.0, "2"), priced(), {}, [], [unplaced("2")], ("change",), None),
        (priced(500.0, "2"), NO_STATE, {}, [], [unplaced("2")], ("change",), None),
        (priced(600.0, "2"), priced(600.0), {}, [], [unplaced("2")], ("keep",), None),
        # Of the rows failing, those the changes break.
        (priced(500.0, "2", "4"), priced(500.0, "2"), {}, [], [unplaced("4")], ("keep",), None),
        (
            priced(500.0, "2"),
            priced(500.0, "2"),
            {"keeps": False},
            [],
            [unplaced("2")],
            ("change",),
            None,
        ),
        # Nothing to charge.
        (
            priced(None, "2"),
            priced(),
            {},
            [moved("full_term_premium", 500.0, None)],
            [unplaced("2")],
            ("keep",),
            None,
        ),
        (priced(None, "2"), priced(), {"keeps": False}, [], [unplaced("2")], None, None),
        (priced(600.0), priced(), {"keeps": False, "dropped": [FIRE]}, [], [GONE], None, None),
    ],
    ids=[
        "a dearer premium",
        "a dearer premium on dearer rates",
        "a dearer premium, stored without a price",
        "a fee",
        "a dearer premium with a priced row changed",
        "a dearer premium with a row no longer allowed",
        "a dearer premium, failing already",
        "a dearer premium that fails",
        "a check broken",
        "a check broken, stored without a price",
        "a check broken on dearer rates",
        "a check broken in another row",
        "failing already with a priced row changed",
        "no premium",
        "no premium with a priced row changed",
        "a priced row changed with a row no longer allowed",
    ],
)
def test_what_the_changes_do_is_asked_about_or_refused(
    amended: PricedRows,
    stored: PricedRows | str,
    more: dict[str, Any],
    charges: list[dict[str, Any]],
    fails: list[str],
    bound: tuple[str, ...] | None,
    final: tuple[str, ...] | None,
) -> None:
    for stage, ways in (("bound", bound), ("final", final)):
        if ways is None:
            why = f"M-1/1 is {stage}, and with these changes would not pass: {'; '.join(fails)}."
            reopen = " Reopen it to make them." if stage == "final" else ""
            with pytest.raises(QuoteLockedError, match=f"^{re.escape(why + reopen)}$"):
                check(amended, stored, final=stage == "final", **more)
            continue
        asked = check(amended, stored, final=stage == "final", **more)
        assert (asked.charges, asked.fails, asked.problem) == (charges, fails, None)
        assert asked.ways == ways
        assert asked.way(None) is None


def test_a_bound_quote_with_no_price_keeps_the_one_it_has_and_a_final_one_is_refused() -> None:
    for stored in (priced(), NO_STATE):
        asked = check(NO_STATE, stored)
        assert (asked.problem, asked.ways, asked.way(None)) == (NO_STATE, ("keep",), None)
        for over in ({"final": True}, {"keeps": False}):
            why = f"M-1/1 could not be priced with these changes: {NO_STATE}"
            with pytest.raises(QuoteLockedError, match=re.escape(why)):
                check(NO_STATE, stored, **over)


def test_an_answer_is_of_what_was_asked_and_a_way_it_offers() -> None:
    def answer(asked: AmendmentCheck, way: Any = "change") -> AmendmentAnswer:
        return AmendmentAnswer(asked.confirm, way, "Agreed with the broker")

    asked = check(priced(600.0), priced())
    assert [asked.way(answer(asked, way)) for way in BOTH] == list(BOTH)
    again = check(priced(600.0), priced())
    assert again.way(answer(asked)) == "change"
    # Of another premium, another check that fails, or other changes, it is asked again.
    others = [
        check(priced(610.0), priced()),
        check(priced(600.0, "2"), priced()),
        check(priced(600.0), priced(), after=13),
        check(priced(600.0), priced(), dropped=[FIRE]),
        check(NO_STATE, priced()),
    ]
    assert [other.way(answer(asked)) for other in others] == [None] * len(others)
    kept = check(priced(600.0), priced(), dropped=[FIRE])
    assert (kept.way(answer(kept)), kept.way(answer(kept, "keep"))) == (None, "keep")
    # What moves nothing is made with nothing asked, but never on an answer to something else:
    # someone agreed to change the premium, or to keep it, and not to this.
    for now in (check(priced(), priced()), check(priced(600.0), priced(600.0))):
        assert now.way(None) == now.ways[0]
        assert [now.way(answer(asked, way)) for way in BOTH] == [None, None]
        assert now.way(answer(now, now.ways[0])) == now.ways[0]
    # Why there is no price can be said another way each time it is asked.
    unpriced = check("Incident 1", priced())
    assert check("Incident 2", priced()).way(answer(unpriced, "keep")) == "keep"
