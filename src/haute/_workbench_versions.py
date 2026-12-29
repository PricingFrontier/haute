"""An MTA as the policy it changes and what is typed on it, and the policy with some of its term's
MTAs made and not the others (specs/workbench, *An MTA is its policy and what is typed on it*).

A policy holds more than the sheets of an MTA of it show: a box it holds nothing in looks like one
it holds unticked, a row of it can show nothing, and what a condition hides is not there to be seen.
So what an MTA holds is never read off its sheets alone. It is what the version of the policy it
changes holds, but for what is typed on them (:func:`mta_rows`): with nothing typed it is its
policy, whatever has been shown, hidden or taken from the form since that was sold. A cancellation,
on whose sheets nothing of the policy is typed, holds the version it changes and no other
(:func:`_cancelled`). Everything that prices, compares, keeps or writes a change reads it so
(:func:`entry_request`).

A term keeps the whole policy as its bound quote and each MTA left it, every one made from the one
before. What was typed on an MTA is then how its version differs from that one as the MTA's sheets
would leave it with nothing typed; and the policy as any of them would leave it is the bound quote
with what was typed on them alone, in the order they were made (:class:`Versions`). One made later
is over what an earlier one changed, and all of them together are the newest version.

A row is followed from version to version by its index's value or, in a numbered table, by which
row of the version before it is (:func:`haute._workbench_differences.matched`), there as a line of
the sheet, the blank ones followed too, so that each has the number of the line it would be on. A
change to a row the policy does not hold yet is none to it; of rows that all hold the same, the one
changed is one the policy does hold.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Collection, Hashable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, NamedTuple

from haute._workbench_differences import (
    Compared,
    Matched,
    Row,
    compared_tables,
    held_text,
    matched,
)
from haute._workbench_form import (
    PREVIOUS_KEY,
    TRANSACTION_TYPE,
    FormSpec,
    SchemaColumn,
    SchemaTable,
    entry_details,
    entry_type,
    kept_whole,
    managed_details,
)
from haute._workbench_tables import (
    RowGapsError,
    cell_said,
    emptied_rows,
    holds_typed,
    key_text,
    numbered_places,
    numbered_value,
    preset_rows,
    quote_request,
    quote_request_rows,
    sample_quote,
    sheet_values,
    typed_cell,
    unplaced_rows,
    version_in_request,
)
from haute._workbench_transaction import TRANSACTION_NAME
from haute._workbench_visibility import visibility

#: A row's cells as the sheets hold them, by column name.
_Cells = Mapping[str, str | bool]
#: Columns by name.
_Names = Collection[str]
#: Which row of its table one is, in every version of a term.
_Name = Hashable
_Rows = Mapping[_Name, Row]
#: Beside a row's columns while rows are matched: ``True`` where it is no row, else nothing. No
#: column has this name.
_GONE = "$gone"


# ── What an MTA holds ───────────────────────────────────────────────────────


def entry_request(
    form: FormSpec, values: Mapping[str, Any], previous: Mapping[str, Any] | None
) -> dict[str, Any]:
    """The request that prices an entry whose sheets hold *values*, a change's with the version it
    changes, *previous* as a request holds it, under :data:`PREVIOUS_KEY`: what they send
    (:func:`haute._workbench_tables.quote_request`), but an MTA's its policy with what is typed on
    them (:func:`mta_rows`), and a cancellation's its policy (:func:`_cancelled`)."""
    if previous is None:
        return quote_request(form, values)
    kind = entry_type(entry_details(values).get(TRANSACTION_TYPE))
    if kind == "mta":
        request, _ = mta_rows(form, values, previous["inputs"])
    elif kind == "cancellation":
        request = _cancelled(form, values, previous["inputs"])
    else:
        request = quote_request(form, values)
    return {**request, PREVIOUS_KEY: previous}


def sample_request(spec: FormSpec) -> dict[str, Any]:
    """The request Preview prices *spec*'s sample by, that of the entry it is
    (:func:`entry_request`): empty while nothing is typed in it."""
    sample = sample_quote(spec)
    if not sample or spec.previous is None:
        return sample
    return entry_request(spec, spec.sample, version_in_request(spec, spec.previous))


def opening_cells(form: FormSpec, version: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """What the sheets hold of *version*, an entry's request, as a change of it is made, by table
    name: all it holds, whatever its own sheets showed of that, each row of a numbered table in its
    place, as the quote store opens a change of one it keeps (``_quote_store._rows.cells``), and
    refused as that refuses one, its rows further apart than a sheet takes
    (:class:`haute._workbench_tables.RowGapsError`)."""
    held = sheet_values(form, version)
    for table in form.data_schema.tables:
        index, rows = table.index, held[table.name]
        if rows and index is not None and index.index == "numbered":
            keys = [row.get(index.name) for row in version[table.name]]
            places = numbered_places(table, index, keys)
            held[table.name] = [{} if place is None else rows[place] for place in places]
    return {name: rows for name, rows in held.items() if rows}


def mta_rows(
    form: FormSpec,
    values: Mapping[str, Any],
    policy: Mapping[str, Any],
    *,
    carried: Callable[[_Cells], bool] | None = None,
) -> tuple[dict[str, Any], dict[str, list[int]]]:
    """The request of an MTA whose sheets hold *values*, of the version of a policy whose inputs
    are *policy* as a request holds them, and each many-row table's rows' numbers on the sheet: as
    :func:`haute._workbench_tables.quote_request_rows` gives a quote's, with a row *carried* says
    holds something the sheets do not show.

    Each row of the policy that is still on the sheets is as the policy holds it but for what is
    typed on it (:meth:`_PolicyTable.with_typed`). Any other is one the MTA adds, as on a quote;
    but the row the sheets give a value the policy has none for is none until something is typed
    in it. What the app sets of an entry, and all of ``transaction_details``, is the MTA's own."""
    request, numbers = quote_request_rows(form, values, carried=carried)
    tables = _policy_tables(form)
    held = {table.name: table.compared.rows_in(policy) for table in tables}
    sheets = _untyped(form, held)
    then, now = _left_out(form, sheets), _left_out(form, values)
    for table in tables:
        name = table.name
        typing = _Typing(table, held[name], sheets[name], then[name], now[name])
        lines = list(enumerate(preset_rows(table.schema, values.get(name) or []), 1))
        sent = request.pop(name, None)
        if table.compared.key is None:
            row = {**table.own(sent), **(typing.changed_row(0, lines[0][1] if lines else {}) or {})}
            if row:
                request[name] = row
            continue
        as_sent = dict(zip(numbers.pop(name, ()), sent or (), strict=True))
        rows = typing.sheet_rows(lines, as_sent, carried)
        if rows:
            request[name], numbers[name] = list(rows.values()), list(rows)
    return request, numbers


def _cancelled(
    form: FormSpec, values: Mapping[str, Any], policy: Mapping[str, Any]
) -> dict[str, Any]:
    """The request of a cancellation whose sheets hold *values*, of the version of a policy whose
    inputs are *policy* as a request holds them: all of that, whatever they show, as nothing on
    them but the cancellation itself is typed. What the app sets of an entry, and all of
    ``transaction_details``, is the cancellation's own."""
    request = quote_request(form, values)
    for table in _policy_tables(form):
        sent = request.pop(table.name, None)
        rows = [table.as_held(row) for row in table.compared.rows_in(policy)]
        if table.compared.key is not None:
            if rows:
                request[table.name] = rows
        elif row := {**table.own(sent), **rows[0]}:
            request[table.name] = row
    return request


def _untyped(
    form: FormSpec, policy: Mapping[str, Sequence[Row]]
) -> dict[str, list[dict[str, Any]]]:
    """What the sheets of an MTA hold with nothing typed on them, of one that changes a *policy*,
    its rows by table."""
    return {**sheet_values(form, policy), TRANSACTION_NAME: [{TRANSACTION_TYPE: "mta"}]}


def _left_out(form: FormSpec, values: Mapping[str, Any]) -> dict[str, frozenset[str]]:
    """The columns of each table that an entry whose sheets hold *values* leaves out for them."""
    left_out = visibility(form, values).left_out
    return {
        table.name: frozenset(
            column
            for of, column in left_out
            if of == table.name and not kept_whole(table.name, column)
        )
        for table in form.data_schema.tables
    }


@dataclass(frozen=True, slots=True)
class _PolicyTable:
    """A table that holds a policy, and what a row of it holds on an MTA."""

    compared: Compared
    schema: SchemaTable
    #: Those of its columns an MTA can change (:attr:`Compared.columns`).
    columns: tuple[SchemaColumn, ...]

    @property
    def name(self) -> str:
        return self.compared.name

    def holds(self, column: str) -> bool:
        """Whether *column* is one an MTA can change."""
        return column in self.compared.columns

    def own(self, sent: Row | None) -> dict[str, Any]:
        """What a change holds of its own in a one-row table, of what its sheets *sent*: what the
        app sets of an entry, which no version of the policy gives it."""
        return {name: value for name, value in (sent or {}).items() if not self.holds(name)}

    def as_held(self, row: Row) -> dict[str, Any]:
        """All that *row*, one of the policy's, holds, as a request of the policy holds it."""
        key, values = self.compared.key, self.values(row, {}, (), ())
        return values if key is None else {key: row.get(key), **values}

    def shows(self, row: Row, left_out: _Names = ()) -> bool:
        """Whether anything typed shows on *row* on sheets that leave out *left_out*: what makes
        a line of a numbered table a row, as on a quote."""
        return any(
            holds_typed(row.get(name)) for name in self.compared.columns if name not in left_out
        )

    def typed(self, cells: _Cells, line: _Cells, left_out: _Names) -> dict[str, Any]:
        """What is typed on *line*, which shows a row the policy's sheets show as *cells*: what
        each cell that says something else than that one says, but in a column *left_out*, which
        holds nothing typed."""
        typed: dict[str, Any] = {}
        for column in self.columns:
            name = column.name
            if name in left_out or line.get(name) == cells.get(name):
                continue
            says = typed_cell(column, line.get(name))
            if not _same(says, typed_cell(column, cells.get(name))):
                typed[name] = says
        return typed

    def values(self, held: Row, typed: Row, then: _Names, now: _Names) -> dict[str, Any]:
        """What *held*, a row of a policy whose sheets leave out *then*, holds with what is *typed*
        on it, on sheets that leave out *now*: of each column that holds something, by its name.

        One hidden by what is typed holds nothing, and a box brought into view by it is unticked,
        both as on a quote; and so is every box of a one-row table the policy holds nothing in, as
        what is typed there first is what makes its row."""
        if self.compared.key is None and all(held.get(n) is None for n in self.compared.columns):
            if not any(map(holds_typed, typed.values())):
                return {}
            then = self.compared.columns
        values: dict[str, Any] = {}
        for column in self.columns:
            name, value = column.name, held.get(column.name)
            if name in typed:
                value = typed[name]
            elif name in now and name not in then:
                value = None
            elif value is None and column.type == "bool" and name in then and name not in now:
                value = False
            if value is not None:
                values[name] = value
        return values

    def with_typed(self, held: Row, typed: Row, then: _Names, now: _Names) -> dict[str, Any] | None:
        """*held* with what is *typed* on it (:meth:`values`), as a request holds a row, but for
        its number (:meth:`numbered`): None where it is no row, as a line of a numbered table is
        that was blank or that nothing shows on now that did, as on a quote."""
        values = self.values(held, typed, then, now)
        if self.compared.numbered:
            # What a version holds where a condition added since hides it was typed all the same.
            hidden = [name for name in now if name not in typed]
            return None if self._gone(held, values, then, hidden) else values
        key = self.compared.key
        return values if key is None else {key: held.get(key), **values}

    def _gone(self, held: Row, values: Row, then: _Names, now: _Names) -> bool:
        """Whether *held*, a line of a numbered table, is no row where it is left with *values*."""
        shown = self.shows(held, then) and not self.shows(values, now)
        return not held or not values or shown

    def matched(
        self, held: Sequence[Row], rows: Sequence[Row], then: _Names, now: _Names
    ) -> Matched:
        """Which of *held*, a numbered table's rows of a policy whose sheets leave out *then*, each
        of *rows* is: the lines of an MTA of it whose sheets leave out *now*, or the rows it left.
        They are matched as What changed matches rows
        (:func:`haute._workbench_differences.matched`), but each as the MTA's sheets leave it with
        nothing typed on it.

        So a line is told the same before the MTA is saved, while it still holds what its sheets
        hide, as once it is opened again, when it doesn't. A row that they leave none is not on
        them then, so a line that is there is that row only where both hold something hidden."""

        def left(row: Row) -> Row:
            values = self.values(row, {}, then, now)
            # It fills that, so the next come in its place is not taken for it, as it is for a row
            # that fills nothing (:func:`haute._workbench_differences.matched`).
            return {**values, _GONE: True} if self._gone(row, values, then, now) else values

        columns = (*self.compared.columns, _GONE)
        return matched(
            replace(self.compared, columns=columns), [*map(left, held)], [*map(left, rows)]
        )

    def numbered(self, row: Row, number: int) -> Row:
        """*row* as the one at *number*, which the index of a numbered table holds."""
        index = self.schema.index
        if index is None or not self.compared.numbered:
            return row
        return {index.name: numbered_value(index, number), **row}


def _policy_tables(form: FormSpec) -> list[_PolicyTable]:
    """The tables of *form* that hold a policy, in its order."""
    named = {table.name: table for table in form.data_schema.tables}
    return [
        _PolicyTable(
            table,
            named[table.name],
            tuple(each for each in named[table.name].inputs if each.name in table.columns),
        )
        for table in compared_tables(form, leaving=managed_details(form.reference))
    ]


@dataclass(frozen=True, slots=True)
class _Typing:
    """What is typed on an MTA in one table of the policy it changes."""

    table: _PolicyTable
    #: The policy's rows, and the cells each is on its sheets.
    held: Sequence[Row]
    cells: Sequence[_Cells]
    #: The columns the sheets leave out with nothing typed on them, and with what is.
    then: _Names
    now: _Names

    def changed_row(self, place: int, line: _Cells) -> Row | None:
        """The policy's row at *place* with what is typed on *line*, which shows it."""
        typed = self.table.typed(self.cells[place], line, self.now)
        return self.table.with_typed(self.held[place], typed, self.then, self.now)

    def sheet_rows(
        self,
        lines: Sequence[tuple[int, _Cells]],
        as_sent: Mapping[int, Row],
        carried: Callable[[_Cells], bool] | None,
    ) -> dict[int, Row]:
        """The MTA's rows of a many-row table by their numbers on its sheet, of its *lines*, each
        with its number, and *as_sent*, the rows a quote's sheets would send of them."""
        index = self.table.schema.index
        assert index is not None
        places = self._places(index, lines)
        rows: dict[int, Row] = {}
        for number, line in lines:
            row = self.changed_row(places[number], line) if number in places else None
            if row is not None:
                rows[number] = self.table.numbered(row, number)
            elif number in as_sent and (
                index.index != "values"
                or self.table.shows(as_sent[number])
                or (carried is not None and carried(line))
            ):
                rows[number] = as_sent[number]
        return rows

    def _places(self, index: SchemaColumn, lines: Sequence[tuple[int, _Cells]]) -> dict[int, int]:
        """The place of the policy's row each of *lines* shows, by the line's number: told by its
        index, or in a numbered table, where one taken off moves those below it, by what the two
        say (:meth:`_PolicyTable.matched`), a line that says nothing being none."""
        if not self.table.compared.numbered:
            held = {key_text(row.get(index.name)): place for place, row in enumerate(self.held)}
            keys = {number: typed_cell(index, line.get(index.name)) for number, line in lines}
            return {
                number: held[key_text(key)]
                for number, key in keys.items()
                if key is not None and key_text(key) in held
            }

        def says(cells: _Cells) -> Row:
            return {
                column.name: typed_cell(column, cell)
                for column in self.table.columns
                if cell_said(cell := cells.get(column.name))
            }

        said = [(number, row) for number, line in lines if (row := says(line))]
        same = self.table.matched(
            [*map(says, self.cells)], [row for _, row in said], self.then, self.now
        )
        return {said[new][0]: old for old, new in same.pairs if old is not None and new is not None}


def _same(value: Any, other: Any) -> bool:
    """Whether two values are one: a tick is no number."""
    return bool(value == other) and isinstance(value, bool) == isinstance(other, bool)


# ── The policy with some of its MTAs made ───────────────────────────────────


class UnknownPolicyError(ValueError):
    """The policy with some MTAs made and not the others is not known, saying why."""


class _Changed(NamedTuple):
    """A row an MTA is made on, *held* where the sheets leave out *then*, and what it *typed*."""

    held: Row
    typed: Row
    then: _Names


class Versions:
    """The versions of a policy's term, in the order they were made, the bound quote's first, each
    as the inputs a request holds: :class:`UnknownPolicyError` where the rows of one are further
    apart than a sheet takes."""

    def __init__(self, form: FormSpec, inputs: Sequence[Mapping[str, Any]]) -> None:
        self._form = form
        tables = _policy_tables(form)
        versions = [
            {table.name: table.compared.rows_in(each) for table in tables} for each in inputs
        ]
        #: The columns the sheets of an MTA of each leave out with nothing typed on them.
        self._left_out = [_left_out(form, _untyped(form, version)) for version in versions]
        self._tables = [
            _Followed(
                table,
                [version[table.name] for version in versions],
                [left_out[table.name] for left_out in self._left_out],
            )
            for table in tables
        ]
        #: By each version, the rows of it the form leaves nothing of, on whose lines nothing is.
        self._emptied = [emptied_rows(form, each) for each in inputs]

    def holding(self, made: Collection[int]) -> dict[str, Any]:
        """The policy's inputs, by table, with the MTAs whose versions are at *made* and no
        other, the first being at 1: :class:`UnknownPolicyError` where which rows it would hold
        can be read in more than one way, or it holds one the form's sheets have no place for."""
        places = sorted(made)
        # With every one up to some MTA made, it is the version that one left.
        at = sum(place == number for number, place in enumerate(places, 1))
        rows: Sequence[_Rows] = [followed.versions[at] for followed in self._tables]
        left_out: Mapping[str, _Names] = self._left_out[at]
        for place in places[at:]:
            rows, left_out = self._with(place, rows, left_out)
        held = {
            followed.table.name: followed.sent(of)
            for followed, of in zip(self._tables, rows, strict=True)
        }
        # Nothing on their lines says which of those it would hold: each in a version it is made of.
        emptied = (row for number in (at, *places[at:]) for row in self._emptied[number])
        unplaced = [*unplaced_rows(self._form, held, "mta"), *dict.fromkeys(emptied)]
        if unplaced:
            raise UnknownPolicyError(
                f"the policy held {', '.join(unplaced)} before, which the form no longer allows"
            )
        return held

    def _with(
        self, place: int, rows: Sequence[_Rows], then: Mapping[str, _Names]
    ) -> tuple[list[_Rows], Mapping[str, _Names]]:
        """*rows*, a policy's by table, whose sheets leave out *then*, with what was typed on the
        MTA whose version is at *place*, and what the sheets leave out with it."""
        changed = [
            followed.changed(place, of, then[followed.table.name])
            for followed, of in zip(self._tables, rows, strict=True)
        ]
        sheets = {
            followed.table.name: [{**each.held, **each.typed} for each in of.values()]
            for followed, of in zip(self._tables, changed, strict=True)
        }
        now = _left_out(self._form, _untyped(self._form, sheets))
        after: list[_Rows] = []
        for followed, of in zip(self._tables, changed, strict=True):
            table = followed.table
            hidden = now[table.name]
            # What was typed where it shows, but on a form that hides it here only since.
            unseen = hidden - self._left_out[place][table.name]
            made = {
                name: table.with_typed(
                    each.held,
                    {n: value for n, value in each.typed.items() if n not in unseen},
                    each.then,
                    hidden,
                )
                for name, each in of.items()
            }
            after.append(followed.left(made))
        return after, now


class _Followed:
    """A table's rows in each version of a term, by a name each keeps in all of them, and what was
    typed on them on each MTA. A numbered table's are the lines of its sheet, one left blank a row
    that holds nothing, as a row's number is that of its line."""

    def __init__(
        self,
        table: _PolicyTable,
        versions: Sequence[Sequence[Row]],
        left_out: Sequence[frozenset[str]],
    ) -> None:
        self.table = table
        self.versions: list[_Rows] = []
        self._left_out = left_out
        #: By each version, what was typed on the rows of the one before it, of those it was on;
        #: the names of those taken off; and of the lines taken off that were blank on the sheets of
        #: its MTA, which are there still where they are not, a row that those hid being on one.
        self._typed: list[Mapping[_Name, Row]] = []
        self._taken: list[frozenset[_Name]] = []
        self._cut: list[frozenset[_Name]] = []
        #: The row put on each line that was blank.
        self._put: dict[_Name, _Name] = {}
        #: By each version, the names of the rows that could as well be others of those before it.
        self._unsure: list[frozenset[_Name]] = []
        self._fresh = itertools.count()
        for at, rows in enumerate(versions):
            self._follow(at, self._lines(rows))

    def _lines(self, rows: Sequence[Row]) -> list[Row]:
        """*rows*, a version's, as :meth:`_PolicyTable.with_typed` gives one: no more than each
        holds of what an MTA can change, and its index where that is no number; a numbered table's
        on the lines of its sheet (:func:`haute._workbench_tables.numbered_places`)."""
        compared, index = self.table.compared, self.table.schema.index
        key = None if compared.numbered else compared.key
        names = compared.columns if key is None else (key, *compared.columns)
        held: list[Row] = [
            {name: row[name] for name in names if row.get(name) is not None} for row in rows
        ]
        if index is None or not compared.numbered:
            return held
        keys = [row.get(index.name) for row in rows]
        try:
            places = numbered_places(self.table.schema, index, keys)
        except RowGapsError as exc:
            raise UnknownPolicyError(str(exc).rstrip(".")) from None
        return [{} if place is None else held[place] for place in places]

    def _follow(self, at: int, rows: Sequence[Row]) -> None:
        """Adds *rows*, those of the version at *at*, each under the name of the row of the version
        before that it is, and what was typed on its MTA."""
        key, numbered = self.table.compared.key, self.table.compared.numbered
        before = self.versions[-1] if at else {}
        hidden = self._left_out[max(at - 1, 0)], self._left_out[at]
        # The version before as the sheets of the MTA would leave it with nothing typed: the lines
        # blank on them are those it left so and those whose rows they show nothing of.
        left = {name: self.table.values(row, {}, *hidden) for name, row in before.items()}
        blank = {
            name for name, row in before.items() if self.table.with_typed(row, {}, *hidden) is None
        }
        unsure = self._unsure[-1] if at else frozenset()
        version: Mapping[_Name, Row]
        if not numbered:
            version = {None if key is None else key_text(row.get(key)): row for row in rows}
        else:
            were = [name for name, row in before.items() if row]
            here = [place for place, row in enumerate(rows) if row]
            match = self.table.matched(
                [before[name] for name in were], [rows[place] for place in here], *hidden
            )
            same = {here[b]: were[a] for a, b in match.pairs if a is not None and b is not None}
            version = self._on_lines(before, rows, same, blank)
            named = [name for name, row in version.items() if row]
            unsure = unsure.union(
                (were[place] for place in match.unsure[0]),
                (named[place] for place in match.unsure[1]),
            )
        typed = {
            name: self._cells(row, version[name])
            for name, row in left.items()
            # Nothing is, on a line left blank.
            if name in version and (version[name] or not numbered)
        }
        gone = before.keys() - version.keys()
        self.versions.append(version)
        self._typed.append({name: cells for name, cells in typed.items() if cells})
        self._taken.append(frozenset(gone - blank))
        self._cut.append(frozenset(gone & blank))
        self._unsure.append(unsure)

    def _on_lines(
        self,
        before: _Rows,
        rows: Sequence[Row],
        same: Mapping[int, _Name],
        blank: Collection[_Name],
    ) -> dict[_Name, Row]:
        """*rows*, the lines of a numbered table's sheet in a version, by name: at each place in
        *same*, the row it is of the version *before*. Between two of those that are in both in
        that order, the lines are the ones that were *blank* there, one by one: where there are
        more lines than were, those still blank and then the first a row is put on."""
        lines, held = [*before], {*same.values()}
        order = {name: place for place, name in enumerate(lines)}
        ends = [(-1, -1)]
        for place in sorted(same):
            if order[same[place]] > ends[-1][0]:
                ends.append((order[same[place]], place))
        ends.append((len(lines), len(rows)))
        were: dict[int, _Name] = {}
        left: list[_Name] = []
        for (above, over), (below, under) in itertools.pairwise(ends):
            left = [n for n in lines[above + 1 : below] if n in blank and n not in held]
            free = [place for place in range(over + 1, under) if place not in same]
            on = sorted(sorted(free, key=lambda place: bool(rows[place]))[: len(left)])
            were.update(zip(on, left, strict=False))
            left = left[len(on) :]
        version: dict[_Name, Row] = {}
        for place, row in enumerate(rows):
            name = same.get(place, were.get(place) if not row else None)
            if name is None:
                name = next(self._fresh)
                if place in were:
                    self._put[were[place]] = name
            version[name] = row
        # Every line below a sheet's last row is blank, so those that were are there still.
        return {**version, **{name: {} for name in left}}

    def left(self, made: Mapping[_Name, Row | None]) -> _Rows:
        """The rows of a policy that an MTA leaves as those *made*: the line of one that is None is
        blank, unless a row is put on it."""
        return {
            name: row or {}
            for name, row in made.items()
            if row is not None or self._put.get(name) not in made
        }

    def sent(self, rows: _Rows) -> Any:
        """The table of a policy that holds *rows*, as a request holds it."""
        listed = enumerate(rows.values(), 1)
        if self.table.compared.key is None:
            return next(row for _, row in listed)
        return [self.table.numbered(row, number) for number, row in listed if row]

    def changed(self, at: int, rows: _Rows, then: _Names) -> dict[_Name, _Changed]:
        """*rows*, a policy's whose sheets leave out *then*, with what was typed on the MTA whose
        version is at *at*: each still there, and each it put on, in their order."""
        was, now = self.versions[at - 1], self.versions[at]
        typed, taken = self._typed[at], self._taken[at]
        numbered = self.table.compared.numbered
        # What it changed that *rows* does not hold as that version did.
        otherwise = [
            name
            for name, row in was.items()
            if (name in typed or name in taken) and self._moves(row, rows.get(name))
        ]
        if otherwise and numbered:
            rows, otherwise = self._alike(at, rows, otherwise)
        if not self._unsure[at].isdisjoint(otherwise):
            raise UnknownPolicyError(
                f"which rows of {self.table.name} an MTA changed cannot be told apart"
            )
        after: dict[_Name, _Changed] = {}
        for name, row in now.items():
            if name not in was:
                after[name] = _Changed(row, {}, self._left_out[at])
            elif name in rows:
                # A change to a row that another MTA hides is none, its line being blank.
                cells = {} if numbered and not rows[name] else typed.get(name, {})
                after[name] = _Changed(rows[name], cells, then)
        places = {name: (place, 0) for place, name in enumerate(now)}
        last = (-1, 0)
        for name, row in rows.items():
            put = None if row else self._put.get(name)
            if name in after:
                last = places[name]
            elif put in places:
                # A blank line that a row was put on, there only where that row is not.
                last = places[name] = places[put]
                if put not in after:
                    after[name] = _Changed(row, {}, then)
            elif name not in taken and (row or name not in self._cut[at]):
                # One that an MTA not among these took off is still there, below what it was below.
                last = places[name] = (last[0], last[1] + 1)
                after[name] = _Changed(row, {}, then)
        return {name: after[name] for name in sorted(after, key=places.__getitem__)}

    def _alike(self, at: int, rows: _Rows, otherwise: Sequence[_Name]) -> tuple[_Rows, list[_Name]]:
        """*rows* with each of those *otherwise* named for a row that held the same in the version
        before the one at *at*, that one with nothing typed on it and in *rows* as it was, where
        there is one; and the names left."""
        was, columns = self.versions[at - 1], self.table.compared.columns
        alike: dict[str, list[_Name]] = {}
        for name in reversed([name for name, row in was.items() if row]):
            touched = name in self._typed[at] or name in self._taken[at]
            if not touched and not self._moves(was[name], rows.get(name)):
                alike.setdefault(held_text(was[name], columns), []).append(name)
        named: dict[_Name, _Name] = {}
        left = []
        for name in otherwise:
            same = alike.get(held_text(was[name], columns))
            if same:
                other = same.pop()
                named[other], named[name] = name, other
            else:
                left.append(name)
        return {named.get(name, name): row for name, row in rows.items()}, left

    def _cells(self, before: Row, after: Row) -> dict[str, Any]:
        """What each column holding something else in *after* than in *before* holds there."""
        return {
            name: after.get(name)
            for name in self.table.compared.columns
            if not _same(before.get(name), after.get(name))
        }

    def _moves(self, before: Row, after: Row | None) -> bool:
        return after is None or bool(self._cells(before, after))
