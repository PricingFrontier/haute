"""What an amendment changes of a quote (specs/workbench, Amend).

An amendment sends the sheets back as they were opened, with its details changed, and keeps
the price the quote has. :func:`amended` compares them with the rows stored, once, and gives
the one list of changes that the amendment is checked by, priced as, written from and
remembered by. A row of a many-row table is told by its stored index, which the sheets carry with
it (:data:`haute._quote_store._rows.ROW_KEY`), so one taken off the top of a numbered table is
one row off and not every row changed. :func:`write` writes the changes and no other cell, a row
that takes another index moved rather than written again, so what the store holds of it outside
the form stays.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import ColumnElement, Connection, Table, bindparam, delete, insert, update

from haute._quote_store._rows import (
    ROW_KEY,
    KeptColumns,
    Rows,
    Values,
    cells,
    input_rows,
    row_key,
    sheet_places,
    sheet_rows,
)
from haute._quote_store._store import QuoteNotReadyError, QuoteStoreError
from haute._typed_numbers import trim_typed
from haute._workbench_checks import Check, CheckKind, broken_rules, check_text
from haute._workbench_form import (
    QUOTE_DETAILS_NAME,
    QUOTE_OPTION,
    VERSION_DETAILS,
    FormSpec,
    SchemaColumn,
    SchemaTable,
    cancels,
    column_label,
    kept_whole,
    managed_details,
    renewal_details,
    typed_on,
)
from haute._workbench_tables import _typed, numbered_value, preset_rows
from haute._workbench_transaction import HAUTE_NAMES, TRANSACTION_NAME
from haute._workbench_visibility import visibility

#: A change as the history keeps it: a cell's ``table``, ``row``, ``column``, ``before`` and
#: ``after``, or a row's ``table``, ``row`` and what was ``added`` or ``removed``.
Change = dict[str, Any]


@dataclass(slots=True)
class TableWrites:
    """What an amendment writes of one table, each row by its stored index, None for a one-row
    table's: the cells changed, the rows taken off, those moved to another index and the rows
    added."""

    cells: list[tuple[Any, dict[str, Any]]] = field(default_factory=list)
    removed: list[Any] = field(default_factory=list)
    moved: list[tuple[Any, Any]] = field(default_factory=list)
    added: Rows = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Amended:
    """An amendment worked out: its *changes* as the history keeps them, in the form's order,
    every table's *rows* with them made, and what each table's *writes* are."""

    changes: list[Change]
    rows: dict[str, Rows]
    writes: dict[str, TableWrites]


def amended(
    form: FormSpec,
    label: str,
    renews: bool,
    rows: Mapping[str, Rows],
    values: Values,
    kept: KeptColumns,
    *,
    instead: str,
) -> Amended:
    """The amendment *values*, sent back from the sheets the quote *label*, which *renews* or
    not, was opened to amend on, makes of its stored *rows*. Refused, with nothing to write,
    when it changes the quote's name, its dates, that one that does is a renewal,
    what says what a change is or what it charges; adds, takes off or
    renames a row whose price is kept beside it, which is done *instead* by what prices it again;
    holds a changed value that is not its column's or breaks a rule of it; or changes nothing."""
    opened, _ = cells(form, rows, kept, keyed=True)
    sent = {
        **values,
        QUOTE_DETAILS_NAME: [_details(form, label, renews, opened, values)],
        TRANSACTION_NAME: [_transaction(form, label, opened, values)],
    }
    comparison = _Comparison(
        form=form,
        label=label,
        instead=instead,
        was_hidden=visibility(form, opened).hidden,
        hidden=visibility(form, sent).hidden,
        cancelled=cancels(sent),
    )
    [details] = rows[QUOTE_DETAILS_NAME]
    identity = (details[form.reference], int(details[QUOTE_OPTION]))
    typed = input_rows(form, sent, identity, kept)
    places = sheet_places(form, sent)
    after = {name: list(held) for name, held in rows.items()}
    writes: dict[str, TableWrites] = {}
    for table in form.data_schema.tables:
        if not table.has_inputs:
            continue
        name = table.name
        held, now = rows.get(name, []), typed[name]
        before, asked = opened.get(name, []), sent.get(name) or []
        if table.rows == "one":
            made, written = comparison.one_row(table, held, now[0], before, asked)
        else:
            made, written = comparison.many_rows(table, held, now, places[name], before, asked)
        after[name] = made
        writes[name] = written
    comparison.refuse_broken()
    if not comparison.changes:
        raise QuoteStoreError(f"Nothing of {label} has changed, so there is nothing to amend.")
    return Amended(comparison.changes, after, writes)


def _details(
    form: FormSpec, label: str, renews: bool, opened: Values, values: Values
) -> dict[str, Any]:
    """The ``quote_details`` row an amendment sends, what the app sets as it was opened; refused
    when it holds another name or date, or unticks that an entry that *renews* is a renewal."""
    [held] = opened.get(QUOTE_DETAILS_NAME) or [{}]
    sent = next(iter(values.get(QUOTE_DETAILS_NAME) or []), {})

    def changed(names: Iterable[str]) -> bool:
        return any(_entered(sent.get(name)) != _entered(held.get(name)) for name in names)

    if changed(VERSION_DETAILS):
        raise QuoteStoreError(f"An amendment changes neither the name of {label} nor its dates.")
    if changed(ticked := renewal_details(renews)):
        raise QuoteStoreError(f"{label} was made with Renew, so it is a renewal.")
    aside = {*managed_details(form.reference), *VERSION_DETAILS, *ticked}
    return {
        **{name: cell for name, cell in sent.items() if name not in aside},
        **{name: cell for name, cell in held.items() if name in aside},
    }


def _transaction(form: FormSpec, label: str, opened: Values, values: Values) -> dict[str, Any]:
    """The ``transaction_details`` row an amendment sends, Haute's columns of it as they were
    opened; refused when any of what is typed there, what says what a change is among it, is sent
    otherwise."""
    held, sent = (next(iter(each.get(TRANSACTION_NAME) or []), {}) for each in (opened, values))
    table = next(each for each in form.data_schema.tables if each.name == TRANSACTION_NAME)
    if any(
        _amount(column, sent.get(column.name)) != _amount(column, held.get(column.name))
        for column in table.inputs
        if typed_on(table, column.name)
    ):
        raise QuoteStoreError(f"An amendment changes neither what {label} is nor what it charges.")
    return {
        **{name: cell for name, cell in sent.items() if name not in HAUTE_NAMES},
        **{name: cell for name, cell in held.items() if name in HAUTE_NAMES},
    }


def _amount(column: SchemaColumn, cell: Any) -> Any:
    """A *cell* as entered, a number typed another way the number it was."""
    entered = _entered(cell)
    return _typed(column.type, entered) if isinstance(entered, str) else entered


def _entered(cell: Any) -> str | bool | None:
    """A *cell* as entered: its text without the spaces around it, a tick, or None for a box
    unticked and for nothing."""
    if isinstance(cell, str):
        return trim_typed(cell) or None
    return True if cell is True else None


def _typed_in(table: SchemaTable, sent: Mapping[str, Any]) -> bool:
    """Whether a row holds anything but its index's value."""
    return any(
        _entered(sent.get(column.name)) is not None
        for column in table.own_inputs
        if not column.index
    )


def _json(value: Any) -> Any:
    """A stored *value* as the history's JSON holds it."""
    if isinstance(value, date):
        return value.isoformat()
    return None if isinstance(value, float) and not math.isfinite(value) else value


@dataclass(slots=True)
class _Comparison:
    """The sheets sent back against the rows stored, a table at a time: the changes found, and
    each rule a changed value breaks, with the rows breaking it."""

    form: FormSpec
    label: str
    #: What prices the quote again, where a change would move the price of a row.
    instead: str
    #: The input columns the sheets hide for the values stored, and for those sent.
    was_hidden: Collection[tuple[str, str]]
    hidden: Collection[tuple[str, str]]
    #: Whether the quote is a cancellation, which gains no row of a value allowed since.
    cancelled: bool
    changes: list[Change] = field(default_factory=list)
    broken: dict[tuple[CheckKind, str, str], list[str]] = field(default_factory=dict)

    def one_row(
        self, table: SchemaTable, held: Rows, now: Mapping[str, Any], before: Any, asked: Any
    ) -> tuple[Rows, TableWrites]:
        """A one-row *table*'s row after, and what is written of it: its cells changed, or the
        row *now* where the store *held* none."""
        stored = held[0] if held else {}
        changed = self._cells(
            table, None, stored, now, next(iter(before), {}), next(iter(asked), {})
        )
        if not changed:
            return held, TableWrites()
        if not held:
            return [dict(now)], TableWrites(added=[dict(now)])
        return [{**stored, **changed}], TableWrites(cells=[(None, changed)])

    def many_rows(
        self,
        table: SchemaTable,
        held: Rows,
        now: Rows,
        places: Sequence[int],
        before: Any,
        asked: Any,
    ) -> tuple[Rows, TableWrites]:
        """A many-row *table*'s rows after, and what is written of them. *now* are the rows the
        sheets send, each at its place of *places*, *before* and *asked* the sheets' as they were
        opened and as they are sent."""
        index = table.index
        assert index is not None
        on_sheet = {
            row_key(row[index.name]): (place, row)
            for place, row in enumerate(sheet_rows(table, held)[0], 1)
            if row is not None
        }
        opened = {row[ROW_KEY]: row for row in before if ROW_KEY in row}
        sheet = preset_rows(table, asked, self.cancelled)
        self._refuse_strangers(table, sheet, on_sheet)
        filled = dict(zip(places, now, strict=True))
        for place, sent in enumerate(sheet, 1):
            key = sent.get(ROW_KEY)
            if place in filled or not isinstance(key, str):
                continue
            if self._alike(table, opened[key], sent):
                # One that opened with nothing in it, and still has nothing, is left as it is.
                filled[place] = on_sheet[key][1]
        rows = sorted(filled.items())
        stands = _matched(index, rows, sheet, on_sheet)
        written = TableWrites()
        after: Rows = []
        moved: list[tuple[Any, Any]] = []
        for (place, row), key in zip(rows, stands, strict=True):
            if key is None:
                if index.index == "values" and not _typed_in(table, sheet[place - 1]):
                    # The row of a value allowed since the quote was saved, left blank.
                    continue
                self._add(table, index, row)
                written.added.append(row)
                after.append(row)
                continue
            was_at, stored = on_sheet[key]
            sent, was = sheet[place - 1], opened[key]
            old = stored[index.name]
            new = old
            if index.index == "numbered":
                # A row that kept its place keeps its key, one saved before the index was
                # numbered too.
                new = old if place == was_at else numbered_value(index, place)
            elif _entered(sent.get(index.name)) != _entered(was.get(index.name)):
                new = row[index.name]
                if new != old:
                    self._change(table, key, index, old, new)
            changed = {} if row is stored else self._cells(table, key, stored, row, was, sent)
            after.append({**stored, **changed, index.name: new})
            if changed:
                written.cells.append((old, changed))
            if new != old:
                moved.append((old, new))
        stay = set(stands)
        for key, (_, stored) in on_sheet.items():
            if key not in stay:
                self.changes.append(
                    {"table": table.name, "row": key, "removed": self._whole(table, stored)}
                )
                written.removed.append(stored[index.name])
        if table.has_outputs and (written.added or written.removed or moved):
            raise QuoteNotReadyError(
                f"The rows of {table.name} are priced, so an amendment of {self.label} adds "
                "none, takes none off and changes no row's "
                f"{column_label(index)}: {self.instead} instead."
            )
        keys = {row[index.name] for row in (*held, *after)}
        written.moved = list(_in_order(moved, keys))
        # A row the form no longer allows opened on no sheet, and stays as it is.
        left = [row for row in held if row_key(row[index.name]) not in on_sheet]
        return [*after, *left], written

    def _refuse_strangers(
        self, table: SchemaTable, sheet: Iterable[Mapping[str, Any]], held: Collection[str]
    ) -> None:
        """Refuse a row of the *sheet* that says it is one the store does not hold, or one another
        row says it is."""
        named = [row[ROW_KEY] for row in sheet if row.get(ROW_KEY) is not None]
        if len(set(named)) != len(named) or not set(named) <= set(held):
            raise QuoteStoreError(
                f"The rows of {table.name} are not those {self.label} was opened with: open it "
                "again to amend it."
            )

    def _alike(self, table: SchemaTable, was: Mapping[str, Any], sent: Mapping[str, Any]) -> bool:
        """Whether every cell the sheets show of a row holds what it opened with."""
        return all(
            _entered(sent.get(column.name)) == _entered(was.get(column.name))
            for column in table.own_inputs
            if column.index != "numbered" and (table.name, column.name) not in self.hidden
        )

    def _cells(
        self,
        table: SchemaTable,
        key: str | None,
        stored: Mapping[str, Any],
        now: Mapping[str, Any],
        was: Mapping[str, Any],
        sent: Mapping[str, Any],
    ) -> dict[str, Any]:
        """The cells of a row the amendment changes, by column, each by its value after: the
        *stored* row, *now* the values the sheets send for it, *was* and *sent* its cells as it
        was opened and as it is sent. One the sheets hide is left alone, and one they did not
        show before is written as a save would write it, whatever was entered."""
        changed: dict[str, Any] = {}
        for column in table.own_inputs:
            named = (table.name, column.name)
            # Haute's own are the quote's whatever the sheets hide.
            whole = kept_whole(*named)
            if column.index or (not whole and named in self.hidden):
                continue
            appeared = not whole and named in self.was_hidden
            if not appeared and _entered(sent.get(column.name)) == _entered(was.get(column.name)):
                continue
            before, after = stored.get(column.name), now.get(column.name)
            if after != before:
                changed[column.name] = after
                self._change(table, key, column, before, after)
            elif not appeared:
                continue
            self._check(table, key, column, after)
        return changed

    def _add(self, table: SchemaTable, index: SchemaColumn, row: Mapping[str, Any]) -> None:
        key = row_key(row[index.name])
        self.changes.append({"table": table.name, "row": key, "added": self._whole(table, row)})
        for column in table.own_inputs:
            if not column.index and (table.name, column.name) not in self.hidden:
                self._check(table, key, column, row.get(column.name))

    def _change(
        self, table: SchemaTable, key: str | None, column: SchemaColumn, before: Any, after: Any
    ) -> None:
        self.changes.append(
            {
                "table": table.name,
                "row": key,
                "column": column.name,
                "before": _json(before),
                "after": _json(after),
            }
        )

    def _whole(self, table: SchemaTable, row: Mapping[str, Any]) -> dict[str, Any]:
        """All a *row* holds but its quote's identity, by column, the store's columns the form no
        longer holds among them."""
        assert table.index is not None
        aside = (self.form.reference, QUOTE_OPTION, table.index.name)
        held = {name: _json(value) for name, value in row.items() if name not in aside}
        return {name: value for name, value in held.items() if value is not None}

    def _check(self, table: SchemaTable, key: str | None, column: SchemaColumn, value: Any) -> None:
        for kind in broken_rules(column, value):
            rows = self.broken.setdefault((kind, table.name, column.name), [])
            if key is not None:
                rows.append(key)

    def refuse_broken(self) -> None:
        """Refuse an amendment whose values break a rule of their columns, naming each."""
        failing = [
            check_text(self.form, Check(kind, table, column, passed=False, rows=tuple(rows)))
            for (kind, table, column), rows in self.broken.items()
        ]
        if failing:
            raise QuoteNotReadyError(
                f"{self.label} cannot be amended so: " + "; ".join(failing) + ".", failing=failing
            )


def _matched(
    index: SchemaColumn,
    rows: Sequence[tuple[int, Mapping[str, Any]]],
    sheet: Sequence[Mapping[str, Any]],
    on_sheet: Collection[str],
) -> list[str | None]:
    """The stored row each of *rows*, each with its place on the *sheet*, is, by its key: the one
    it says it is; else, where the *index* is typed or of values, the one of the value it holds
    that no row says it is; None for a row added."""
    stands = [sheet[place - 1].get(ROW_KEY) for place, _ in rows]
    taken = {key for key in stands if key is not None}
    if index.index == "numbered":
        return stands
    for at, (_, row) in enumerate(rows):
        key = row_key(row[index.name])
        if stands[at] is None and key in on_sheet and key not in taken:
            stands[at] = key
            taken.add(key)
    return stands


def _in_order(moved: Sequence[tuple[Any, Any]], keys: Collection[Any]) -> Iterator[tuple[Any, Any]]:
    """*moved*, each row's key and the key it takes, as steps that each take a key no row holds
    by then: a row waits for the one holding its key to leave it, and one of a ring of them goes
    by way of a key none of *keys* is."""
    waiting = dict(moved)
    follows = {new: old for old, new in moved}
    ready = [old for old, new in moved if new not in waiting]
    while waiting:
        while ready:
            old = ready.pop()
            yield old, waiting.pop(old)
            if follows.get(old) in waiting:
                ready.append(follows[old])
        if waiting:
            old = next(iter(waiting))
            spare = _spare(old, keys)
            yield old, spare
            waiting[spare] = waiting.pop(old)
            follows[waiting[spare]] = spare
            ready.append(follows[old])


def _spare(like: Any, keys: Collection[Any]) -> Any:
    """A key none of *keys* is, of the kind of *like*, for a row between two others."""
    numbers = itertools.count(1)
    if isinstance(like, str):
        return next(key for number in numbers if (key := f"~{number}") not in keys)
    return next(-number for number in numbers if -number not in keys)


def write(
    connection: Connection,
    table: Table,
    index: str | None,
    quote: Sequence[ColumnElement[bool]],
    writes: TableWrites,
) -> None:
    """Write *writes* to the store's *table*, of the rows *quote* picks: the cells changed under
    the keys the rows had, then the rows moved, and the rows added once their keys are free."""
    key = None if index is None else table.c[index]
    if writes.removed:
        assert key is not None
        gone = delete(table).where(*quote, key == bindparam("gone"))
        connection.execute(gone, [{"gone": held} for held in writes.removed])
    for held, changed in writes.cells:
        row = quote if key is None else [*quote, key == held]
        connection.execute(update(table).where(*row).values(**changed))
    if writes.moved:
        assert key is not None and index is not None
        step = update(table).where(*quote, key == bindparam("old"))
        steps = [{"old": old, "new": new} for old, new in writes.moved]
        connection.execute(step.values({index: bindparam("new")}), steps)
    if writes.added:
        connection.execute(insert(table), writes.added)
