"""What an amendment changes of a quote (specs/workbench, Amend).

An amendment sends the sheets back as they were opened, with its details changed.
:func:`amended` compares them with the rows stored, once, and gives the one list of changes that
the amendment is checked by and remembered by. A row of a many-row table is told by its stored
index, which the sheets carry with it (:data:`haute._quote_store._rows.ROW_KEY`), so one taken off
the top of a numbered table is one row off and not every row changed. A quote given a new price is
written whole, as a save writes it; for one that keeps the price it has, :func:`write` writes the
changes and no other cell, a row that takes another index moved rather than written again, so all
the store holds of that price stays, what the form no longer holds of it too.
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
    FormSpec,
    SchemaColumn,
    SchemaTable,
    cancels,
    kept_whole,
    managed_details,
    renewal_details,
)
from haute._workbench_tables import holds_typed, index_number, numbered_value, preset_rows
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

    @property
    def rearranged(self) -> bool:
        """Whether the table is left with other rows, or one of its rows under another index."""
        return bool(self.removed or self.moved or self.added)


@dataclass(frozen=True, slots=True)
class Amended:
    """An amendment worked out: its *changes* as the history keeps them, in the form's order;
    each cell it leaves out that holds a value, which a quote written whole is *cleared* of, a
    change too; what each table's *writes* are where the quote keeps the price it has, and each row
    those leave *numbered*, known by its line and no more by what its index held before it was
    numbered, a change too; and whether it *keeps* each priced row, so that price is still of the
    rows it would be left with."""

    changes: list[Change]
    cleared: list[Change]
    numbered: list[Change]
    writes: dict[str, TableWrites]
    keeps: bool


def amended(
    form: FormSpec,
    label: str,
    renews: bool,
    rows: Mapping[str, Rows],
    values: Values,
    kept: KeptColumns,
) -> Amended:
    """The amendment *values*, sent back from the sheets the quote *label*, which *renews* or
    not, was opened to amend on, makes of its stored *rows*, whatever they hold of what the app
    sets and Haute works out. Refused, with nothing to write, when it holds a changed value that
    is not its column's or breaks a rule of it, or changes nothing."""
    opened, _ = cells(form, rows, kept, keyed=True)
    sent = {
        **values,
        QUOTE_DETAILS_NAME: [_details(form, renews, opened, values)],
        TRANSACTION_NAME: [_transaction(opened, values)],
    }
    shown = visibility(form, sent)
    comparison = _Comparison(
        form=form,
        label=label,
        was_left_out=visibility(form, opened).left_out,
        left_out=shown.left_out,
        hidden=shown.hidden,
        cancelled=cancels(sent),
    )
    [details] = rows[QUOTE_DETAILS_NAME]
    identity = (details[form.reference], int(details[QUOTE_OPTION]))
    typed = input_rows(form, sent, identity, kept)
    places = sheet_places(form, sent)
    writes: dict[str, TableWrites] = {}
    for table in form.data_schema.tables:
        if not table.has_inputs:
            continue
        name = table.name
        held, now = rows.get(name, []), typed[name]
        before, asked = opened.get(name, []), sent.get(name) or []
        if table.rows == "one":
            writes[name] = comparison.one_row(table, held, now[0], before, asked)
        else:
            writes[name] = comparison.many_rows(table, held, now, places[name], before, asked)
    comparison.refuse_broken()
    if not comparison.changes:
        raise QuoteStoreError(f"Nothing of {label} has changed, so there is nothing to amend.")
    keeps = not any(
        table.has_outputs and writes[table.name].rearranged
        for table in form.data_schema.tables
        if table.has_inputs
    )
    return Amended(comparison.changes, comparison.cleared, comparison.numbered, writes, keeps)


def _details(form: FormSpec, renews: bool, opened: Values, values: Values) -> dict[str, Any]:
    """The ``quote_details`` row an amendment sends, what no write takes from a page as it was
    opened: what the app sets, the quote's name, and that one that *renews* is a renewal."""
    [held] = opened.get(QUOTE_DETAILS_NAME) or [{}]
    sent = next(iter(values.get(QUOTE_DETAILS_NAME) or []), {})
    aside = {*managed_details(form.reference), "quote_name", *renewal_details(renews)}
    return {
        **{name: cell for name, cell in sent.items() if name not in aside},
        **{name: cell for name, cell in held.items() if name in aside},
    }


def _transaction(opened: Values, values: Values) -> dict[str, Any]:
    """The ``transaction_details`` row an amendment sends, Haute's columns of it, none of which
    is typed on a quote, as they were opened."""
    held, sent = (next(iter(each.get(TRANSACTION_NAME) or []), {}) for each in (opened, values))
    return {
        **{name: cell for name, cell in sent.items() if name not in HAUTE_NAMES},
        **{name: cell for name, cell in held.items() if name in HAUTE_NAMES},
    }


def _entered(cell: Any) -> str | bool | None:
    """A *cell* as entered: its text without the spaces around it, a tick, or None for a box
    unticked and for nothing."""
    if not holds_typed(cell):
        return None
    return trim_typed(cell) if isinstance(cell, str) else True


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
    #: The input columns the quote leaves out for the values stored, and for those sent; and
    #: those the sheets hide for these, some of which it holds all the same.
    was_left_out: Collection[tuple[str, str]]
    left_out: Collection[tuple[str, str]]
    hidden: Collection[tuple[str, str]]
    #: Whether the quote is a cancellation, which gains no row of a value allowed since.
    cancelled: bool
    changes: list[Change] = field(default_factory=list)
    cleared: list[Change] = field(default_factory=list)
    numbered: list[Change] = field(default_factory=list)
    broken: dict[tuple[CheckKind, str, str], list[str]] = field(default_factory=dict)

    def one_row(
        self, table: SchemaTable, held: Rows, now: Mapping[str, Any], before: Any, asked: Any
    ) -> TableWrites:
        """What is written of a one-row *table*: its row's cells changed, or the row *now* where
        the store *held* none."""
        stored = held[0] if held else {}
        changed = self._cells(
            table, None, stored, now, next(iter(before), {}), next(iter(asked), {})
        )
        if not changed:
            return TableWrites()
        if not held:
            return TableWrites(added=[dict(now)])
        return TableWrites(cells=[(None, changed)])

    def many_rows(
        self,
        table: SchemaTable,
        held: Rows,
        now: Rows,
        places: Sequence[int],
        before: Any,
        asked: Any,
    ) -> TableWrites:
        """What is written of a many-row *table*. *now* are the rows the sheets send, each at its
        place of *places*, *before* and *asked* the sheets' as they were opened and as they are
        sent."""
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
        in_place = len(rows) == len(on_sheet) and all(
            key is not None and on_sheet[key][0] == place
            for (place, _), key in zip(rows, stands, strict=True)
        )
        written = TableWrites()
        moved: list[tuple[Any, Any]] = []
        for (place, row), key in zip(rows, stands, strict=True):
            if key is None:
                if index.index == "values" and not _typed_in(table, sheet[place - 1]):
                    # The row of a value allowed since the quote was saved, left blank.
                    continue
                self._add(table, index, row)
                written.added.append(row)
                continue
            _, stored = on_sheet[key]
            sent, was = sheet[place - 1], opened[key]
            old = stored[index.name]
            new = old
            if index.index == "numbered":
                # One still known by what the index held before it was numbered opens below those
                # known by their lines: so it is known by its own once the table's rows are not
                # those it had, each in its place. One that shows nothing holds that alone.
                named = index_number(old) is None
                if not in_place and not (named and row is stored):
                    new = numbered_value(index, place)
                    if named:
                        self.numbered.append(_change(table, key, index, old, new))
            elif _entered(sent.get(index.name)) != _entered(was.get(index.name)):
                new = row[index.name]
                if new != old:
                    self.changes.append(_change(table, key, index, old, new))
            changed = {} if row is stored else self._cells(table, key, stored, row, was, sent)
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
        # A row the form no longer allows opened on no sheet, and stays as it is.
        keys = {row[index.name] for row in (*held, *written.added)} | {new for _, new in moved}
        written.moved = list(_in_order(moved, keys))
        return written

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
        """Whether every cell the quote holds of a row holds what it opened with."""
        return all(
            _entered(sent.get(column.name)) == _entered(was.get(column.name))
            for column in table.own_inputs
            if column.index != "numbered" and (table.name, column.name) not in self.left_out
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
        was opened and as it is sent. One the quote leaves out is no change of it, and one it left
        out before is written as a save would write it, whatever was entered."""
        changed: dict[str, Any] = {}
        for column in table.own_inputs:
            named = (table.name, column.name)
            # Haute's own are the quote's whatever the sheets hide.
            whole = kept_whole(*named)
            if column.index:
                continue
            if not whole and named in self.left_out:
                if stored.get(column.name) is not None:
                    self.cleared.append(_change(table, key, column, stored[column.name], None))
                continue
            appeared = not whole and named in self.was_left_out
            if not appeared and _entered(sent.get(column.name)) == _entered(was.get(column.name)):
                continue
            before, after = stored.get(column.name), now.get(column.name)
            if after != before:
                changed[column.name] = after
                self.changes.append(_change(table, key, column, before, after))
            elif not appeared:
                continue
            self._check(table, key, column, after)
        return changed

    def _add(self, table: SchemaTable, index: SchemaColumn, row: Mapping[str, Any]) -> None:
        key = row_key(row[index.name])
        self.changes.append({"table": table.name, "row": key, "added": self._whole(table, row)})
        for column in table.own_inputs:
            if not column.index:
                self._check(table, key, column, row.get(column.name))

    def _whole(self, table: SchemaTable, row: Mapping[str, Any]) -> dict[str, Any]:
        """All a *row* holds but its quote's identity, by column, the store's columns the form no
        longer holds among them."""
        assert table.index is not None
        aside = (self.form.reference, QUOTE_OPTION, table.index.name)
        held = {name: _json(value) for name, value in row.items() if name not in aside}
        return {name: value for name, value in held.items() if value is not None}

    def _check(self, table: SchemaTable, key: str | None, column: SchemaColumn, value: Any) -> None:
        if not kept_whole(table.name, column.name) and (table.name, column.name) in self.hidden:
            # Nobody can reach it on the sheets to put it right.
            return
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


def _change(
    table: SchemaTable, key: str | None, column: SchemaColumn, before: Any, after: Any
) -> Change:
    return {
        "table": table.name,
        "row": key,
        "column": column.name,
        "before": _json(before),
        "after": _json(after),
    }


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
