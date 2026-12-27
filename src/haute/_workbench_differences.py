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
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from haute._workbench_form import QUOTE_DETAILS_NAME, FormSpec
from haute._workbench_tables import input_tables, key_text, request_columns
from haute._workbench_transaction import TRANSACTION_NAME

#: A value as a request's JSON holds it.
Value = str | int | float | bool | None
Row = Mapping[str, Any]
#: How many pairs of the rows left between two that match are weighed by the cells they share:
#: 2,000 rows against as many. More are matched in their order.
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
        shape has none, and is the Workbench Input's to refuse."""
        part = inputs.get(self.name)
        if self.key is None:
            return [part if isinstance(part, Mapping) else {}]
        return [row for row in part if isinstance(row, Mapping)] if isinstance(part, list) else []

    def named(self, row: Row) -> str | None:
        """*row* as an answer names it, by its index's value; None in a one-row table."""
        if self.key is None:
            return None
        index = row.get(self.key)
        return index if isinstance(index, str) else key_text(index)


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
    them by the cells they share (:func:`_by_shared_cells`)."""
    texts = [[held_text(row, columns) for row in rows] for rows in (before, after)]
    # The rows alike from the top are each its own, whatever holds the same below them.
    top = next(
        (place for place, (old, new) in enumerate(zip(*texts, strict=False)) if old != new),
        min(map(len, texts)),
    )
    was, now = (
        [(text, place) for place, text in enumerate(rows[:top])] + _numbered(rows[top:], top)
        for rows in texts
    )
    places, held = {row: place for place, row in enumerate(was)}, set(now)
    pairs: list[tuple[int | None, int | None]] = []
    unsure: tuple[set[int], set[int]] = (set(), set())
    for tag, a, b, c, d in SequenceMatcher(None, was, now, autojunk=False).get_opcodes():
        if tag != "equal":
            gone = [place for place in range(a, b) if was[place] not in held]
            come = [place for place in range(c, d) if now[place] not in places]
            shared, sure = _by_shared_cells(
                [[before[place].get(name) for name in columns] for place in gone],
                [[after[place].get(name) for name in columns] for place in come],
            )
            pairs.extend(
                (None if i is None else gone[i], None if j is None else come[j]) for i, j in shared
            )
            if not sure:
                unsure[0].update(gone)
                unsure[1].update(come)
        pairs.extend((places[now[at]], at) for at in range(c, d) if now[at] in places)
    return Matched(pairs, (frozenset(unsure[0]), frozenset(unsure[1])))


def _by_shared_cells(
    gone: Sequence[Sequence[Any]], come: Sequence[Sequence[Any]]
) -> tuple[list[tuple[int | None, int | None]], bool]:
    """The rows *gone* and those that have *come* in their place, each as its cells, matched in
    their order so that the most cells are shared, a cell shared being one filled alike in both;
    and whether that is surely what became of each: not where another way shares as many, nor
    where a row and what it became, or one come in its place, share less than half of them."""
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
    shared = np.zeros((rows, columns), dtype=np.int16)
    filled = [np.array([sum(map(bool, row)) for row in side]) for side in (gone, come)]
    for old, new in zip(zip(*gone, strict=True), zip(*come, strict=True), strict=True):
        codes: dict[Any, int] = {}
        # An empty cell, an unticked box and a zero are nothing two rows share.
        was, now = (
            np.array(
                [codes.setdefault(_value(each), len(codes) + 1) if each else 0 for each in cells]
            )
            for cells in (old, new)
        )
        shared += (was[:, None] == now[None, :]) & (was[:, None] != 0)
    # The most cells shared by the rows of each before a place in both, and by those from it on.
    above = np.zeros((rows + 1, columns + 1), dtype=np.int32)
    below = np.zeros_like(above)
    for i in range(rows):
        best = np.maximum(above[i, 1:], above[i, :-1] + shared[i])
        above[i + 1, 1:] = np.maximum.accumulate(best)
    for i in reversed(range(rows)):
        best = np.maximum(below[i + 1, :-1], below[i + 1, 1:] + shared[i])
        below[i, :-1] = np.maximum.accumulate(best[::-1])[::-1]
    # Every pair that some best way of matching them has.
    could = [
        (i, int(j))
        for i, row in enumerate(shared)
        for j in np.flatnonzero(
            (row > 0) & (above[i, :-1] + row + below[i + 1, 1:] == above[rows, columns])
        )
    ]
    chosen: list[tuple[int, int]] = []
    from_i = from_j = held = 0
    for i, j in could:
        if i >= from_i and j >= from_j and above[i, j] == held:
            chosen.append((i, j))
            held += int(shared[i, j])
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
