"""What an MTA changed: every input that differs between two versions of a policy
(specs/workbench).

Both are read as a request holds them, each table under its name. A many-row table's rows match
by their index. A numbered index is a row's place, which deleting a row above it moves, so there
two rows holding the same match first, in their order, and only then those left at the same
place between them.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from difflib import SequenceMatcher
from itertools import zip_longest
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from haute._workbench_form import QUOTE_DETAILS_NAME, FormSpec
from haute._workbench_tables import input_tables, key_text, request_columns
from haute._workbench_transaction import TRANSACTION_NAME

#: A value as a request's JSON holds it.
Value = str | int | float | bool | None
_Row = Mapping[str, Any]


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
    numbered = {
        table.name
        for table in form.data_schema.tables
        if table.index is not None and table.index.index == "numbered"
    }
    changed: list[ChangedInput] = []
    for table in input_tables(form):
        if table.name == TRANSACTION_NAME:
            continue
        left = leaving if table.name == QUOTE_DETAILS_NAME else ()
        names = [column.name for column in request_columns(table) if column.name not in left]
        if table.key is None:
            was, now = (_object(held.get(table.name)) for held in (before, after))
            changed.extend(_cells(table.name, None, names, was, now))
            continue
        own = [name for name in names if name != table.key]
        held, holds = (_list(each.get(table.name)) for each in (before, after))
        pairs = (
            _paired_by_place(held, holds, own)
            if table.name in numbered
            else _paired_by_value(held, holds, table.key)
        )
        for was_row, now_row in pairs:
            row = now_row if now_row is not None else was_row
            assert row is not None
            index = row.get(table.key)
            named = index if isinstance(index, str) else key_text(index)
            if was_row is None or now_row is None:
                how: Literal["added", "removed"] = "added" if was_row is None else "removed"
                changed.append(ChangedInput(table=table.name, row=named, change=how))
            else:
                changed.extend(_cells(table.name, named, own, was_row, now_row))
    return changed


_Pair = tuple[_Row | None, _Row | None]


def _paired_by_value(before: Sequence[_Row], after: Sequence[_Row], index: str) -> list[_Pair]:
    """The rows of both holding one value of *index*, in *after*'s order, then those taken off."""
    was = {key_text(row.get(index)): row for row in before}
    now = {key_text(row.get(index)) for row in after}
    return [
        *((was.get(key_text(row.get(index))), row) for row in after),
        *((row, None) for value, row in was.items() if value not in now),
    ]


def _paired_by_place(
    before: Sequence[_Row], after: Sequence[_Row], columns: Sequence[str]
) -> list[_Pair]:
    """The rows of both that two versions do not both hold, paired in order between the rows
    they do: a pair is one row changed, and one left over was added or taken off. A row that
    only moved holds the same at another place, so no input of it differs."""
    was, now = (_held(rows, columns) for rows in (before, after))
    both = set(was) & set(now)
    pairs: list[_Pair] = []
    for tag, a, b, c, d in SequenceMatcher(None, was, now, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        gone = [before[place] for place in range(a, b) if was[place] not in both]
        come = [after[place] for place in range(c, d) if now[place] not in both]
        pairs.extend(zip_longest(gone, come))
    return pairs


def _held(rows: Sequence[_Row], columns: Sequence[str]) -> list[tuple[str, int]]:
    """What each of *rows* holds in *columns*, as text two rows holding the same share, 3 and
    3.0 being one number, with how many rows above it hold the same: so no two are equal."""
    seen: Counter[str] = Counter()
    held = []
    for row in rows:
        values = [row.get(name) for name in columns]
        text = json.dumps(
            [
                int(value) if isinstance(value, float) and value.is_integer() else value
                for value in values
            ],
            ensure_ascii=False,
            default=str,
        )
        held.append((text, seen[text]))
        seen[text] += 1
    return held


def _cells(
    table: str, row: str | None, columns: Sequence[str], before: _Row, after: _Row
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


def _object(part: object) -> _Row:
    return part if isinstance(part, Mapping) else {}


def _list(part: object) -> list[_Row]:
    return [row for row in part if isinstance(row, Mapping)] if isinstance(part, list) else []
