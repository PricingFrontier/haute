"""What an entry of the quotes charges: the sums (specs/workbench).

A new quote or a renewal charges the premium and the fee it is priced at. An MTA charges the
difference between the version it changes and itself, each priced for the full term, for the days
left, and its own fee whole. A cancellation refunds of each premium the term was charged the
share of its own days that is still unused, and the fees where they are refunded, and charges its
own fee beside them. What is typed over the premium worked out is charged in its place. A charge
is signed: a refund is a negative one.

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
class OldPremium:
    """What the version an MTA changes prices at for the full term, on the MTA's rates, or why it
    could not be priced, in words."""

    amount: float | None = None
    failed: str | None = None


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
    new: float | None,
    old: OldPremium,
    dates: Dates | str,
    places: int,
    *,
    fee: float | None = None,
    override: float | None = None,
) -> Charges:
    """What an MTA charges: the difference between the *new* premium for the full term and the
    *old* one's, for the days left, or *override* typed over it, and the *fee* typed on it.
    *dates* are the days it is worked out by, or why there are none, in words: a date is missing,
    or is one the change cannot take effect on."""
    worked, why = _difference(new, old, dates, places)
    own = _finite(fee) or 0.0
    return Charges(
        Line(worked, why, worked if override is None else override), Line(own, None, own), places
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


def _difference(
    new: float | None, old: OldPremium, dates: Dates | str, places: int
) -> tuple[float | None, str | None]:
    """The difference an MTA makes for the days left, or why it cannot be worked out."""
    after, before = _finite(new), _finite(old.amount)
    if after is None:
        return None, _UNPRICED
    if isinstance(dates, str):
        return None, dates
    if before is None:
        return None, old.failed or "the pipeline gave the old details no value for it"
    left = Fraction(dates.left, dates.period.days)
    return _rounded((_exact(after) - _exact(before)) * left, places), None


def _unused(effective: date, dates: Dates) -> Fraction:
    """The share of a premium charged from *effective* that is unused when a change of *dates*
    takes effect: the days left then over the days left on *effective*, never more than 1. A
    charge dated on the expiry date while that day was covered has none left once it is not, and
    a change before it leaves all of it unused."""
    return min(Fraction(1), Fraction(dates.left, max(1, dates.period.left(effective))))
