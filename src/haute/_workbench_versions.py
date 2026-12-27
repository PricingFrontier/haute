"""The policy with some of its term's MTAs made and not the others (specs/workbench).

A term keeps the whole policy as its bound quote and each MTA left it, every one made from the one
before. So what an MTA changed is how its version differs from that one, and the policy as any of
them would leave it is the bound quote with their changes alone, made in the order they were: one
made later is over what an earlier one changed, and all of them together are the newest version.

A row is followed from version to version by its index's value or, in a numbered table, by which
row of the version before it is (:func:`haute._workbench_differences.matched`). A change to a row
the policy does not hold yet is none to it; of rows that all hold the same, the one changed is one
the policy does hold.
"""

from __future__ import annotations

import itertools
from collections.abc import Collection, Hashable, Mapping, Sequence
from typing import Any

from haute._workbench_differences import Compared, Row, compared_tables, held_text, matched
from haute._workbench_form import FormSpec, managed_details
from haute._workbench_tables import key_text, unplaced_rows

_Rows = dict[Hashable, Row]


class UnknownPolicyError(ValueError):
    """The policy with some MTAs made and not the others is not known, saying why."""


class Versions:
    """The versions of a policy's term, in the order they were made, the bound quote's first, each
    as the inputs a request holds."""

    def __init__(self, form: FormSpec, inputs: Sequence[Mapping[str, Any]]) -> None:
        self._form = form
        self._tables = [
            _Followed(table, [table.rows_in(each) for each in inputs])
            for table in compared_tables(form, leaving=managed_details(form.reference))
        ]

    def holding(self, made: Collection[int]) -> dict[str, Any]:
        """The policy's inputs, by table, with the MTAs whose versions are at *made* and no
        other, the first being at 1: :class:`UnknownPolicyError` where which rows it would hold
        can be read in more than one way, or it holds one the form's sheets have no place for."""
        held: dict[str, Any] = {}
        for followed in self._tables:
            rows = list(followed.holding(made).values())
            held[followed.table.name] = rows[0] if followed.table.key is None else rows
        unplaced = unplaced_rows(self._form, held)
        if unplaced:
            raise UnknownPolicyError(
                f"the policy held {', '.join(unplaced)} before, which the form no longer allows"
            )
        return held


class _Followed:
    """A table's rows in each version, by a name each keeps in all of them."""

    def __init__(self, table: Compared, versions: Sequence[Sequence[Row]]) -> None:
        self.table = table
        self._versions: list[_Rows] = []
        #: By each version, the names of the rows that could as well be others of those before it.
        self._unsure: list[frozenset[Hashable]] = []
        fresh = itertools.count()
        for rows in versions:
            names: list[Hashable] = []
            unsure: frozenset[Hashable] = frozenset()
            if not table.numbered:
                names = [
                    None if table.key is None else key_text(row.get(table.key)) for row in rows
                ]
            elif not self._versions:
                names = [next(fresh) for _ in rows]
            else:
                before = self._versions[-1]
                were, match = list(before), matched(table, list(before.values()), rows)
                follows = {new: old for old, new in match.pairs}
                names = [
                    next(fresh) if (old := follows[place]) is None else were[old]
                    for place in range(len(rows))
                ]
                unsure = self._unsure[-1].union(
                    (were[place] for place in match.unsure[0]),
                    (names[place] for place in match.unsure[1]),
                )
            self._versions.append(dict(zip(names, rows, strict=True)))
            self._unsure.append(unsure)

    def holding(self, made: Collection[int]) -> _Rows:
        rows = self._versions[0]
        for at in sorted(made):
            rows = self._changed(rows, at)
        return rows

    def _changed(self, rows: _Rows, at: int) -> _Rows:
        """*rows* with what the version *at* changed of the one before it."""
        was, now = self._versions[at - 1], self._versions[at]
        # What it changed that *rows* does not hold as that version did.
        otherwise = [
            name
            for name, row in was.items()
            if self._moves(row, now.get(name)) and self._moves(row, rows.get(name))
        ]
        if otherwise and self.table.numbered:
            rows, otherwise = self._alike(rows, was, now, otherwise)
        if not self._unsure[at].isdisjoint(otherwise):
            raise UnknownPolicyError(
                f"which rows of {self.table.name} an MTA changed cannot be told apart"
            )
        after: _Rows = {}
        for name, row in now.items():
            if name not in was:
                after[name] = row
            elif name in rows:
                after[name] = {**rows[name], **self._cells(was[name], row)}
        # One that an MTA not among these took off is still there, below the row it was below.
        places = {name: (place, 0) for place, name in enumerate(after)}
        last = (-1, 0)
        for name, row in rows.items():
            if name in after:
                last = places[name]
            elif name not in was:
                last = places[name] = (last[0], last[1] + 1)
                after[name] = row
        return {name: after[name] for name in sorted(after, key=places.__getitem__)}

    def _alike(
        self, rows: _Rows, was: _Rows, now: _Rows, otherwise: list[Hashable]
    ) -> tuple[_Rows, list[Hashable]]:
        """*rows* with each of those *otherwise* named for a row that held the same in *was*, that
        one unchanged in *now* and in *rows* as it was, where there is one; and the names left."""
        alike: dict[str, list[Hashable]] = {}
        for name in reversed(was):
            if not self._moves(was[name], now.get(name)) and not self._moves(
                was[name], rows.get(name)
            ):
                alike.setdefault(held_text(was[name], self.table.columns), []).append(name)
        named: dict[Hashable, Hashable] = {}
        left = []
        for name in otherwise:
            same = alike.get(held_text(was[name], self.table.columns))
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
            for name in self.table.columns
            if before.get(name) != after.get(name)
        }

    def _moves(self, before: Row, after: Row | None) -> bool:
        return after is None or bool(self._cells(before, after))
