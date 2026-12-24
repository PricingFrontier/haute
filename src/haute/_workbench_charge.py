"""What an entry of the quotes charges: the sums (specs/workbench).

A new quote or a renewal charges what it is priced at. An MTA charges the difference between
the version it changes and itself, each priced for the full term, for the days left, and its
own fees whole. A cancellation refunds of each of the term's charges the share of its own days
that is still unused, and the fees where they are refunded. What is typed over any of them is
what it charges. A charge is signed: a refund is a negative one.

Every amount here is already rounded, as it entered ``transaction_details``
(:func:`rounded_amount`); a sum is made on exact fractions of the numbers as they are written,
never on binary floats, and rounded once, half away from zero. Nothing here prices anything or
reads a store: whoever prices a change gives it the amounts, and this module is the only one
that adds them up.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from fractions import Fraction

from haute._workbench_amounts import (
    AMOUNT_DECIMALS,
    PREMIUM,
    TRANSACTION_NAME,
    Charge,
    TransactionType,
)
from haute._workbench_form import FormSpec

#: An amount by its field's name; None, or no name, for one left empty.
Amounts = Mapping[str, float | None]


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


@dataclass(frozen=True, slots=True)
class AmountField:
    """A field of ``transaction_details`` as a sum needs it."""

    name: str
    charge: Charge
    #: Whether the pipeline prices it, which must have given it a value, rather than the
    #: underwriter, whose empty box is 0.
    output: bool


def amount_fields(form: FormSpec) -> tuple[list[AmountField], int]:
    """The fields of *form*'s ``transaction_details`` in its order, and the decimal places of
    every amount in it."""
    table = next(table for table in form.data_schema.tables if table.name == TRANSACTION_NAME)
    fields = [
        AmountField(name, column.charge, table.is_output(name))
        for name, column in table.amounts.items()
        if column.charge is not None
    ]
    places = table.amounts[PREMIUM].decimal_places
    return fields, AMOUNT_DECIMALS if places is None else places


@dataclass(frozen=True, slots=True)
class Period:
    """The days a policy runs, the first and the last both counted."""

    inception: date
    expiry: date

    @property
    def days(self) -> int:
        return self.left(self.inception)

    def left(self, day: date) -> int:
        """The days from *day* to the expiry."""
        return (self.expiry - day).days + 1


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
class TermCharge:
    """What one bound or actioned entry of the term charged."""

    #: The entry as a message names it, "ABC-1/1".
    label: str
    #: The day it took effect: the inception on a new quote or a renewal.
    effective: date
    #: The names of the fields its total was made of, those that counted in the total and
    #: charged other than 0; None where its amounts do not count.
    counted: tuple[str, ...] | None
    #: What it charged for each field, by the field's name.
    amounts: Amounts = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Change:
    """An MTA or a cancellation, as its sums need it."""

    kind: TransactionType
    #: The days it is worked out by, or why there are none, in words: a date is missing, or is
    #: one the change cannot take effect on.
    dates: Dates | str
    #: What each bound and actioned entry of the term charged, to the version being changed.
    term: Sequence[TermCharge] = ()
    #: What the version being changed prices at for the full term, on the change's rates: an
    #: MTA's alone.
    old: Amounts = field(default_factory=dict)
    #: Why that version could not be priced, in words; None where it was.
    old_failed: str | None = None
    #: Whether a cancellation refunds the fees.
    refund_fees: bool = False


@dataclass(frozen=True, slots=True)
class Line:
    """What an entry charges for one field."""

    name: str
    #: What Haute works out, and why it cannot; exactly one of them is None.
    worked_out: float | None
    why: str | None
    #: What is typed over it, None for nothing.
    override: float | None
    in_total: bool

    @property
    def charged(self) -> float | None:
        """What the entry charges for the field; None while it is neither worked out nor typed."""
        return self.worked_out if self.override is None else self.override


@dataclass(frozen=True, slots=True)
class Charges:
    """What an entry charges: a line for each field, in the table's order."""

    lines: tuple[Line, ...]
    places: int

    @property
    def total(self) -> float | None:
        """The sum of what the fields in the total charge; None while any of them has none."""
        charged = [line.charged for line in self.lines if line.in_total]
        if any(amount is None for amount in charged):
            return None
        return _rounded(
            sum((_exact(amount) for amount in charged if amount), Fraction()), self.places
        )

    @property
    def complete(self) -> bool:
        """Whether every field has what it charges, those outside the total among them. Only
        then do the entry's amounts count, so a field one that counts holds nothing for was
        added since."""
        return all(line.charged is not None for line in self.lines)

    @property
    def counted(self) -> tuple[str, ...]:
        """The names of the fields the total is made of: those in it that charge other than 0,
        in the order of their names."""
        return tuple(sorted(line.name for line in self.lines if line.in_total and line.charged))


def charges(
    fields: Sequence[AmountField],
    places: int,
    amounts: Amounts,
    *,
    change: Change | None = None,
    overrides: Amounts | None = None,
) -> Charges:
    """What an entry of *amounts*, those priced for it and those typed on it, charges for each
    of *fields*: a new quote or a renewal, or *change*, with *overrides* typed over what is
    worked out."""
    over = overrides or {}
    unusable = _unusable(fields, change)
    lines = []
    for each in fields:
        worked: float | None
        why: str | None
        if change is None:
            worked, why = _own(each, amounts, "new")
        elif change.kind == "mta":
            worked, why = _changed(each, amounts, change, places)
        else:
            worked, why = _refunded(each, amounts, change, unusable, places)
        lines.append(Line(each.name, worked, why, over.get(each.name), each.charge.in_total))
    return Charges(tuple(lines), places)


_Worked = tuple[float | None, str | None]


def _held(amounts: Amounts, name: str) -> float | None:
    """The amount *amounts* hold for a field; None for one left empty or that is no number."""
    amount = amounts.get(name)
    return amount if amount is not None and math.isfinite(amount) else None


def _own(each: AmountField, amounts: Amounts, kind: TransactionType) -> _Worked:
    """What an entry of *kind* charges for a field that is an amount of its own: the amount,
    0 on an entry it is not charged on or where the underwriter typed nothing."""
    amount = _held(amounts, each.name)
    if not each.charge.on_entry(kind):
        return 0.0, None
    if amount is None:
        return (None, "the pipeline gave it no value") if each.output else (0.0, None)
    return amount, None


def _changed(each: AmountField, amounts: Amounts, change: Change, places: int) -> _Worked:
    """What an MTA charges for a field: one over the term, the difference it makes for the days
    left; one charged once, its own."""
    if each.charge.charged == "once":
        return _own(each, amounts, "mta")
    new, old = _held(amounts, each.name), _held(change.old, each.name)
    if new is None:
        return None, "the pipeline gave it no value"
    if isinstance(change.dates, str):
        return None, change.dates
    if old is None:
        return None, change.old_failed or "the pipeline gave the old details no value for it"
    left = Fraction(change.dates.left, change.dates.period.days)
    return _rounded((_exact(new) - _exact(old)) * left, places), None


def _refunded(
    each: AmountField, amounts: Amounts, change: Change, unusable: str | None, places: int
) -> _Worked:
    """What a cancellation charges for a field: its own, for one charged on cancellations; else
    what goes back of the term's charges, the unused share of each for one over the term, and
    for one charged once all of them where the fees are refunded and none where they are not."""
    if each.charge.on_entry("cancellation"):
        return _own(each, amounts, "cancellation")
    if unusable is not None:
        return None, unusable
    once = each.charge.charged == "once"
    if once and not change.refund_fees:
        return 0.0, None
    if isinstance(change.dates, str):
        return None, change.dates
    dates = change.dates
    refund = sum(
        (
            _exact(charged) * (Fraction(1) if once else _unused(entry, dates))
            for entry in change.term
            if (charged := entry.amounts.get(each.name))
        ),
        Fraction(),
    )
    return _rounded(-refund, places), None


def _unused(entry: TermCharge, dates: Dates) -> Fraction:
    """The share of an *entry*'s charge over the term that is unused when a change of *dates*
    takes effect: the days left then over the days left when the entry took effect, never more
    than 1."""
    return min(Fraction(1), Fraction(dates.left, dates.period.left(entry.effective)))


def _unusable(fields: Sequence[AmountField], change: Change | None) -> str | None:
    """Why the term's charges cannot be refunded from, naming the first entry they are not to
    be: its amounts do not count, or its total was made of other fields than the settings now
    give, as one removed, renamed, or moved in or out of the total since leaves it; None when
    every entry's can."""
    if change is None or change.kind != "cancellation":
        return None
    counting = [
        each.name
        for each in fields
        if each.charge.in_total and not each.charge.on_entry("cancellation")
    ]
    for entry in change.term:
        if entry.counted is None:
            return f"{entry.label} holds no amounts, so type each refund"
        if {name for name in counting if entry.amounts.get(name)} != set(entry.counted):
            return (
                f"{entry.label} was charged on fields that have changed since, so type each refund"
            )
    return None
