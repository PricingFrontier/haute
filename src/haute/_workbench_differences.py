"""What an MTA changed: every input that differs between two versions of a policy
(specs/workbench).

Both are read as a request holds them, each table under its name. A many-row table's rows match
by their index (:func:`matched`). A numbered index is a row's place, which deleting a row above it
moves, so there two rows holding the same match first, in their order, and those left between
them by the most cells they share; two that share none are one row taken off and another added.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import TYPE_CHECKING, Any, Literal, TypeGuard

from pydantic import BaseModel, ConfigDict

from haute._workbench_form import QUOTE_DETAILS_NAME, FormSpec
from haute._workbench_tables import (
    cell_said,
    input_tables,
    key_text,
    request_columns,
    rows_numbered,
)
from haute._workbench_transaction import TRANSACTION_NAME

if TYPE_CHECKING:
    import numpy as np
    from numpy.typing import NDArray

#: A value as a request's JSON holds it.
Value = str | int | float | bool | None
Row = Mapping[str, Any]
#: How many pairs of rows are weighed by the cells they share: 2,000 rows against as many. More
#: left between two that match are matched in their order, and none of them surely.
_WEIGHED = 4_000_000


class ChangedInput(BaseModel):
    """One input that differs between two versions, or a row that only one of them has."""

    model_config = ConfigDict(extra="forbid")

    table: str
    #: The row by its index's value, as text; None in a one-row table.
    row: str | None
    change: Literal["changed", "added", "removed"]
    #: The column that differs, with both values; None for a whole row.
    column: str | None = None
    before: Value = None
    after: Value = None


def changed_inputs(
    form: FormSpec,
    before: Mapping[str, Any],
    after: Mapping[str, Any],
    *,
    leaving: Collection[str] = frozenset(),
) -> list[ChangedInput]:
    """Every input of *form* that differs from *before* to *after*, in the form's order: but
    those of ``transaction_details``, which each entry has its own of, and the columns of
    ``quote_details`` in *leaving*. A part that is not of its table's shape is left for the
    Workbench Input to refuse."""
    changed: list[ChangedInput] = []
    for table in compared_tables(form, leaving=leaving):
        was, now = table.rows_in(before), table.rows_in(after)
        for old, new in matched(table, was, now).pairs:
            if old is not None and new is not None:
                named = table.named(now[new])
                changed.extend(_cells(table.name, named, table.columns, was[old], now[new]))
            elif new is not None:
                added = table.named(now[new])
                changed.append(ChangedInput(table=table.name, row=added, change="added"))
            elif old is not None:
                gone = table.named(was[old])
                changed.append(ChangedInput(table=table.name, row=gone, change="removed"))
    return changed


@dataclass(frozen=True, slots=True)
class Compared:
    """A table two versions of a policy are compared in."""

    name: str
    #: What an MTA can change in it: a row's index is which row it is.
    columns: tuple[str, ...]
    #: Its index, None for a one-row table, and whether that is the row's place.
    key: str | None
    numbered: bool

    def rows_in(self, inputs: Mapping[str, Any]) -> list[Row]:
        """Its rows in *inputs*, a version's: always one of a one-row table. A part of another
        shape has none, and is the Workbench Input's to refuse. A numbered row that says nothing
        in any column (:func:`haute._workbench_tables.cell_said`) is none, as a blank line of a
        sheet is: the store keeps one whose columns the form has lost for what they hold."""
        part = inputs.get(self.name)
        if self.key is None:
            return [part if isinstance(part, Mapping) else {}]
        rows: list[Row] = part if _all_rows(part) else []
        if not self.numbered:
            return rows
        return [row for row in rows if any(cell_said(row.get(name)) for name in self.columns)]

    def named(self, row: Row) -> str | None:
        """*row* as an answer names it, by its index's value; None in a one-row table."""
        if self.key is None:
            return None
        index = row.get(self.key)
        return index if isinstance(index, str) else key_text(index)


def _all_rows(part: Any) -> TypeGuard[list[Row]]:
    """Whether *part* is a many-row table's rows."""
    return isinstance(part, list) and all(isinstance(row, Mapping) for row in part)


def compared_tables(form: FormSpec, *, leaving: Collection[str] = frozenset()) -> list[Compared]:
    """The tables of *form* that hold the policy, in its order: every input table but
    ``transaction_details``, which each entry has its own of, ``quote_details`` without the
    columns in *leaving*."""
    numbered = {
        table.name
        for table in form.data_schema.tables
        if table.index is not None and table.index.index == "numbered"
    }
    return [
        Compared(
            name=table.name,
            columns=tuple(
                column.name
                for column in request_columns(table)
                if column.name != table.key
                and not (table.name == QUOTE_DETAILS_NAME and column.name in leaving)
            ),
            key=table.key,
            numbered=table.name in numbered,
        )
        for table in input_tables(form)
        if table.name != TRANSACTION_NAME
    ]


def on_its_lines(form: FormSpec, inputs: Mapping[str, Any]) -> dict[str, Any]:
    """*inputs*, a version's, with each row of a numbered table under the number of its line on the
    sheet (:func:`haute._workbench_tables.rows_numbered`), as those of a change of it are."""
    held = dict(inputs)
    for table in form.data_schema.tables:
        rows, index = inputs.get(table.name), table.index
        if index is not None and index.index == "numbered" and _all_rows(rows):
            held[table.name] = rows_numbered(index, rows)
    return held


def rows_alone(form: FormSpec, inputs: Mapping[str, Any]) -> dict[str, Any]:
    """*inputs*, a version's, but for what is no row of a numbered table (:meth:`Compared.rows_in`),
    which nothing prices."""
    held = dict(inputs)
    for table in compared_tables(form):
        if table.numbered and _all_rows(inputs.get(table.name)):
            held[table.name] = table.rows_in(inputs)
    return held


@dataclass(frozen=True, slots=True)
class Matched:
    """Which rows of two versions of a table are one row, by their places in each."""

    #: Each row of both, once: one that only the first holds was taken off, and one that only
    #: the second does added.
    pairs: list[tuple[int | None, int | None]]
    #: The places in each of the rows that could as well be matched otherwise.
    unsure: tuple[frozenset[int], frozenset[int]] = (frozenset(), frozenset())


def matched(table: Compared, before: Sequence[Row], after: Sequence[Row]) -> Matched:
    """Which rows of *table* are one row in both of *before* and *after*, two versions of it."""
    if table.key is None:
        return Matched([(0, 0)])
    if table.numbered:
        return _matched_by_place(before, after, table.columns)
    was = {key_text(row.get(table.key)): place for place, row in enumerate(before)}
    now = {key_text(row.get(table.key)): place for place, row in enumerate(after)}
    return Matched(
        [
            *((was.get(value), place) for value, place in now.items()),
            *((place, None) for value, place in was.items() if value not in now),
        ]
    )


def _matched_by_place(
    before: Sequence[Row], after: Sequence[Row], columns: Sequence[str]
) -> Matched:
    """The rows holding the same in both, a row that only moved among them, then those between
    them by the cells they share (:func:`_by_shared_cells`). Those left could be others where one
    elsewhere is closer, as it is to one moved and changed (:func:`_closer_elsewhere`)."""
    texts = [[held_text(row, columns) for row in rows] for rows in (before, after)]
    cells = [[[row.get(name) for name in columns] for row in rows] for rows in (before, after)]
    # The rows alike from the top are each its own, whatever holds the same below them, and so are
    # those alike from the bottom.
    top = _alike(*texts)
    bottom = _alike(*(rows[top:][::-1] for rows in texts))
    was, now = (
        [(text, place) for place, text in enumerate(rows[:top])]
        + _numbered(rows[top : len(rows) - bottom], top)
        + [(text, place - bottom) for place, text in enumerate(rows[len(rows) - bottom :])]
        for rows in texts
    )
    places, held = {row: place for place, row in enumerate(was)}, set(now)
    pairs: list[tuple[int | None, int | None]] = []
    left: list[tuple[int | None, int | None]] = []
    unsure: tuple[set[int], set[int]] = (set(), set())
    for tag, a, b, c, d in SequenceMatcher(None, was, now, autojunk=False).get_opcodes():
        if tag != "equal":
            gone = [place for place in range(a, b) if was[place] not in held]
            come = [place for place in range(c, d) if now[place] not in places]
            shared, sure = _by_shared_cells(
                [cells[0][place] for place in gone], [cells[1][place] for place in come]
            )
            between = [
                (None if i is None else gone[i], None if j is None else come[j]) for i, j in shared
            ]
            pairs.extend(between)
            left.extend(between)
            if not sure:
                unsure[0].update(gone)
                unsure[1].update(come)
        pairs.extend((places[now[at]], at) for at in range(c, d) if now[at] in places)
    for old, new in _closer_elsewhere(cells[0], cells[1], left):
        if old is not None:
            unsure[0].add(old)
        if new is not None:
            unsure[1].add(new)
    return Matched(pairs, (frozenset(unsure[0]), frozenset(unsure[1])))


def _closer_elsewhere(
    before: Sequence[Sequence[Any]],
    after: Sequence[Sequence[Any]],
    left: Sequence[tuple[int | None, int | None]],
) -> list[tuple[int | None, int | None]]:
    """The pairs of *left*, places of rows of *before* and *after* taken for one row, or for one
    taken off or added, that could be otherwise: a row of one of them and one of another share as
    much with each other as either does with what it was taken for, more than one of them does, and
    at least half of the cells they fill. One closer to a row that is closer still to its own is
    no other. More than can be weighed all could."""
    gone = [(at, old) for at, (old, _) in enumerate(left) if old is not None]
    come = [(at, new) for at, (_, new) in enumerate(left) if new is not None]
    if not gone or not come:
        return []
    if len(gone) * len(come) > _WEIGHED:
        return list(left)
    # Imported here: nothing else the app runs needs it.
    import numpy as np

    shared, filled = _shared_cells(
        [before[old] for _, old in gone], [after[new] for _, new in come]
    )
    taken = np.zeros(len(left), dtype=shared.dtype)
    row_of, column_of = ({at: n for n, (at, _) in enumerate(side)} for side in (gone, come))
    for at in row_of.keys() & column_of.keys():
        taken[at] = shared[row_of[at], column_of[at]]
    rows, columns = (np.array([at for at, _ in side]) for side in (gone, come))
    own = (taken[rows][:, None], taken[columns][None, :])
    closer = (
        (shared >= np.maximum(*own))
        & (shared > np.minimum(*own))
        & (2 * shared >= np.maximum(filled[0][:, None], filled[1][None, :]))
    )
    doubted = {*rows[closer.any(axis=1)].tolist(), *columns[closer.any(axis=0)].tolist()}
    return [left[at] for at in sorted(doubted)]


def _shared_cells(
    gone: Sequence[Sequence[Any]], come: Sequence[Sequence[Any]]
) -> tuple[NDArray[np.int16], tuple[NDArray[np.int64], NDArray[np.int64]]]:
    """How many cells each row of *gone* and each of *come* fill alike, and how many each fills. An
    empty cell, an unticked box and a zero are nothing two rows share."""
    import numpy as np

    shared = np.zeros((len(gone), len(come)), dtype=np.int16)
    for old, new in zip(zip(*gone, strict=True), zip(*come, strict=True), strict=True):
        codes: dict[Any, int] = {}
        was, now = (
            np.array(
                [codes.setdefault(_value(each), len(codes) + 1) if each else 0 for each in cells]
            )
            for cells in (old, new)
        )
        shared += (was[:, None] == now[None, :]) & (was[:, None] != 0)
    first, second = (np.array([sum(map(bool, row)) for row in side]) for side in (gone, come))
    return shared, (first, second)


def _by_shared_cells(
    gone: Sequence[Sequence[Any]], come: Sequence[Sequence[Any]]
) -> tuple[list[tuple[int | None, int | None]], bool]:
    """The rows *gone* and those that have *come* in their place, each as its cells, matched in
    their order so that the most cells are shared, a cell shared being one filled alike in both; a
    row gone that fills none has none to share, and is the next come that no other is. And whether
    that is surely what became of each: not where another way does as well, nor where a row and
    what it became, or one come in its place, share less than half of them."""
    chosen: list[tuple[int, int]] = []
    sure = True
    if len(gone) * len(come) > _WEIGHED:
        chosen, sure = [(i, i) for i in range(min(len(gone), len(come)))], False
    elif gone and come:
        chosen, sure = _most_shared(gone, come)
    pairs: list[tuple[int | None, int | None]] = []
    i = j = 0
    for to_i, to_j in [*chosen, (len(gone), len(come))]:
        pairs += [*((at, None) for at in range(i, to_i)), *((None, at) for at in range(j, to_j))]
        sure = sure and (i == to_i or j == to_j)
        if to_i < len(gone):
            pairs.append((to_i, to_j))
        i, j = to_i + 1, to_j + 1
    return pairs, sure


def _most_shared(
    gone: Sequence[Sequence[Any]], come: Sequence[Sequence[Any]]
) -> tuple[list[tuple[int, int]], bool]:
    """The pairs of :func:`_by_shared_cells`, the first of them where there is a choice, and
    whether there is none and each shares at least half of the cells filled."""
    # Imported here: nothing else the app runs needs it.
    import numpy as np

    rows, columns = len(gone), len(come)
    shared, filled = _shared_cells(gone, come)
    # A row that fills nothing goes to one come in its place, sooner to one that fills nothing
    # either; and a cell shared counts for more than all of those.
    empty = [side == 0 for side in filled]
    counts = shared.astype(np.int64) * (2 * min(rows, columns) + 1)
    counts += np.outer(empty[0], 1 + empty[1])
    # The most that counts of the rows of each before a place in both, and of those from it on.
    above = np.zeros((rows + 1, columns + 1), dtype=np.int64)
    below = np.zeros_like(above)
    for i in range(rows):
        best = np.maximum(above[i, 1:], above[i, :-1] + counts[i])
        above[i + 1, 1:] = np.maximum.accumulate(best)
    for i in reversed(range(rows)):
        best = np.maximum(below[i + 1, :-1], below[i + 1, 1:] + counts[i])
        below[i, :-1] = np.maximum.accumulate(best[::-1])[::-1]
    # Every pair that some best way of matching them has.
    could = [
        (i, int(j))
        for i, row in enumerate(counts)
        for j in np.flatnonzero(
            (row > 0) & (above[i, :-1] + row + below[i + 1, 1:] == above[rows, columns])
        )
    ]
    chosen: list[tuple[int, int]] = []
    from_i = from_j = held = 0
    for i, j in could:
        if i >= from_i and j >= from_j and above[i, j] == held:
            chosen.append((i, j))
            held += int(counts[i, j])
            from_i, from_j = i + 1, j + 1
    half = all(2 * shared[i, j] >= max(filled[0][i], filled[1][j]) for i, j in chosen)
    return chosen, len(could) == len(chosen) and half


def held_text(row: Row, columns: Sequence[str]) -> str:
    """What *row* holds in *columns*, as text two rows holding the same share, 3 and 3.0 being one
    number."""
    values = [row.get(name) for name in columns]
    return json.dumps(
        [
            int(value) if isinstance(value, float) and value.is_integer() else value
            for value in values
        ],
        ensure_ascii=False,
        default=str,
    )


def _alike(before: Sequence[str], after: Sequence[str]) -> int:
    """How many of the first of both are the same."""
    pairs = enumerate(zip(before, after, strict=False))
    return next((at for at, (old, new) in pairs if old != new), min(len(before), len(after)))


def _numbered(texts: Sequence[str], start: int) -> list[tuple[str, int]]:
    """Each of *texts* with how many before it are the same, counted from *start*: so no two are
    equal."""
    seen: Counter[str] = Counter()
    held = []
    for text in texts:
        held.append((text, start + seen[text]))
        seen[text] += 1
    return held


def _cells(
    table: str, row: str | None, columns: Sequence[str], before: Row, after: Row
) -> list[ChangedInput]:
    return [
        ChangedInput(
            table=table,
            row=row,
            change="changed",
            column=name,
            before=_value(before.get(name)),
            after=_value(after.get(name)),
        )
        for name in columns
        if before.get(name) != after.get(name)
    ]


def _value(value: Any) -> Value:
    """*value* as the answer holds it: what is no value of a column is refused where it is
    priced, and is shown as it is written."""
    return value if value is None or isinstance(value, str | int | float | bool) else repr(value)
