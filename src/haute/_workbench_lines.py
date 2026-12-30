"""The lines of a numbered table's sheet through the versions of a policy's term, and those the
policy would have with some of its MTAs made and not the others (specs/workbench, *An MTA is its
policy and what is typed on it*).

A row of a numbered table is numbered by its line, blank ones counted, and a pipeline can price it
by that. Each version of a term is a sheet somebody saw. The policy with some of its MTAs made and
not the others is one that nobody did, and can hold a row that was off the sheet a later MTA was
typed on. So what that MTA did to the lines of its sheet is put together with those of the policy,
as two edits of one text are (:meth:`Sheets.merged`): between two lines that both have, what only
one of them changed is as that one left it. Where both did, nothing says which of a line put in and
one that another MTA took off is above the other, so the policy can be read in each of those ways,
and none of them is chosen.

Nor does a sheet show the blank lines below its last row. So whether those of the rows taken off
there are left, and whether a row put in there since is on one of them, can be read either way too.

These are all the ways there are, but for what an MTA's own sheet does not show it did: a blank line
put in below its last row; a line put in where it took one off, either of them blank, as one line
filled or cleared looks the same; and a row it both put on and took off.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Collection, Hashable, Iterable, Iterator, Mapping, Sequence
from typing import Any, NamedTuple, TypeVar

#: Which row of its table one is, in every version of a term.
Name = Hashable
#: Which line of its sheet one is, in every version that has it.
Line = int
#: A sheet's lines in their order, each with the row on it: None on a blank one.
Sheet = Mapping[Line, Name | None]
#: Some of a sheet's lines, in their order.
_Part = tuple[tuple[Line, Name | None], ...]

#: In how many ways the lines of a policy can be read and each of them still be priced.
MAX_READINGS = 24
#: And how many can be weighed to tell those that are the same.
_WEIGHED = 10_000

_T = TypeVar("_T")


class TooManyReadingsError(ValueError):
    """The lines of a policy can be read in more ways than :data:`MAX_READINGS`."""


def few(ways: Iterable[_T], says: Callable[[_T], Hashable] | None = None) -> list[_T]:
    """All of *ways*, but one alone of those that *say* the same, unless there are more than
    :data:`MAX_READINGS`."""
    held: dict[Hashable, _T] = {}
    for count, way in enumerate(ways):
        held.setdefault(count if says is None else says(way), way)
        if len(held) > MAX_READINGS or count == _WEIGHED:
            raise TooManyReadingsError(f"more than {MAX_READINGS} readings")
    return [*held.values()]


class _Step(NamedTuple):
    """What an MTA did to the lines of the sheet it was typed on."""

    was: Sheet
    now: Sheet
    #: The rows it took off.
    taken: Collection[Name] = frozenset()
    #: The lines gone from below the last row it left, taken off or left blank; and those that were
    #: by the MTAs made before it.
    ended: Collection[Line] = frozenset()
    below: Collection[Line] = frozenset()
    #: The lines that could as well be one another, by it or by an MTA made before it.
    loose: frozenset[Line] = frozenset()


class Sheets:
    """The sheets of a numbered table in the versions of a term, in the order they were made."""

    def __init__(self) -> None:
        self._steps: list[_Step] = []
        self._fresh = itertools.count()

    def __getitem__(self, at: int) -> Sheet:
        """The sheet of the version at *at*."""
        return self._steps[at].now

    def add(
        self,
        lines: Sequence[Name | None],
        *,
        hidden: Collection[Name] = (),
        unsure: Collection[Name] = (),
    ) -> None:
        """Adds the sheet of the next version, *lines* being the row on each of its lines, None on
        a blank one. Of the rows of the version before, its MTA's sheet showed nothing of those
        *hidden*; and those *unsure*, of either version, could as well be others."""
        if not self._steps:
            first = {next(self._fresh): name for name in lines}
            self._steps.append(_Step(first, first))
            return
        found = self._steps[-1]
        loose = set(found.loose)
        before, rows = [*found.now.items()], [*lines]
        places = {name: at for at, (_, name) in enumerate(before) if name is not None}
        both = [(places[name], at) for at, name in enumerate(rows) if name in places]
        named = {at: before[old][0] for old, at in both}
        # Of rows that changed places, nothing says which moved past the others.
        moved = both != sorted(both)
        ended: set[Line] = set()
        doubted: list[int] = []
        for (above, top), (below, bottom) in _gaps([] if moved else both, before, rows):
            were, come = before[above + 1 : below], range(top + 1, bottom)
            blank = [name is None or name in hidden for _, name in were]
            last = below == len(before)
            if last and all(blank):
                # Every line below a sheet's last row is blank, so one that was is there still.
                rows.extend([None] * (len(were) - len(come)))
                come = range(top + 1, len(rows))
            same = None if moved else _same_lines(blank, [rows[at] is None for at in come])
            if same:
                named.update(zip(come, (line for line, _ in were), strict=True))
            elif same is None:
                loose.update(line for line, _ in were)
                doubted.extend(come)
            elif last:
                ended.update(line for line, _ in were)
        listed = [named[at] if at in named else next(self._fresh) for at in range(len(rows))]
        was, now = found.now, dict(zip(listed, rows, strict=True))
        loose.update(listed[at] for at in doubted)
        loose.update(line for sheet in (was, now) for line, name in sheet.items() if name in unsure)
        # Between two rows that surely are what they were, a line that could be another could be
        # any of theirs.
        surely = [(old, at) for old, at in both if before[old][0] not in loose]
        for (above, top), (below, bottom) in _gaps(surely, before, rows):
            near = {*(line for line, _ in before[above + 1 : below]), *listed[top + 1 : bottom]}
            if not loose.isdisjoint(near):
                loose |= near
        taken = places.keys() - {*rows, *hidden}
        gone = {*found.below, *found.ended}
        self._steps.append(_Step(was, now, taken, ended, gone, frozenset(loose)))

    def merged(
        self,
        at: int,
        policies: Iterable[Sheet],
        there: Collection[Name],
        *,
        typed: Collection[Name],
        says: Callable[[Name], str],
    ) -> list[Sheet]:
        """The lines of a policy, *policies* being each way they can be read, with what the MTA
        whose version is at *at* did to those of its own sheet, in each way that can be read:
        *there* being the rows the policy then holds, *typed* those the MTA was typed on, and two
        rows that *say* the same being one to whoever prices them. :class:`TooManyReadingsError`
        where there are too many to price."""
        step = self._steps[at]

        def told(lines: Iterable[tuple[Line, Name | None]]) -> Hashable:
            # Which line a blank one is matters only to an MTA made later, whose sheet has it.
            return tuple((line if line in step.now else None, name) for line, name in lines)

        def read() -> Iterator[Sheet]:
            for policy in policies:
                # The blank lines below its last row are there, or its sheet opened without them.
                for sheet in few((policy, _opened(policy)), len):
                    parts = _Merge(step, sheet, there, typed, says, self._fresh).parts()
                    for way in itertools.product(*[few(part, told) for part in parts]):
                        yield dict(itertools.chain(*way))

        return few(read(), lambda sheet: told(sheet.items()))


class _Merge:
    """The lines of a policy put together with what an MTA did to those of its own sheet."""

    def __init__(
        self,
        step: _Step,
        policy: Sheet,
        there: Collection[Name],
        typed: Collection[Name],
        says: Callable[[Name], str],
        fresh: Iterator[Line],
    ) -> None:
        self._step, self._policy, self._there = step, policy, there
        self._says, self._fresh = says, fresh
        #: The rows of the policy that are on it still, by the lines it has them on.
        self._stays = {line: name for line, name in policy.items() if name in there}
        #: The lines the MTA put in and the blank ones it put a row on, each with the row on it.
        self._put = {
            line: name if name in there else None
            for line, name in step.now.items()
            if line not in step.was or name not in (None, step.was[line])
        }
        #: The line that the MTA found each row on.
        self._found = {name: line for line, name in step.was.items() if name is not None}
        #: The lines of the rows it was typed on that could as well have been others.
        self._doubted = {line for line in step.loose if step.now.get(line) in typed}

    def parts(self) -> Iterator[Iterable[_Part]]:
        """The lines of the policy in parts, each in every way it can be read: those that surely
        are in the sheet the MTA was typed on, the policy's and the one it left, and those between
        them."""
        sides = [*self._step.was], [*self._policy], [*self._step.now]
        ends = [(-1, -1, -1), *self._in_all(), tuple(map(len, sides))]
        for start, end in itertools.pairwise(ends):
            between = [side[a + 1 : b] for side, a, b in zip(sides, start, end, strict=True)]
            if any(between):
                yield self._between(*between, last=end is ends[-1])
            if end is not ends[-1]:
                line = sides[1][end[1]]
                yield [((line, self._stays.get(line, self._put.get(line))),)]

    def _in_all(self) -> list[tuple[int, int, int]]:
        """The places, in each of the three sheets, of the lines that surely are in all of them."""
        step = self._step
        was, now = ({line: at for at, line in enumerate(sheet)} for sheet in (step.was, step.now))
        both = [(-1, -1, -1)]
        for at, (line, name) in enumerate(self._policy.items()):
            if line not in now or line in step.loose:
                continue
            # One the MTA put a row on where the policy has another, or whose row it took off by
            # the line of another that said the same.
            if (line in self._put and line in self._stays) or (
                name in step.taken and self._found[name] != line
            ):
                continue
            place = was[line], at, now[line]
            if place[0] > both[-1][0] and place[2] > both[-1][2]:
                both.append(place)
        return both[1:]

    def _between(
        self, was: Sequence[Line], held: Sequence[Line], now: Sequence[Line], *, last: bool
    ) -> Iterator[_Part]:
        """Each way to read the lines the policy *held* between two that are in all three sheets,
        or below the *last* of those, the MTA having found those that *was* are and left those that
        *now* are."""
        step, policy, stays = self._step, self._policy, self._stays
        found, left = [step.was[line] for line in was], [step.now[line] for line in now]
        took = any(policy[line] in step.taken for line in held)
        if was == now and found == left and not took and self._doubted.isdisjoint(now):
            # The MTA did nothing here.
            yield tuple((line, stays.get(line)) for line in held)
            return
        same = was == held and found == [policy[line] for line in held]
        if same and all(step.now.get(line) == stays[line] for line in held if line in stays):
            # No MTA did that is not made: these are the lines it was typed on.
            yield tuple((line, self._on(line)) for line in now)
            return
        put = tuple((line, self._put[line]) for line in now if line in self._put)
        if not step.loose.isdisjoint((*was, *now)):
            yield from self._anyhow(held, put, last=last)
            return
        own, doubted = self._own(held, put=last and bool(put))
        # A blank line put in below the last row could be one gone from there before.
        blank = {line for line, name in put if name is None} if last and step.below else ()
        for some in _some(own, doubted):
            for others in _some(put, blank):
                yield from _interleaved(some, others)

    def _on(self, line: Line) -> Name | None:
        """The row on *line*, one of the MTA's sheet, that the policy then holds."""
        name = self._step.now[line]
        return name if name in self._there else None

    def _own(self, held: Sequence[Line], *, put: bool) -> tuple[_Part, set[Line]]:
        """What is left of the lines the policy *held* where the MTA's sheet has none of them, and
        those of them that are there or not: *put* where the MTA put some in below all others."""
        step = self._step
        own: list[tuple[Line, Name | None]] = []
        doubted: set[Line] = set()
        for line in held:
            if line in self._stays:
                own.append((next(self._fresh) if line in self._put else line, self._stays[line]))
                continue
            # A row is taken off by the line it was found on.
            found = self._found.get(self._policy[line], line)
            if found in step.ended or (put and line in step.below):
                doubted.add(line)
            elif found in step.was and found not in step.now:
                continue
            own.append((line, None))
        # Below the last line there is none.
        while not put and own and own[-1][0] in doubted:
            own.pop()
        return tuple(own), doubted

    def _anyhow(self, held: Sequence[Line], put: _Part, *, last: bool) -> Iterator[_Part]:
        """Each order of the rows on the lines the policy *held* and those *put* among them, with
        any number of the lines that were or are blank between them: what lines that could as well
        be one another can be."""
        rows = [
            (next(self._fresh) if line in self._put else line, self._stays[line])
            for line in held
            if line in self._stays
        ]
        rows += [(line, name) for line, name in put if name is not None]
        blank = len(held) + len(put) - len(rows)
        if len(rows) > MAX_READINGS and len({self._says(name) for _, name in rows}) > 1:
            raise TooManyReadingsError(f"more than {MAX_READINGS} rows in any order")
        for order in _orders(tuple(rows), lambda row: self._says(row[1])):
            # Below the last line there is none.
            slots = range(len(order) + (not last))
            for count in range(blank + 1):
                for places in itertools.combinations_with_replacement(slots, count):
                    way: list[tuple[Line, Name | None]] = []
                    for at in range(len(order) + 1):
                        way.extend((next(self._fresh), None) for _ in range(places.count(at)))
                        way.extend(order[at : at + 1])
                    yield tuple(way)


def _opened(sheet: Sheet) -> Sheet:
    """*sheet* as a saved one opens, without the blank lines below its last row."""
    last = max((at for at, name in enumerate(sheet.values()) if name is not None), default=-1)
    return dict(itertools.islice(sheet.items(), last + 1))


def _gaps(
    both: Sequence[tuple[int, int]], before: Sequence[Any], after: Sequence[Any]
) -> Iterator[tuple[tuple[int, int], tuple[int, int]]]:
    """The places in two sheets of each two rows in *both* with none of those between them, the
    top and the bottom of the sheets being two."""
    return itertools.pairwise([(-1, -1), *both, (len(before), len(after))])


def _same_lines(were: Sequence[bool], come: Sequence[bool]) -> bool | None:
    """Whether the lines between two rows are, one by one, those between them on the sheet before,
    each of both blank or not: they are where there are as many, all blank before or all blank now,
    a row being put on a blank line or cleared from one. They are not where none is blank, a row
    taken off and one put in being on two lines. None where nothing says which of them are."""
    if len(were) == len(come) and (all(were) or all(come)):
        return True
    return None if were and come and any((*were, *come)) else False


def _some(lines: _Part, doubted: Collection[Line]) -> Iterator[_Part]:
    """*lines* with any number of those *doubted* that are next to each other: each way made as it
    is asked for, as there can be far more of them than are ever read."""
    runs = [
        (doubt, tuple(run))
        for doubt, run in itertools.groupby(lines, lambda line: line[0] in doubted)
    ]
    kept = (range(len(run) + 1) if doubt else (len(run),) for doubt, run in runs)
    for counts in itertools.product(*kept):
        yield tuple(
            itertools.chain(*(run[:count] for (_, run), count in zip(runs, counts, strict=True)))
        )


def _interleaved(held: _Part, put: _Part) -> Iterator[_Part]:
    """Each order of the lines of both, those of either in their own."""
    places = range(len(held) + len(put))
    for of_put in itertools.combinations(places, len(put)):
        own, new = iter(held), iter(put)
        selected = set(of_put)
        yield tuple(next(new) if place in selected else next(own) for place in places)


def _orders(rows: _Part, says: Callable[[tuple[Line, Name | None]], str]) -> Iterator[_Part]:
    """Each order of *rows*, two that *say* the same being one."""
    firsts = {says(row): at for at, row in reversed([*enumerate(rows)])}
    if len(firsts) < 2:
        yield rows
        return
    for at in sorted(firsts.values()):
        for rest in _orders((*rows[:at], *rows[at + 1 :]), says):
            yield (rows[at], *rest)
