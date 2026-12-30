"""What an entry of the quotes charges: the sums (specs/workbench).

A new quote or a renewal charges the premium and the fee it is priced at. An MTA charges the
difference between the version it changes and itself, each priced for the full term, for the days
left, and its own fee whole; one dated before MTAs already made charges too what it moves the
charge of each of those by, so that a term costs the same in whatever order they are made. A
cancellation refunds of each premium the term was charged the share of its own days that is still
unused, and the fees where they are refunded, and charges its own fee beside them. What is typed
over the premium worked out is charged in its place. A charge is signed: a refund is a negative
one.

Every amount here is already rounded, as it entered ``transaction_details``
(:func:`rounded_amount`); a sum is made on exact fractions of the numbers as they are written,
never on binary floats, and rounded once, half away from zero. Nothing here prices anything or
reads a store: whoever prices a change gives it the amounts, and this module is the only one
that adds them up.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from fractions import Fraction

from haute._workbench_form import FormSpec
from haute._workbench_transaction import AMOUNT_DECIMALS, FULL_TERM_PREMIUM, TRANSACTION_NAME


def rounded_amount(value: float, places: int) -> float:
    """*value* rounded to *places* decimal places, half away from zero, by the number it is
    written as: 1.005 to two is 1.01. One that is not finite is itself, no amount either way."""
    if not math.isfinite(value):
        return value
    return _rounded(_exact(value), places)


def _exact(value: float) -> Fraction:
    return Fraction(repr(value))


def _rounded(value: Fraction, places: int) -> float:
    scale = 10**places
    whole = math.floor(abs(value) * scale + Fraction(1, 2))
    return float(Fraction(whole if value >= 0 else -whole, scale))


def _written_places(amount: float | None) -> int:
    """The decimal places *amount* is written to: none for 12000.0, or for None."""
    if amount is None:
        return 0
    return max(0, -int(Decimal(repr(amount)).normalize().as_tuple().exponent))


def summed(amounts: Iterable[float | None]) -> float:
    """What *amounts* come to, exactly; one that is None is none."""
    return float(sum((_exact(amount) for amount in amounts if amount), Fraction()))


def amount_places(form: FormSpec) -> int:
    """The decimal places of every amount in *form*'s ``transaction_details``."""
    table = next(table for table in form.data_schema.tables if table.name == TRANSACTION_NAME)
    premium = next(column for column in table.outputs if column.name == FULL_TERM_PREMIUM)
    return AMOUNT_DECIMALS if premium.decimal_places is None else premium.decimal_places


@dataclass(frozen=True, slots=True)
class Amounts:
    """A premium and a fee, each None where it is empty or not known."""

    premium: float | None = None
    fee: float | None = None


def refund_places(places: int, term: Iterable[Amounts]) -> int:
    """The decimal places a cancellation of what the *term* was charged is made to: *places*, or
    as many as any of it was charged to where the project showed more then, so that what was
    charged is what goes back."""
    charges = [amount for charged in term for amount in (charged.premium, charged.fee)]
    return max([places, *map(_written_places, charges)])


@dataclass(frozen=True, slots=True)
class Period:
    """The days a policy covers, the first and the last both counted."""

    inception: date
    #: The last day covered, which is not always the expiry date
    #: (:meth:`haute._workbench_form.FormSpec.last_day`).
    last: date

    @property
    def days(self) -> int:
        return self.left(self.inception)

    def left(self, day: date) -> int:
        """The days covered from *day* on."""
        return (self.last - day).days + 1


@dataclass(frozen=True, slots=True)
class Dates:
    """The days a change is worked out by: its policy's *period* and the day in it that the
    change takes effect."""

    period: Period
    effective: date

    @property
    def left(self) -> int:
        """The days left when the change takes effect."""
        return self.period.left(self.effective)


@dataclass(frozen=True, slots=True)
class FullTerm:
    """What a version of a policy prices at for the full term, or why it could not be priced, in
    words."""

    amount: float | None = None
    failed: str | None = None


@dataclass(frozen=True, slots=True)
class Change:
    """What an MTA changes: the policy before it and after it, each priced on the MTA's rates."""

    before: FullTerm
    after: FullTerm

    @property
    def known(self) -> bool:
        """Whether both have a price, so what it charges can be worked out."""
        return _finite(self.before.amount) is not None and _finite(self.after.amount) is not None


@dataclass(frozen=True, slots=True)
class LaterMta:
    """An MTA already made that takes effect after the one being charged."""

    option: int
    #: It as a message names it, "ABC-1/2".
    label: str
    effective: date
    #: What it changes without the one being charged, and with that made before it.
    without: Change
    beside: Change


@dataclass(frozen=True, slots=True)
class TermCharge:
    """What one bound or actioned entry of the term charged."""

    #: The entry as a message names it, "ABC-1/1".
    label: str
    #: The day it took effect: the inception on a new quote or a renewal.
    effective: date
    #: What it charged; None where its amounts do not count.
    charged: Amounts | None


@dataclass(frozen=True, slots=True)
class Line:
    """What an entry charges of the premium, or of its fee."""

    #: What Haute works out, a cancellation's what it refunds of the term's; and why it cannot.
    #: Exactly one of the two is None.
    worked_out: float | None
    why: str | None
    #: What the entry charges: what was worked out, or typed over it, and a cancellation's own
    #: fee beside what it refunds. None while that is not known.
    charged: float | None


@dataclass(frozen=True, slots=True)
class Charges:
    """What an entry charges."""

    premium: Line
    fee: Line
    places: int
    #: What the premium of an MTA dated before others is worked out from: what it charges by
    #: itself, then what it moves each of theirs by. None on any other, nor where it is not known.
    parts: tuple[float, ...] = ()

    @property
    def total(self) -> float | None:
        """What it charges in all; None while either is not known, and then the entry's amounts
        do not count."""
        premium, fee = self.premium.charged, self.fee.charged
        if premium is None or fee is None:
            return None
        return _rounded(_exact(premium) + _exact(fee), self.places)


def quote_charges(priced: Amounts, places: int) -> Charges:
    """What a new quote or a renewal *priced* so charges: the amounts themselves."""
    return Charges(_filled(priced.premium), _filled(priced.fee), places)


def mta_charges(
    change: Change,
    dates: Dates | str,
    places: int,
    *,
    later: Sequence[LaterMta] = (),
    fee: float | None = None,
    override: float | None = None,
) -> Charges:
    """What an MTA charges: the difference its *change* makes to the premium for the full term, for
    the days left, and what it moves the charge of each *later* one by, or *override* typed over
    both; and the *fee* typed on it. *dates* are the days it is worked out by, or why there are
    none, in words: a date is missing, or is one the change cannot take effect on."""
    worked = [_difference(change, dates, places)]
    if isinstance(dates, Dates):
        worked += [_moved(each, dates.period, places) for each in later]
    why = next((said for _, said in worked if said is not None), None)
    parts = tuple(part for part, _ in worked if part is not None)
    premium = summed(parts) if why is None else None
    own = _finite(fee) or 0.0
    return Charges(
        Line(premium, why, premium if override is None else override),
        Line(own, None, own),
        places,
        parts=parts if later and why is None else (),
    )


def cancellation_charges(
    term: Sequence[TermCharge],
    dates: Dates | str,
    places: int,
    *,
    fee: float | None = None,
    refund_fees: bool = False,
    override: float | None = None,
) -> Charges:
    """What a cancellation charges: the unused share of each premium the *term* was charged, given
    back, or *override* typed over it; all of the term's fees given back where *refund_fees*
    says; and the *fee* typed on it. *dates* are as an MTA's are (:func:`mta_charges`). It is
    worked out to *places*, or to as many as the term was charged to (:func:`refund_places`)."""
    unknown = next((entry.label for entry in term if entry.charged is None), None)
    why = None if unknown is None else f"{unknown} holds no amounts"
    held = [(entry.effective, entry.charged) for entry in term if entry.charged is not None]
    places = refund_places(places, (charged for _, charged in held))
    premium: float | None = None
    if why is None and not isinstance(dates, str):
        refund = sum(
            (_exact(charged.premium or 0.0) * _unused(day, dates) for day, charged in held),
            Fraction(),
        )
        premium = _rounded(-refund, places)
    said = why or (dates if isinstance(dates, str) else None)
    fees: float | None = 0.0
    if refund_fees:
        fees = None if why else _rounded(_exact(-summed(c.fee for _, c in held)), places)
    own = _finite(fee) or 0.0
    return Charges(
        Line(premium, said, premium if override is None else override),
        Line(
            fees,
            why if fees is None else None,
            None if fees is None else _rounded(_exact(fees) + _exact(own), places),
        ),
        places,
    )


_UNPRICED = "the pipeline gave it no value"


def _finite(amount: float | None) -> float | None:
    return amount if amount is not None and math.isfinite(amount) else None


def _filled(amount: float | None) -> Line:
    """An *amount* the pipeline fills, which is what the entry charges."""
    held = _finite(amount)
    return Line(held, _UNPRICED if held is None else None, held)


def _difference(change: Change, dates: Dates | str, places: int) -> tuple[float | None, str | None]:
    """The difference a *change* makes for the days left, or why it cannot be worked out."""
    after, before = _finite(change.after.amount), _finite(change.before.amount)
    if after is None:
        return None, change.after.failed or _UNPRICED
    if isinstance(dates, str):
        return None, dates
    if before is None:
        return None, (change.before.failed or "the pipeline gave the old details no value for it")
    left = Fraction(dates.left, dates.period.days)
    return _rounded((_exact(after) - _exact(before)) * left, places), None


def _moved(later: LaterMta, period: Period, places: int) -> tuple[float | None, str | None]:
    """What an MTA made before it moves the charge of a *later* one by, or why that cannot be worked
    out."""
    charged: list[Fraction] = []
    for change in (later.beside, later.without):
        amount, why = _difference(change, Dates(period, later.effective), places)
        if amount is None:
            return None, f"{later.label}: {why}"
        charged.append(_exact(amount))
    return float(charged[0] - charged[1]), None


def _unused(effective: date, dates: Dates) -> Fraction:
    """The share of a premium charged from *effective* that is unused when a change of *dates*
    takes effect: the days left then over the days left on *effective*, never more than 1. A
    charge dated on the expiry date while that day was covered has none left once it is not, and
    a change before it leaves all of it unused."""
    return min(Fraction(1), Fraction(dates.left, max(1, dates.period.left(effective))))
