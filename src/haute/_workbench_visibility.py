"""Which sheets, sections, components and fields show for values typed into the sheets, and
so which input columns a quote leaves out (specs/workbench).

A sheet, a section, a component or a field of a Table or a Collection with conditions shows
only while they hold on the values typed into the sheets, all of them, any or at least a
number, a group of them holding as one; a section on a sheet that does not show does not
show either, nor does a component in a section that does not show, nor a field of a
component that does not show. A
condition holds while it fits (``condition_fits``), its column is a field that shows of a
Table or a Collection (a Chart takes nothing typed, so its columns never count, and a
Heading has none), and the value typed into the column passes its test, read as the
sample's values are typed; a test against another field holds only while that field shows
too, and tests against the value typed into it. A condition on a list's rows holds while
each column it tests is a field that shows of a Table (for a count without tests, one of
its table's columns) and the table's typed rows passing all of its tests in the same row
do: any of them, every
one (there being one), how many, or a total of a number column over them. Everything starts
shown and anything whose conditions fail is hidden, round after round, until a round hides
nothing: hiding never shows anything, so the answer does not depend on the order of the
sheets, sections, components, fields or conditions. A condition that does not fit never
holds; it is a problem the view reports, never an error here. A condition on an output
table's column or rows, the price, holds here whenever it fits: the view tests it once what
shows is decided, on what takes nothing typed alone, so the price never decides what is
priced.

A quote leaves out what hides for what is typed, as a cover's limit does once the cover is
unticked. What hides only for what the entry is it holds as it did. An MTA is one by the whole of
its ``transaction_details``, a project's columns among it, and by each detail the app sets: a
field shown on a quote and not on an MTA, or at one day's rates and not another's, is still the
policy's, priced and kept with it. So is one that the policy's own sheets hide, as by a condition
added since it was sold, which what an MTA holds is read by (:mod:`haute._workbench_versions`). A
quote is a draft or past it, and holds what it did as one.

The view applies the same rules in ``frontend/src/utils/sheetVisibility.ts``; both are
held to the cases in ``frontend/src/utils/__tests__/fixtures/sheetVisibility.json``.
"""

from __future__ import annotations

import operator
import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Any

from haute._typed_numbers import trim_typed
from haute._workbench_form import (
    HAUTE_TABLES,
    QUOTE_DETAILS_NAME,
    TRANSACTION_TYPE,
    CollectionWidget,
    ColumnType,
    Condition,
    ConditionGroup,
    ConditionTest,
    CountTest,
    FieldRef,
    FormSpec,
    ListCondition,
    Match,
    RowCount,
    RowsCondition,
    RowTest,
    RowTotal,
    SchemaColumn,
    SchemaTable,
    ShowWhen,
    SingleCondition,
    TableInputWidget,
    TextBoxWidget,
    Widget,
    cancels,
    entry_details,
    entry_type,
    managed_details,
    rating_date,
    worked_out,
)
from haute._workbench_tables import _typed, holds_typed, preset_rows
from haute._workbench_transaction import CHARGE_NAMES, HAUTE_NAMES, TRANSACTION_NAME

#: The values typed into the sheets: rows by table name, each a cell (text, or a tick) by
#: column name, as the sample holds them.
Rows = Mapping[str, Sequence[Mapping[str, str | bool]]]

#: The tests any column but a True/false one takes, a Text column's of text within text, a
#: Text or number column's choices, and a number or a Date column's comparisons.
_ANY: frozenset[ConditionTest] = frozenset({"filled", "empty", "equals", "not_equals"})
_TEXT: frozenset[ConditionTest] = frozenset(
    {"contains", "not_contains", "starts_with", "ends_with"}
)
_CHOICES: frozenset[ConditionTest] = frozenset({"one_of", "not_one_of"})
_COMPARISONS: dict[ConditionTest, Callable[[Any, Any], bool]] = {
    "above": operator.gt,
    "at_least": operator.ge,
    "below": operator.lt,
    "at_most": operator.le,
}
_ORDERS = frozenset(_COMPARISONS)

#: How a count or a total compares its number with the condition's.
_COUNTS: dict[CountTest, Callable[[float, float], bool]] = {
    "equals": operator.eq,
    "not_equals": operator.ne,
    "above": operator.gt,
    "at_least": operator.ge,
    "below": operator.lt,
    "at_most": operator.le,
}

#: The tests each column type takes.
_TESTS: dict[ColumnType, frozenset[ConditionTest]] = {
    "bool": frozenset({"ticked", "not_ticked"}),
    "str": _ANY | _TEXT | _CHOICES,
    "int": _ANY | _CHOICES | _ORDERS,
    "float": _ANY | _CHOICES | _ORDERS,
    "date": _ANY | _ORDERS,
}

#: The tests that take no value; the choices take one or more, and the rest one, which
#: another field may give in place of one typed.
_NO_VALUES: frozenset[ConditionTest] = frozenset({"ticked", "not_ticked", "filled", "empty"})
_ONE_VALUE: frozenset[ConditionTest] = frozenset(_ORDERS | _TEXT | {"equals", "not_equals"})
#: The tests of one value a cell passes when there is nothing to test it against.
_NEGATED: frozenset[ConditionTest] = frozenset({"not_equals", "not_contains"})

# ``[0-9]``, not ``\d``, which matches digits outside ASCII too.
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


@dataclass(frozen=True, slots=True)
class Visibility:
    """What shows for some values typed into the sheets."""

    #: The ids of the sheets that show.
    pages: frozenset[str]
    #: The ids of the sections that show, each on a sheet that shows.
    sections: frozenset[str]
    #: The ids of the components that show, each in a section that shows.
    widgets: frozenset[str]
    #: The fields that show of the Tables and Collections that show, each a component id, a
    #: table name and a column name.
    fields: frozenset[tuple[str, str, str]]
    #: The input columns the sheets hide, each a table name and a column name: columns
    #: other than the index on at least one Table or Collection, none of which shows them
    #: as a field that shows. None of Haute's own of ``transaction_details``, which the charge
    #: panel shows whatever the sheets do.
    hidden: frozenset[tuple[str, str]]
    #: Those of them the quote leaves out: every one that hides for what is typed. One that hides
    #: only for what the entry is is held all the same (:func:`_held`), as nothing typed says it no
    #: longer applies. A column a project adds to ``transaction_details`` is of the entry alone, so
    #: it is left out however it hides.
    left_out: frozenset[tuple[str, str]]


def visibility(spec: FormSpec, rows: Rows) -> Visibility:
    """Which of *spec*'s sheets, sections, components and fields show for *rows*, which columns
    hide, and which of those the quote leaves out."""
    pages, sections, widgets, fields = _showing(spec, rows)
    inputs = {
        (table.name, column.name)
        for table in spec.data_schema.tables
        if table.has_inputs
        for column in table.inputs
        if not column.index and not (table.name == TRANSACTION_NAME and column.name in HAUTE_NAMES)
    }
    on_widgets = {
        (field.table, field.column)
        for page in spec.pages
        for section in page.sections
        for widget in section.widgets
        for field, _ in _entered(widget)
    }
    hidden = (on_widgets - _columns(fields)) & inputs
    held = _held(spec, rows, hidden)
    left_out = {key for key in hidden if key[0] == TRANSACTION_NAME or key not in held}
    return Visibility(
        frozenset(pages),
        frozenset(sections),
        frozenset(widgets),
        frozenset(fields),
        frozenset(hidden),
        frozenset(left_out),
    )


def _held(
    spec: FormSpec, rows: Rows, hidden: Collection[tuple[str, str]]
) -> Collection[tuple[str, str]]:
    """The columns an entry holding *rows* holds though *hidden*, others that show among them: all
    of a cancellation's, which holds what the version it cancels does; an MTA's that show once
    every condition on which entry it is holds, whichever would; and those of a quote past draft
    that a draft of it shows."""
    if not hidden or cancels(rows):
        return hidden
    if entry_type(_first_cell(rows, TRANSACTION_NAME, TRANSACTION_TYPE)) == "mta":
        return _columns(_showing(spec, rows, which=_which_entry(spec))[3])
    details = next(iter(rows.get(QUOTE_DETAILS_NAME, ())), {})
    # A draft's stage is ``draft`` in the app, and Preview's sample holds none.
    if details.get("stage") in ("draft", "", None):
        return ()
    draft = {**rows, QUOTE_DETAILS_NAME: [{**details, "stage": "draft"}]}
    return _columns(_showing(spec, draft)[3])


def _which_entry(spec: FormSpec) -> frozenset[tuple[str, str]]:
    """The columns, each a table name and a column name, that say which entry of its policy an MTA
    is, and are its own whatever the policy holds: the details the app sets, and the whole of
    ``transaction_details``."""
    own = managed_details(spec.reference)
    return frozenset(
        (table.name, column.name)
        for table in spec.data_schema.tables
        if table.name in HAUTE_TABLES
        for column in table.inputs
        if table.name == TRANSACTION_NAME or column.name in own
    )


def _columns(fields: Iterable[tuple[str, str, str]]) -> set[tuple[str, str]]:
    """The columns *fields*, each a component id, a table name and a column name, are of."""
    return {(table, column) for _, table, column in fields}


def _showing(
    spec: FormSpec, rows: Rows, *, which: Collection[tuple[str, str]] = frozenset()
) -> tuple[set[str], set[str], set[str], set[tuple[str, str, str]]]:
    """The sheets, sections, components and fields that show for *rows*, as :class:`Visibility`
    holds each. A condition that tests a column of *which*, each a table name and a column name,
    or tests against one, holds while what it reads shows, whatever is there."""

    def _shows(show_when: ShowWhen, shown: set[tuple[str, str]]) -> bool:
        return _passed(show_when, lambda condition: _holds(spec, condition, rows, shown, which))

    placed = [
        (page, section, widget)
        for page in spec.pages
        for section in page.sections
        for widget in section.widgets
    ]
    entered = [
        (widget.id, field, show_when)
        for _, _, widget in placed
        for field, show_when in _entered(widget)
    ]
    pages = {page.id for page in spec.pages}
    sections = {section.id for page in spec.pages for section in page.sections}
    widgets = {widget.id for _, _, widget in placed}
    fields = {(widget_id, field.table, field.column) for widget_id, field, _ in entered}
    while True:
        # A field still shown is of a component, in a section and on a sheet, still shown:
        # each round hides a sheet's sections, a section's components and a component's
        # fields with it.
        shown = _columns(fields)
        hiding_pages = {
            page.id for page in spec.pages if page.id in pages and not _shows(page.show_when, shown)
        }
        hiding_sections = {
            section.id
            for page in spec.pages
            for section in page.sections
            if section.id in sections
            and (page.id in hiding_pages or not _shows(section.show_when, shown))
        }
        hiding_widgets = {
            widget.id
            for _, section, widget in placed
            if widget.id in widgets
            and (section.id in hiding_sections or not _shows(widget.show_when, shown))
        }
        hiding_fields = {
            key
            for widget_id, field, show_when in entered
            if (key := (widget_id, field.table, field.column)) in fields
            and (widget_id in hiding_widgets or not _shows(show_when, shown))
        }
        if not hiding_pages and not hiding_sections and not hiding_widgets and not hiding_fields:
            break
        pages -= hiding_pages
        sections -= hiding_sections
        widgets -= hiding_widgets
        fields -= hiding_fields
    return pages, sections, widgets, fields


_ALWAYS = ShowWhen()


def _entered(widget: Widget) -> list[tuple[FieldRef, ShowWhen]]:
    """The columns a component has values typed into, each with when it shows with its
    component: a Table's and a Collection's fields, as their looks' ``show_when`` says,
    always without a look; a Text Box's one, always; none of a Chart's, which it only plots,
    and none of a Heading, which has no fields."""
    if isinstance(widget, TextBoxWidget):
        return [(field, _ALWAYS) for field in widget.fields]
    if not isinstance(widget, TableInputWidget | CollectionWidget):
        return []
    shows = {(look.table, look.column): look.show_when for look in widget.column_looks}
    return [(field, shows.get((field.table, field.column), _ALWAYS)) for field in widget.fields]


def condition_fits(spec: FormSpec, condition: SingleCondition) -> bool:
    """Whether *condition* can hold as written: a one-row table's condition's column in a
    one-row table, input or output, a test the column's type takes, as many values as the
    test takes, and each value one the column could hold; a condition on a list's rows on a
    many-row table, input or output, each of its tests of a row on a column of the table
    other than its index and fitting so, and a total's column a number column of the table
    other than its index, its value a number. An output's is tested against values typed
    alone, never another field. None tests a column Haute works out or makes, or tests
    against it (:func:`_untested`)."""
    if isinstance(condition, Condition):
        found = _one_row_column(spec, condition.table, condition.column)
        if found is None:
            return False
        own, column = found
        if own.is_output(column.name) and condition.field is not None:
            return False
        return _fits(column.type, condition, _other_column(spec, condition))
    table = _list_table(spec, condition)
    return table is not None and _list_fits(table, condition)


def _on_price(spec: FormSpec, condition: SingleCondition) -> bool:
    """Whether *condition* tests the price, which the view tests once what shows is decided,
    so here it holds while it fits: an output's column, a list's rows whose tests or total
    name an output, or the rows of a table with no inputs, a count without tests included.
    Never by its table alone, so a count without tests on an input table counts its typed
    rows (``onPrice`` in the view)."""
    table = next((held for held in spec.data_schema.tables if held.name == condition.table), None)
    if table is None:
        return False
    if isinstance(condition, Condition):
        return table.is_output(condition.column)
    return any(table.is_output(name) for name in _list_columns(condition)) or not table.has_inputs


def _passed(show_when: ShowWhen, holds: Callable[[SingleCondition], bool]) -> bool:
    """Whether what has *show_when* shows, by which of its conditions *holds*."""
    if not show_when.conditions:
        return True
    holding = (
        _matches(entry.match, map(holds, entry.conditions))
        if isinstance(entry, ConditionGroup)
        else holds(entry)
        for entry in show_when.conditions
    )
    return _matches(show_when.match, holding)


def _matches(match: Match, holding: Iterable[bool]) -> bool:
    """Whether all of *holding* hold, any, or at least *match* of them."""
    if match == "all":
        return all(holding)
    if match == "any":
        return any(holding)
    return sum(holding) >= match


def _holds(
    spec: FormSpec,
    condition: SingleCondition,
    rows: Rows,
    shown: set[tuple[str, str]],
    which: Collection[tuple[str, str]],
) -> bool:
    if _on_price(spec, condition):
        # The price never decides what is priced: what shows is decided from the inputs, a
        # condition on the price holding, and only the view tests it, after.
        return condition_fits(spec, condition)
    if not isinstance(condition, Condition):
        return _list_holds(spec, condition, rows, shown)
    column = _tested_column(spec, condition.table, condition.column)
    if column is None or not _fits(column.type, condition, _other_column(spec, condition)):
        return False
    tested, other = [(condition.table, condition.column)], None
    if condition.field is not None:
        tested.append((condition.field.table, condition.field.column))
        other = _first_cell(rows, *tested[1])
    if not all(name in shown for name in tested):
        return False
    if any(name in which for name in tested):
        return True
    return _passes(column.type, condition, _first_cell(rows, *tested[0]), other)


def _first_cell(rows: Rows, table_name: str, column_name: str) -> str | bool | None:
    """The value typed into a one-row table's column: its first row's; and for the day whose
    rates price the entry, which nobody types, the day its dates and its rates come to."""
    if (table_name, column_name) == (TRANSACTION_NAME, "rating_date"):
        return rating_date(entry_details(rows))
    first = next(iter(rows.get(table_name, ())), None)
    value = None if first is None else first.get(column_name)
    if (table_name, column_name) == (TRANSACTION_NAME, TRANSACTION_TYPE):
        # Empty, it reads as new, as the pipeline is sent it.
        return entry_type(value) or value
    return value


def _list_holds(
    spec: FormSpec, condition: ListCondition, rows: Rows, shown: set[tuple[str, str]]
) -> bool:
    table = _list_table(spec, condition)
    if table is None or not _list_fits(table, condition):
        return False
    tested = _list_columns(condition)
    if tested:
        if not all((table.name, column_name) in shown for column_name in tested):
            return False
    elif not any(
        (table.name, column.name) in shown for column in table.inputs if column.index != "numbered"
    ):
        return False
    typed = _typed_rows(table, rows.get(table.name, ()), cancels(rows))
    passing = _passing_rows(table, condition.where, typed)
    if isinstance(condition, RowsCondition):
        if condition.rows == "any":
            return bool(passing)
        return bool(typed) and len(passing) == len(typed)
    if isinstance(condition, RowCount):
        return _COUNTS[condition.op](len(passing), condition.count)
    total = _total(table, condition, passing)
    return total is not None and _COUNTS[condition.op](
        total, _typed("float", trim_typed(condition.value))
    )


def _list_columns(condition: ListCondition) -> list[str]:
    """The ids of the columns a condition on a list's rows tests: its tests of a row's, those
    they test against included, and a total's."""
    tested = [
        column
        for test in condition.where
        for column in (test.column, *(() if test.field is None else (test.field,)))
    ]
    return [*tested, condition.column] if isinstance(condition, RowTotal) else tested


def _passing_rows(
    table: SchemaTable, where: Sequence[RowTest], rows: Sequence[Mapping[str, str | bool]]
) -> list[Mapping[str, str | bool]]:
    """The *rows* passing every test of *where* in the same row, whose columns fit."""
    types = {column.name: column.type for column in table.columns}
    return [
        row
        for row in rows
        if all(
            _passes(
                types[test.column],
                test,
                row.get(test.column),
                None if test.field is None else row.get(test.field),
            )
            for test in where
        )
    ]


def _total(
    table: SchemaTable, total: RowTotal, rows: Sequence[Mapping[str, str | bool]]
) -> float | None:
    """The sum, least, greatest or average of the numbers *total*'s column holds in *rows*,
    a cell blank, not a number of the column's type or too large for a float left out, to
    15 significant digits so that 0.1, 0.2 and 0.3 sum to 0.6: the sum of none is 0, and the
    others of none are None, which no test passes."""
    column_type = next(column.type for column in table.columns if column.name == total.column)
    # Each read as a float, as the view reads it, a whole number past 2**53 too: read
    # exactly, its least or greatest would round apart from the view's.
    numbers: list[float] = [
        number
        for row in rows
        if isinstance(cell := row.get(total.column), str)
        and _of_type(column_type, cell)
        and isinstance(number := _typed("float", trim_typed(cell)), float)
    ]
    if not numbers and total.total != "sum":
        return None
    # Added in order, as the view adds them: ``sum`` compensates floats' errors from Python
    # 3.12, which the view's addition does not.
    added = 0.0
    for number in numbers:
        added += number
    if total.total == "sum":
        found = added
    elif total.total == "min":
        found = min(numbers)
    elif total.total == "max":
        found = max(numbers)
    else:
        found = added / len(numbers)
    # Rounded as the view's ``toPrecision`` rounds the exact value, a tie away from zero,
    # where formatting it would take a tie to the even digit.
    with localcontext(prec=15, rounding=ROUND_HALF_UP):
        return float(+Decimal(found))


def _typed_rows(
    table: SchemaTable, rows: Sequence[Mapping[str, str | bool]], cancelled: bool
) -> list[Mapping[str, str | bool]]:
    """A many-row table's rows as a grid holds them (``preset_rows``), each with anything
    but a numbered index in it, so every row an index of values gives is one, whatever the
    sheets hide: counting only what shows would let hiding a column drop a row and show
    something again (``typedRows`` in the view)."""
    return [
        row
        for row in preset_rows(table, rows, cancelled)
        if any(
            holds_typed(row.get(column.name))
            for column in table.inputs
            if column.index != "numbered"
        )
    ]


def _tested_column(spec: FormSpec, table_name: str, column_name: str) -> SchemaColumn | None:
    """A one-row table's input: a condition's, or the field one tests against. Never one
    Haute works out or makes (:func:`_untested`)."""
    return next(
        (
            column
            for table in spec.data_schema.tables
            if table.name == table_name and table.rows == "one"
            for column in table.inputs
            if column.name == column_name and not _untested(table, column)
        ),
        None,
    )


def _untested(table: SchemaTable, column: SchemaColumn) -> bool:
    """Whether no condition tests *column* of *table* or tests against it: quote_details'
    ``validation_passed``, which the checks work out from the rules of what shows, so were it to
    decide what shows, the quote's saved answer would change what the next check of the same
    values reads; and the inputs of ``transaction_details`` that hold what an entry charges, which
    the pipeline, the underwriter or Haute fills by what the entry is. The premium for the full
    term is an output, tested on the price as any other is."""
    charged = table.name == TRANSACTION_NAME and column.name in CHARGE_NAMES
    return (charged and not table.is_output(column.name)) or worked_out(table, column.name)


def _one_row_column(
    spec: FormSpec, table_name: str, column_name: str
) -> tuple[SchemaTable, SchemaColumn] | None:
    """A one-row table's column with its table, input or output: a condition's own. Never
    one Haute works out or makes (:func:`_untested`)."""
    return next(
        (
            (table, column)
            for table in spec.data_schema.tables
            if table.name == table_name and table.rows == "one"
            for column in table.columns
            if column.name == column_name and not _untested(table, column)
        ),
        None,
    )


def _other_column(spec: FormSpec, condition: Condition) -> SchemaColumn | None:
    """The field a one-row table's condition tests against, while it names one in a one-row
    input table."""
    field = condition.field
    return None if field is None else _tested_column(spec, field.table, field.column)


def _list_table(spec: FormSpec, condition: ListCondition) -> SchemaTable | None:
    """A condition on a list's rows' table, while it is a many-row table, input or output."""
    return next(
        (
            table
            for table in spec.data_schema.tables
            if table.name == condition.table and table.rows == "many"
        ),
        None,
    )


def _list_fits(table: SchemaTable, condition: ListCondition) -> bool:
    """Whether a condition on *table*'s rows can hold as written: its tests and its total
    on one block, its inputs or its outputs; each test of a row on a column of the table
    other than its index, fitting as a one-row table's condition fits, a field it tests
    against an input of the same block; and a total's column a number column of the table
    other than its index, its value a number. An output's tests are against values typed
    alone."""
    if len({table.is_output(name) for name in _list_columns(condition)}) > 1:
        return False
    for test in condition.where:
        if test.field is not None and (table.is_output(test.column) or table.is_output(test.field)):
            return False
        column = _row_column(table, test.column)
        other = None if test.field is None else _row_column(table, test.field)
        if column is None or not _fits(column.type, test, other):
            return False
    if not isinstance(condition, RowTotal):
        return True
    column = _row_column(table, condition.column)
    return (
        column is not None
        and column.type in ("int", "float")
        and _of_type("float", condition.value)
    )


def _row_column(table: SchemaTable, column_name: str) -> SchemaColumn | None:
    """*table*'s column by name, other than a numbered index, the sheets' numbering of its
    rows, which no condition tests."""
    return next(
        (
            column
            for column in table.columns
            if column.name == column_name and column.index != "numbered"
        ),
        None,
    )


def _fits(
    column_type: ColumnType, condition: Condition | RowTest, other: SchemaColumn | None
) -> bool:
    """Whether a test of a column of *column_type* can hold as written: a test the type
    takes with the values it takes, each one the column could hold; or, against another field,
    *other* (None while it names none, or one that is not there), a test of one value with
    none typed and a field of the column's type, days added only to a Date's."""
    if condition.op not in _TESTS[column_type]:
        return False
    if condition.field is not None:
        return (
            condition.op in _ONE_VALUE
            and not condition.values
            and other is not None
            and other.type == column_type
            and (condition.days == 0 or column_type == "date")
        )
    if condition.days != 0:
        return False
    count = len(condition.values)
    if condition.op in _NO_VALUES:
        counted = count == 0
    elif condition.op in _CHOICES:
        counted = count >= 1
    else:
        counted = count == 1
    return counted and all(_of_type(column_type, value) for value in condition.values)


def _of_type(column_type: ColumnType, text: str) -> bool:
    """Whether typed *text* is a value a column of the type holds: a real day for a Date, a
    number for a Decimal, a whole one for an Integer, else text other than blank."""
    text = trim_typed(text)
    if column_type == "date":
        return _is_day(text)
    if column_type in ("int", "float"):
        # ``_typed`` gives an int only for a whole number in an Integer column.
        return isinstance(_typed(column_type, text), int if column_type == "int" else float)
    return text != ""


def _is_day(text: str) -> bool:
    if _DAY.fullmatch(text) is None:
        return False
    try:
        date(int(text[:4]), int(text[5:7]), int(text[8:]))
    except ValueError:
        # Not a fallback: ``date`` refusing it is what says 2026-02-30 or the year 0 is no day.
        return False
    return True


def _passes(
    column_type: ColumnType,
    condition: Condition | RowTest,
    cell: str | bool | None,
    other: str | bool | None = None,
) -> bool:
    """Whether a fitting test passes *cell*, against the values typed or, for a test against
    another field, *other*, the value typed into that field."""
    op = condition.op
    if op == "ticked":
        return cell is True
    if op == "not_ticked":
        return cell is not True
    if op == "filled":
        return holds_typed(cell)
    if op == "empty":
        return not holds_typed(cell)
    if op == "one_of":
        return _equals_any(column_type, cell, condition.values)
    if op == "not_one_of":
        return not _equals_any(column_type, cell, condition.values)
    if condition.field is None:
        value = condition.values[0]
    elif isinstance(other, str) and _of_type(column_type, other):
        value = other
        if column_type == "date":
            return _day_passes(op, cell, value, condition.days)
    else:
        # The other field holds no value of the type: nothing equals, holds or orders
        # against nothing.
        return op in _NEGATED
    if op == "equals":
        return _equals_any(column_type, cell, (value,))
    if op == "not_equals":
        return not _equals_any(column_type, cell, (value,))
    if op in _TEXT:
        return _text_passes(op, cell, value)
    # A comparison: only a value of the column's type compares. A tick is checked apart,
    # since Python counts True as the number 1.
    if not isinstance(cell, str) or not _of_type(column_type, cell):
        return False
    compare = _COMPARISONS[op]
    return compare(_typed(column_type, trim_typed(cell)), _typed(column_type, trim_typed(value)))


def _text_passes(op: ConditionTest, cell: str | bool | None, value: str) -> bool:
    """Whether *cell* holds *value*, at its start or its end, or does not, as *op* asks, both
    without the spaces around them and compared exactly, as ``equals`` compares text: an
    empty cell, or a tick, holds nothing."""
    if not isinstance(cell, str) or not holds_typed(cell):
        return op == "not_contains"
    text, part = trim_typed(cell), trim_typed(value)
    if op == "contains":
        return part in text
    if op == "not_contains":
        return part not in text
    if op == "starts_with":
        return text.startswith(part)
    return text.endswith(part)


def _day_passes(op: ConditionTest, cell: str | bool | None, day: str, days: int) -> bool:
    """Whether a Date's *cell* passes *op* against the real *day* with *days* added, each
    compared as its day number, so no day past the calendar's ends is ever made; a cell that
    is not a real day passes ``not_equals`` alone."""
    if not isinstance(cell, str) or not _is_day(trim_typed(cell)):
        return op == "not_equals"
    found, wanted = _day_number(trim_typed(cell)), _day_number(trim_typed(day)) + days
    if op == "equals":
        return found == wanted
    if op == "not_equals":
        return found != wanted
    return _COMPARISONS[op](found, wanted)


def _day_number(day: str) -> int:
    """A real ``YYYY-MM-DD`` day's number, as ``date.toordinal`` counts it (``dayNumber`` in
    the view counts from another day, which no comparison sees)."""
    return date(int(day[:4]), int(day[5:7]), int(day[8:])).toordinal()


def _equals_any(column_type: ColumnType, cell: str | bool | None, values: Sequence[str]) -> bool:
    """Whether *cell* is filled text equal to any of *values*, both typed by the column's
    type: numbers as numbers, text and days as text. A tick never equals a value."""
    if not isinstance(cell, str) or not holds_typed(cell):
        return False
    typed = _typed(column_type, trim_typed(cell))
    return any(typed == _typed(column_type, trim_typed(value)) for value in values)
