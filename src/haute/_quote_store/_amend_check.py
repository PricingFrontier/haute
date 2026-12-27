"""What an amendment does to its quote's price, and what is asked before it is made
(specs/workbench, Amend).

The app prices the quote's details on the release running, as they would be amended and as they
are stored, so what the changes do is told from what only the rates have done since.
:func:`checked` compares both with what the quote charges and answers the ways the amendment can
be made. Changes that move neither the premium nor the fee, and break no check, are made at once;
any others are asked about first, and their answer names what was asked
(:attr:`AmendmentCheck.confirm`), so nothing is made of a price nobody was shown.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal

from haute._cache import canonical_json
from haute._quote_store._amend import Amended, Change
from haute._quote_store._rows import Rows
from haute._quote_store._store import QuoteLockedError
from haute._workbench_checks import Check, check_text
from haute._workbench_form import FormSpec
from haute._workbench_transaction import (
    FEE,
    FEE_CHARGED,
    FULL_TERM_PREMIUM,
    PREMIUM_CHARGED,
    TOTAL_CHARGED,
    TRANSACTION_NAME,
)

#: How an amendment is made: ``change``, the quote given its new price whole, as a save gives it
#: one; or ``keep``, the price it has left whole.
AmendmentWay = Literal["change", "keep"]

#: What a quote charges, each amount by the column that says it and the one that holds it as
#: Haute rounded it, which is what is compared: money, never the last bits of a number.
_AMOUNTS = ((FULL_TERM_PREMIUM, PREMIUM_CHARGED), (FEE, FEE_CHARGED))


@dataclass(frozen=True, slots=True)
class PricedRows:
    """A quote's *rows* by table, with a price, and each check of the form they *fail*."""

    rows: Mapping[str, Rows]
    failed: Sequence[Check]

    @property
    def charged(self) -> Mapping[str, Any]:
        """The row that holds what the quote charges, one SQL brought in without it empty."""
        return next(iter(self.rows[TRANSACTION_NAME]), {})


@dataclass(frozen=True, slots=True)
class AmendmentAnswer:
    """What was answered to a check's question: the check's ``confirm``, as *asked*, the *way*
    chosen of its ways and the *reason*."""

    asked: str
    way: AmendmentWay
    reason: str


@dataclass(frozen=True, slots=True)
class AmendmentCheck:
    """What an amendment does to what its quote charges: the premium and the fee it moves
    (*charges*, each a change), what *fails* with it, as a check says it, and the *problem* that
    left it without a price. *ways* are how it can be made, and *confirm* names what is asked, for
    the answer to send back."""

    charges: list[Change]
    fails: list[str]
    problem: str | None
    ways: tuple[AmendmentWay, ...]
    confirm: str

    def way(self, answer: AmendmentAnswer | None) -> AmendmentWay | None:
        """How the amendment is made: its one way where there is nothing to ask and nothing was
        answered, else as *answer* chose; None while what is asked is not answered, or what was
        answered is no longer it, though it would now be made with nothing asked: it was agreed
        to for what it did then."""
        if answer is None:
            asks = self.charges or self.fails or self.problem is not None
            return None if asks else self.ways[0]
        return answer.way if answer.asked == self.confirm and answer.way in self.ways else None


def checked(
    form: FormSpec,
    label: str,
    final: bool,
    work: Amended,
    dropped: Sequence[str],
    held: PricedRows,
    amended: PricedRows | str,
    stored: PricedRows | str,
) -> AmendmentCheck:
    """What the amendment *work* does to the price of the quote *label*, *final* or else bound,
    which it *held*: *amended* and *stored* are its details priced as they would be and as they
    are, or why each has no price. Refused when there is no way to make it. A new price needs a
    premium, and every row the quote holds to be on the sheets, none *dropped*, as it would be of
    those alone; keeping the one it has needs its priced rows as they were. A final quote stays fit
    to bind, as nothing checks it again before it is: its new price passes every check, or, its
    price kept, the changes break none."""
    if isinstance(amended, str):
        if final or not work.keeps:
            raise QuoteLockedError(f"{label} could not be priced with these changes: {amended}")
        return _check(work, [], [], amended, ["keep"])
    moved = _moved(held, amended)
    broken = _broken(held if isinstance(stored, str) else stored, amended)
    priced = not dropped and amended.charged[TOTAL_CHARGED] is not None
    ways: list[AmendmentWay] = []
    if work.keeps and (not moved or not isinstance(stored, str) and not _moved(stored, amended)):
        # The changes move nothing: where the price has moved, only the rates have. So the
        # quote is given that price again, whole, unless it would come to something else or fail
        # what the changes do not break, and all there is to ask about is what they do.
        fails = [check_text(form, check) for check in broken]
        if not (final and broken):
            again = priced and not moved and broken == list(amended.failed)
            ways.append("change" if again else "keep")
        moved = []
    else:
        fails = [check_text(form, check) for check in amended.failed]
        fails += [f"{row} is no longer on the form" for row in dropped]
        if priced and not (final and fails):
            ways.append("change")
        if work.keeps and not (final and broken):
            ways.append("keep")
    if not ways:
        stands = f"{label} is {'final' if final else 'bound'}, and with these changes would"
        instead = " Reopen it to make them." if final else ""
        raise QuoteLockedError(f"{stands} not pass: {'; '.join(fails)}.{instead}")
    return _check(work, moved, fails, None, ways)


def _check(
    work: Amended,
    charges: list[Change],
    fails: list[str],
    problem: str | None,
    ways: Sequence[AmendmentWay],
) -> AmendmentCheck:
    # Why there is no price is said anew each time, as an incident's name is.
    asked = canonical_json([work.changes, charges, fails, problem is None, *ways])
    confirm = hashlib.sha256(asked.encode("utf-8")).hexdigest()
    return AmendmentCheck(charges, fails, problem, tuple(ways), confirm)


def _broken(before: PricedRows, after: PricedRows) -> list[Check]:
    """Each check *after* fails that *before* does not, of the rows that fail it there alone."""
    already = {(each.kind, each.table, each.column): each.rows for each in before.failed}
    broken = []
    for check in after.failed:
        rows = already.get((check.kind, check.table, check.column))
        fresh = check.rows if rows is None else tuple(r for r in check.rows if r not in rows)
        if rows is None or fresh:
            broken.append(replace(check, rows=fresh))
    return broken


def _moved(before: PricedRows, after: PricedRows) -> list[Change]:
    """The premium and the fee that differ between *before* and *after*, each a change of the
    column that says it."""
    return [
        {
            "table": TRANSACTION_NAME,
            "row": None,
            "column": name,
            "before": before.charged.get(charged),
            "after": after.charged[charged],
        }
        for name, charged in _AMOUNTS
        if before.charged.get(charged) != after.charged[charged]
    ]
