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
are always checked, as the pipeline fills it whatever the sheets show. An output of
``transaction_details`` is Required on the entries it is charged on and no other, and so is the
fee on a new quote, which the pipeline fills there though it is an input
(``haute._workbench_amounts.PRICED_INPUTS``), so an amount the pipeline failed to work out is
never taken for none. The fee's own rules are those of what is typed, on an MTA or a cancellation.

An MTA and a cancellation have checks of their own, made whatever the sheets hide: Required on
the effective date, an MTA's rates and a cancellation's reason; the period, that the effective
date is no earlier than the earliest day a change can take effect on and no later than the
policy's expiry; charged, that Haute worked out what each field of ``transaction_details`` the
entry can charge or refund comes to, or the underwriter typed it; and Required on the reason once
anything is typed over. The
rules of an input such an entry takes from the version it changes (``locked_inputs``) are not
checked, as nobody can put it right there either, and none of a cancellation's outputs is, as no
pipeline runs on one.

The checks read the quote as the store holds it: each table's rows, its inputs and outputs
together, typed as their columns. The view makes the same checks on what the sheets hold in
``frontend/src/utils/quoteChecks.ts``; both are held to the cases in
``frontend/src/utils/__tests__/fixtures/quoteChecks.json``.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from haute._typed_numbers import read_typed_number, read_typed_whole
from haute._workbench_amounts import (
    CHARGED,
    OVERRIDE_REASON,
    TRANSACTION_NAME,
    charged_of,
    override_of,
    priced_on,
)
from haute._workbench_form import (
    POLICY_DATES,
    TRANSACTION_TYPE,
    FormSpec,
    SchemaColumn,
    SchemaTable,
    TransactionType,
    entry_details,
    entry_type,
    from_inception,
    locked_inputs,
)
from haute._workbench_tables import allowed_values

#: Which of a column's rules a check is of, the period a change's effective date is in, or that
#: a change has what it charges for a field.
CheckKind = Literal["required", "range", "allowed", "validation", "period", "charged"]
#: The checks an entry has of its own by what it is, each column of ``transaction_details`` with its
#: checks, which come before those of the column's rules.
CHANGE_CHECKS: Mapping[TransactionType, Mapping[str, tuple[CheckKind, ...]]] = {
    "new": {},
    "mta": {"effective_date": ("required", "period"), "rates_basis": ("required",)},
    "cancellation": {
        "effective_date": ("required", "period"),
        "cancellation_reason": ("required",),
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
    earliest: str | None = None,
) -> list[Check]:
    """Every check of *form* on a quote's *rows* as the store holds them, by table name,
    passed or not; *hidden* are the input columns the sheets hide for the quote's values
    (``haute._workbench_visibility.visibility``), each a table's name and a column's, and
    *earliest*, on an MTA or a cancellation, the earliest day a change of the version it is
    made from can take effect on (``earliest_change``), None when it is not known."""
    details = entry_details(rows)
    entry = entry_type(details.get(TRANSACTION_TYPE)) or "new"
    locked = locked_inputs(form.data_schema, entry)
    first, last = (_iso(details.get(name)) for name in POLICY_DATES)
    period = (max((day for day in (first, earliest) if day), default=None), last)
    # From inception, the date is the app's to set, and before any change made since.
    undated = from_inception(details)
    checks: list[Check] = []
    for table in form.data_schema.tables:
        held = list(rows.get(table.name, []))
        # A one-row table is one row whether or not the store holds it yet.
        tested = held if table.rows == "many" else [held[0] if held else {}]
        # A many-row table's rows are named by its index; a one-row table has none.
        index = table.index
        own: Mapping[str, tuple[CheckKind, ...]] = {}
        if table.name == TRANSACTION_NAME and entry != "new":
            own = {**CHANGE_CHECKS[entry], **_amount_checks(table, tested[0], entry)}
        for column in table.columns:
            is_input = not table.is_output(column.name)
            if entry == "cancellation" and not is_input:
                continue
            for kind in own.get(column.name, ()):
                if kind == "period" and undated:
                    continue
                value = tested[0].get(column.name)
                within = period if kind == "period" else None
                passed = in_period(_iso(value), period) if within else not _blank(value)
                checks.append(Check(kind, table.name, column.name, passed, period=within))
            named = (table.name, column.name)
            off = is_input and (named in hidden or named in locked)
            priced = column.charge is not None and entry in priced_on(
                column.name, column.charge, output=not is_input
            )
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


def _amount_checks(
    table: SchemaTable, row: Mapping[str, Any], entry: TransactionType
) -> dict[str, tuple[CheckKind, ...]]:
    """The checks a change, an *entry*, has of *table*, its ``transaction_details``, by column:
    that each field it can charge has what it charges, and, once its *row* has anything typed
    over, the reason. A cancellation can refund any field, and an MTA charges those over the
    term and those charged on one."""
    own: dict[str, tuple[CheckKind, ...]] = {
        charged_of(name): ("charged",)
        for name, column in table.amounts.items()
        if column.charge is not None and (entry == "cancellation" or column.charge.on_entry(entry))
    }
    if any(row.get(override_of(name)) is not None for name in table.amounts):
        own[OVERRIDE_REASON] = ("required",)
    return own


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
    if check.kind == "charged":
        field = " ".join(check.column.removesuffix(CHARGED).split("_"))
        return f"its {field} could not be worked out: type what it charges"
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
