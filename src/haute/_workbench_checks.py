"""The checks a quote must pass to be marked final (specs/workbench).

One check for each rule a schema column holds, in the schema's order: Required, on an input
or an output, that the column holds a value; a range, that a value held is within it; allowed
values, that a value held is one of them; and a validation, a True/false output the pipeline
fills, that it holds true. A check passes when a one-row table's one row passes it, or every
row of a many-row table does, a table without rows passing; a failing check of a many-row
table names its rows by their index. An empty value passes a range and allowed values, which
are Required's to ask for. A range is a number column's rule; where a form written by hand
gives one to a column of another type, text is read as the number it is, as the view reads
a typed cell, and a value that is no number is within no range. The rules of an input the
sheets hide for the quote's values are not checked: nobody could put it right. An output's
are always checked, as the pipeline fills it whatever the sheets show. The premium of
``transaction_details`` is Required on every entry the pipeline prices, and so is the fee on a new
quote, which the pipeline fills there though it is an input
(``haute._workbench_transaction.priced_on``), so an amount the pipeline failed to work out is
never taken for none. The fee's own rules are those of what is typed, on an MTA or a cancellation.

An MTA and a cancellation have checks of their own, made whatever the sheets hide: Required on
the effective date, an MTA's rates and a cancellation's reason; the period, that the effective
date is a day the policy covers, but on a cancellation from inception, which is dated by its
policy; charged, that Haute worked out the premium the entry charges, or the underwriter typed it,
and, on a cancellation, the fee; and Required on the reason once the premium is typed over. The
rules of an input such an entry takes from the version it changes (``locked_inputs``) are not
checked, as nobody can put it right there either, and none of a cancellation's outputs is, as no
pipeline runs on one.

The checks read the quote as the store holds it: each table's rows, its inputs and outputs
together, typed as their columns, but as its sheets show them (:func:`_on_sheets`): an MTA holds
what its policy was sold with, which a release since may show otherwise or not at all. What was
priced of a row it does not show at all is checked too, and nothing else of that row. The view
makes the same checks on what the sheets hold in ``frontend/src/utils/quoteChecks.ts``; both are
held to the cases in ``frontend/src/utils/__tests__/fixtures/quoteChecks.json``.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from haute._typed_numbers import read_typed_number, read_typed_whole
from haute._workbench_form import (
    POLICY_DATES,
    TRANSACTION_TYPE,
    FormSpec,
    SchemaColumn,
    SchemaTable,
    TransactionType,
    column_label,
    entry_details,
    entry_type,
    from_inception,
    kept_whole,
    locked_inputs,
)
from haute._workbench_tables import allowed_values, holds_output, holds_typed, index_values
from haute._workbench_transaction import (
    FEE_CHARGED,
    FULL_TERM_PREMIUM,
    OVERRIDE_REASON,
    PREMIUM_CHARGED,
    PREMIUM_OVERRIDE,
    REFUND_FEES,
    TRANSACTION_NAME,
    priced_on,
)

#: Which of a column's rules a check is of, the period a change's effective date is in, or that
#: a change has what it charges for a field.
CheckKind = Literal["required", "range", "allowed", "validation", "period", "charged"]
#: The checks an entry has of its own by what it is, each column of ``transaction_details`` with its
#: checks, which come before those of the column's rules.
CHANGE_CHECKS: Mapping[TransactionType, Mapping[str, tuple[CheckKind, ...]]] = {
    "quote": {},
    "mta": {
        "effective_date": ("required", "period"),
        "rates_basis": ("required",),
        PREMIUM_CHARGED: ("charged",),
    },
    "cancellation": {
        "effective_date": ("required", "period"),
        "cancellation_reason": ("required",),
        PREMIUM_CHARGED: ("charged",),
        FEE_CHARGED: ("charged",),
    },
}


@dataclass(frozen=True, slots=True)
class Check:
    """One rule of one column, and whether the quote passes it."""

    kind: CheckKind
    table: str
    column: str
    passed: bool
    #: The rows of a many-row table failing it, each by its index's value as text, in the
    #: rows' order; none for a one-row table, whose one row is the check's.
    rows: tuple[str, ...] = ()
    #: A period's first and last day, as ISO text, each None where there is none to hold the
    #: date to; None for any other check.
    period: tuple[str | None, str | None] | None = None


def _blank(value: Any) -> bool:
    """Whether *value* is no value: null, or text of spaces alone. Zero and false are values."""
    return value is None or (isinstance(value, str) and not value.strip())


def _kinds(column: SchemaColumn, *, hidden: bool = False, priced: bool = False) -> list[CheckKind]:
    """The checks *column* gives, in their order: none of an index, which is always filled,
    and none of the rules of an input the sheets hide. One *priced* is an amount the pipeline
    fills on the entry, which is Required whatever hides it."""
    if column.index is not None:
        return []
    kinds: list[CheckKind] = []
    if priced or (column.required and not hidden):
        kinds.append("required")
    if not hidden:
        if column.min is not None or column.max is not None:
            kinds.append("range")
        if column.options:
            kinds.append("allowed")
    if column.validation:
        kinds.append("validation")
    return kinds


def broken_rules(column: SchemaColumn, value: Any) -> list[CheckKind]:
    """The rules of its own an input *column* holds that *value* breaks, in their order."""
    rules = (kind for kind in _kinds(column) if kind != "validation")
    return [kind for kind in rules if not _passes(kind, column, value)]


def _passes(kind: CheckKind, column: SchemaColumn, value: Any) -> bool:
    if kind == "required":
        return not _blank(value)
    if kind == "validation":
        return value is True
    if _blank(value):
        return True
    if kind == "allowed":
        return value in allowed_values(column)
    number = _ranged(value)
    if number is None:
        return False
    return (column.min is None or number >= column.min) and (
        column.max is None or number <= column.max
    )


def _ranged(value: Any) -> int | float | None:
    """*value* as a range compares it. A range is a number column's, and the store holds
    nothing but numbers in one; a form written by hand can give one to a column of another
    type, where text is the number it reads as (``haute._typed_numbers``), as the view reads
    a typed cell, and any other value, a date or text that reads as no number, is None: it
    is within no range."""
    if isinstance(value, str):
        number = read_typed_number(value)
        return read_typed_whole(value) if number is None else number
    return value if isinstance(value, int | float) else None


def _iso(value: Any) -> str | None:
    """A date as its ISO text, which sorts as the day it is; None for no value."""
    if _blank(value):
        return None
    return value.isoformat() if isinstance(value, date) else str(value)


def quote_checks(
    form: FormSpec,
    rows: Mapping[str, Sequence[Mapping[str, Any]]],
    hidden: Collection[tuple[str, str]] = frozenset(),
    left_out: Collection[tuple[str, str]] = frozenset(),
) -> list[Check]:
    """Every check of *form* on a quote's *rows* as the store holds them, by table name,
    passed or not; *hidden* are the input columns the sheets hide for the quote's values, and
    *left_out* those of them it leaves out (``haute._workbench_visibility.visibility``), each a
    table's name and a column's."""
    details = entry_details(rows)
    entry = entry_type(details.get(TRANSACTION_TYPE)) or "quote"
    locked = locked_inputs(form.data_schema, entry)
    inception, expiry = (_iso(details.get(name)) for name in POLICY_DATES)
    last = None if expiry is None else form.last_day(date.fromisoformat(expiry)).isoformat()
    period = (inception, last)
    checks: list[Check] = []
    for table in form.data_schema.tables:
        shown, answered = _on_sheets(table, rows.get(table.name, []), left_out)
        if table.rows == "one":
            # It is one row whether or not the store holds it yet.
            shown = answered = shown[:1] or [{}]
        # A many-row table's rows are named by its index; a one-row table has none.
        index = table.index
        own: Mapping[str, tuple[CheckKind, ...]] = {}
        unpriced = table.name == TRANSACTION_NAME and _blank(shown[0].get(FULL_TERM_PREMIUM))
        if table.name == TRANSACTION_NAME and entry != "quote":
            own = CHANGE_CHECKS[entry]
            if from_inception(details):
                # Dated the day its policy begins, whatever days that covers.
                own = {**own, "effective_date": ("required",)}
            if shown[0].get(PREMIUM_OVERRIDE) is not None:
                own = {**own, OVERRIDE_REASON: ("required",)}
        for column in table.columns:
            is_input = not table.is_output(column.name)
            if entry == "cancellation" and not is_input:
                continue
            for kind in own.get(column.name, ()):
                value = shown[0].get(column.name)
                if kind == "charged" and entry == "mta" and _blank(value) and unpriced:
                    # Not worked out for want of the premium, which is asked for below.
                    continue
                within = period if kind == "period" else None
                passed = in_period(_iso(value), period) if within else not _blank(value)
                checks.append(Check(kind, table.name, column.name, passed, period=within))
            named = (table.name, column.name)
            off = is_input and (named in hidden or named in locked)
            priced = table.name == TRANSACTION_NAME and column.name in priced_on(entry)
            tested = shown if is_input else answered
            for kind in _kinds(column, hidden=off, priced=priced):
                failing = [row for row in tested if not _passes(kind, column, row.get(column.name))]
                checks.append(
                    Check(
                        kind=kind,
                        table=table.name,
                        column=column.name,
                        passed=not failing,
                        rows=()
                        if index is None
                        else tuple(str(row.get(index.name)) for row in failing),
                    )
                )
    return checks


def _on_sheets(
    table: SchemaTable,
    rows: Sequence[Mapping[str, Any]],
    left_out: Collection[tuple[str, str]],
) -> tuple[list[Mapping[str, Any]], list[Mapping[str, Any]]]:
    """A quote's *rows* of *table* as its sheets show them, which leave out *left_out*, but for
    Haute's own: with one for each value its index allows, blank where the quote holds none, in the
    values' order. A box not ticked is unticked, which is a value, in a row with something typed,
    and holds nothing in any other; and one of a numbered table with nothing typed is no row, but
    for what it holds in the store's columns outside the form. Beside them, those what was priced
    is checked on: the same, and any other row priced, as one of the policy an MTA changes is
    whatever its sheets show of it."""
    held, index = list(rows), table.index
    if not table.has_inputs:
        return held, held
    if index is not None:
        by_value = {row.get(index.name): row for row in held}
        values = index_values(index)
        given = [by_value.get(value, {index.name: value}) for value in values]
        held = [*given, *(row for row in held if row.get(index.name) not in values)]
    numbered = index is not None and index.index == "numbered"
    of_form = {column.name for column in table.columns}
    typing = [
        column.name
        for column in table.own_inputs
        if column.index != "numbered"
        and (kept_whole(table.name, column.name) or (table.name, column.name) not in left_out)
    ]
    boxes = [column.name for column in table.own_inputs if column.type == "bool"]
    shown: list[Mapping[str, Any]] = []
    answered: list[Mapping[str, Any]] = []
    for row in held:
        typed = any(holds_typed(row.get(name)) for name in typing)
        kept = any(value is not None for name, value in row.items() if name not in of_form)
        if typed or kept or not numbered:
            unticked = dict.fromkeys(boxes, False if typed else None)
            shown.append({**row, **{n: value for n, value in unticked.items() if not row.get(n)}})
            answered.append(shown[-1])
        elif any(holds_output(row.get(column.name)) for column in table.own_outputs):
            answered.append(row)
    return shown, answered


def in_period(day: str | None, period: tuple[str | None, str | None]) -> bool:
    """Whether *day* is within *period*, an end that is None holding it to nothing; no day at
    all is, as Required asks for one."""
    first, last = period
    return day is None or ((first is None or first <= day) and (last is None or day <= last))


def period_text(period: tuple[str | None, str | None]) -> str:
    """What a day is held to by a *period* with an end: ``must be from 1 March 2027 to 31
    December 2027``."""
    first, last = period
    return _between(day_text(first) if first else "", day_text(last) if last else "")


def day_text(day: str) -> str:
    """An ISO date as a message says it: ``8 August 2026``."""
    read = date.fromisoformat(day)
    return f"{read.day} {read:%B %Y}"


def _between(low: str, high: str) -> str:
    """What a value is held to, by the ends there are of it."""
    if low and high:
        return f"must be from {low} to {high}"
    return f"must be at least {low}" if low else f"must be at most {high}"


def _number(value: float) -> str:
    """A range's bound as a message says it: a whole number without a point."""
    return str(int(value)) if float(value).is_integer() else repr(float(value))


def check_text(form: FormSpec, check: Check) -> str:
    """What a failing *check* of *form* asks for, said by the table's name and the column's
    label: ``policy.Age needs a value``, ``drivers row 2.Age must be from 17 to 99``; a
    period by its days, and a validation its message when it has one."""
    table = next(table for table in form.data_schema.tables if table.name == check.table)
    column = next(column for column in table.columns if column.name == check.column)
    where = table.name
    if check.rows:
        where += " row " if len(check.rows) == 1 else " rows "
        where += ", ".join(check.rows)
    named = f"{where}.{column.label or column.name}"
    if check.kind == "charged" and check.column == FEE_CHARGED:
        refund = next(column for column in table.columns if column.name == REFUND_FEES)
        return f"its fees could not be worked out: untick {column_label(refund)}"
    if check.kind == "charged":
        return "its premium could not be worked out: type what it charges"
    if check.kind == "required":
        return f"{named} needs a value"
    if check.kind == "allowed":
        return f"{named} must be one of its allowed values"
    if check.kind == "validation":
        return (
            f"{named}: {column.validation_message}"
            if column.validation_message
            else (f"{named} does not pass")
        )
    if check.period is not None:
        return f"{named} {period_text(check.period)}"
    return f"{named} " + _between(
        "" if column.min is None else _number(column.min),
        "" if column.max is None else _number(column.max),
    )
