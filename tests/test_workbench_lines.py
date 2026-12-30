"""The lines a Numbered table's rows are on in the policy with some of its MTAs made and not the
others (specs/workbench, *An MTA is its policy and what is typed on it*). A pipeline can price a row
by its number. So where nothing says which of two is above the other the policy is read each way,
and where there are too many ways to price it is not known: none is ever chosen."""

from __future__ import annotations

import itertools
import random
from collections.abc import Callable, Iterator, Mapping
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from haute import _workbench_lines
from haute._workbench_lines import MAX_READINGS
from haute._workbench_versions import UnknownPolicyError, Versions
from tests._property_budget import pr_budget
from tests.test_workbench_change import FORM

NOT_KNOWN = "the order of the rows of voyages is not known"


def version(sheet: str) -> dict[str, Any]:
    """A version of the policy by the lines of its *sheet*: a letter is a row, a dot a blank line,
    and "A9" the row A made 9 days long."""
    return {
        "voyages": [
            {"voyage": line, "port": row[0], "days": int(row[1:] or ord(row[0]))}
            for line, row in enumerate(sheet.split(), 1)
            if row != "."
        ]
    }


def sheet(policy: Mapping[str, Any]) -> str:
    """The lines of a *policy*, as :func:`version` takes them."""
    rows = {
        row["voyage"]: row["port"] + ("" if row["days"] == ord(row["port"]) else str(row["days"]))
        for row in policy["voyages"]
    }
    return " ".join(rows.get(line, ".") for line in range(1, max(rows, default=0) + 1))


def readings(term: str, *made: int) -> list[str]:
    """Each way to read the policy with those MTAs *made*, *term* being the sheets of its versions
    with a bar between each two."""
    policy = Versions(FORM, [version(each) for each in term.split("|")])
    return [sheet(each) for each in policy.readings(made)]


#: A policy, then two MTAs of it, by what they do: with the ways to read it with the second alone.
READ: dict[str, tuple[str, list[str]]] = {
    "a row put in where one was taken off": ("A B C | A C | A D C", ["A D B C", "A B D C"]),
    "one put in below the last row, and that taken off": ("A B | A | A D", ["A D B", "A B D"]),
    "one typed on the line another was cleared from": (
        "A B C | A . C | A D C",
        ["A D B C", "A B D C"],
    ),
    "two put in where two were taken off, those of each in their order": (
        "A B C D | A D | A E F D",
        ["A E F B C D", "A E B F C D", "A E B C F D", "A B E F C D", "A B E C F D", "A B C E F D"],
    ),
    "a row put in where one was taken off, twice": (
        "A B C D E | A C E | A F C G E",
        ["A F B C G D E", "A F B C D G E", "A B F C G D E", "A B F C D G E"],
    ),
    "the last row but one taken off, or cleared, once the last was": (
        "A B C | A B | A",
        ["A C", "A . C"],
    ),
    "one of two rows alike taken off, and the other made longer": (
        "A A | A | A9",
        ["A9 A", "A A9"],
    ),
}
#: And what the two do to different rows, or to the same lines one after the other: read in one way.
SURE = {
    "a row changed beside one taken off": ("A B C | A C | A9 C", "A9 B C"),
    "a row put in, and the one below it taken off": ("A B C | A D B C | A D C", "A C"),
    "one put in between two that no other touched": ("A B C | B C | B D C", "A B D C"),
    "one put on a blank line, and one on the next": ("A . . B | A C . B | A C D B", "A . D B"),
    "one cleared, and the one above it": ("A B C D E | A B C . E | A B . . E", "A B . D E"),
    "one of two rows alike taken off, and one put in below another": (
        "A A B | A B | A B C",
        "A A B C",
    ),
}


@pytest.mark.parametrize("what", READ)
def test_a_policy_is_read_each_way_where_nothing_says_which_row_is_above(what: str) -> None:
    term, ways = READ[what]
    left = term.split(" | ")

    assert sorted(readings(term, 2)) == sorted(ways)
    # With every MTA up to one made it is the version that one left, which was seen.
    assert [readings(term, *range(1, made + 1)) for made in range(3)] == [[each] for each in left]


@pytest.mark.parametrize("what", SURE)
def test_a_policy_is_read_one_way_where_each_mta_does_its_own_lines(what: str) -> None:
    term, way = SURE[what]

    assert readings(term, 2) == [way]


#: What leaves a line or a row that could be another, the MTAs made, and some of what the policy
#: could be with them alone: it can be read in more ways than those, as nothing says which it is.
NOT_TOLD: dict[str, tuple[str, tuple[int, ...], list[str]]] = {
    "one of two blank lines taken off, and a row put on the other": (
        "A . . B C | A . B C | A D B C",
        (2,),
        ["A D . B C", "A . D B C"],
    ),
    "the row below two taken off, or that cleared and one of them taken off": (
        "A . . B C | A . . C | A D . C",
        (2,),
        ["A D . B C", "A . D B C"],
    ),
    "every row below them taken off, and one put on the first": (
        "A . . B C | A | A D",
        (2,),
        ["A D . B C", "A B C D"],
    ),
    "a row put two lines below the last, the one there having been taken off or cleared": (
        "A B | A | A . D",
        (2,),
        ["A B D", "A . D B", "A . B D", "A B . D"],
    ),
    "a row put in below one that is not there, which was below a blank line": (
        "A B | A B C | A . C | A . C D",
        (2, 3),
        ["A D", "A . D"],
    ),
    "two rows each of which could be what the other became": (
        "A3 B5 | B6 A5 | B6 D A5",
        (2,),
        ["A3 B5 D", "A3 D B5", "D A3 B5"],
    ),
    "two rows in each other's place": ("A B C | B A C | B A D C", (2,), ["A B D C", "A D B C"]),
    "three of them": ("A B C | C B A | C B D A", (2,), ["A B D C", "A D B C"]),
    "one of the rows alike changed, another of them not being there": (
        "A . A B | A . A A B | A . A A9 B",
        (2,),
        ["A . A9 B"],
    ),
    "a row put in below one alike to a row that is back": (
        "A | B C | A B C | A D B C",
        (2, 3),
        ["A D A", "A A D"],
    ),
}


@pytest.mark.parametrize("what", NOT_TOLD)
def test_a_line_or_a_row_that_could_be_another_is_read_as_either(what: str) -> None:
    term, made, some = NOT_TOLD[what]
    ways = readings(term, *made)

    assert {*some} <= {*ways}
    assert len(ways) <= MAX_READINGS


def test_a_policy_that_can_be_read_in_too_many_ways_is_not_known() -> None:
    """Three rows put in where three were taken off can be on it in 20 orders, and in 35 where four
    were."""
    assert len(readings("A B C D E | A E | A F G H E", 2)) == 20
    with pytest.raises(UnknownPolicyError) as raised:
        readings("A B C D I E | A E | A F G H E", 2)
    assert str(raised.value) == NOT_KNOWN
    # Made on the version it was, there is no more than one.
    assert readings("A B C D I E | A E | A F G H E", 1, 2) == ["A F G H E"]


def test_no_more_ways_are_made_than_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """Of 60 rows with a blank line between each two, all but the first are taken off and one is put
    in below that: each of those 59 lines can be there or not, in more ways than could be held."""
    made, real = itertools.count(1), _workbench_lines._some

    def counted(*given: Any) -> Iterator[Any]:
        for way in real(*given):
            assert next(made) < 1_000, "ways are made that are not read"
            yield way

    monkeypatch.setattr(_workbench_lines, "_some", counted)
    rows = " . ".join(f"B{days}" for days in range(60))

    with pytest.raises(UnknownPolicyError) as raised:
        readings(f"{rows} | B0 | B0 Z", 2)
    assert str(raised.value) == NOT_KNOWN


# ── Against policies whose every line is known ──────────────────────────────

#: The rows on some lines, None on a blank one; and what each row holds.
_Lines = dict[int, int | None]
_Holds = dict[int, tuple[str, int]]
Edit = Callable[[_Lines, _Holds], None]


class Term:
    """A term whose every line is known. What each MTA does it does to a line or to a row, and any
    line one puts in has one place among all there ever are, at random between those it is put in
    between. So the policy with any of the MTAs made is known, which its versions do not say."""

    def __init__(self, rng: random.Random) -> None:
        self._rng, self._fresh = rng, itertools.count()
        #: Every line there is on any day, in the one order of them.
        self._order: list[int] = []
        #: The line that a row put on a blank one is on, where that has another row.
        self._beside: dict[int, int] = {}
        #: What each row holds as it is put on.
        self._put: _Holds = {}
        self._mtas: list[list[Edit]] = []
        self._bound: _Lines = {}
        for more in reversed(range(rng.randint(1, 6))):
            row = self._row() if not more or rng.random() < 0.85 else None
            self._bound[self._line(None, None)] = row
        self._order = [*self._bound]
        for _ in range(rng.randint(2, 3)):
            self._make()

    @property
    def versions(self) -> list[dict[str, Any]]:
        return [self.held(range(1, made + 1)) for made in range(len(self._mtas) + 1)]

    def held(self, made: range | tuple[int, ...]) -> dict[str, Any]:
        """The policy with those MTAs *made*."""
        lines, holds = self._after(made)
        rows = [
            {"voyage": number, "port": holds[row][0], "days": holds[row][1]}
            for number, line in enumerate((each for each in self._order if each in lines), 1)
            if (row := lines[line]) is not None
        ]
        return {"voyages": rows}

    def _after(self, made: range | tuple[int, ...]) -> tuple[_Lines, _Holds]:
        lines, holds = dict(self._bound), dict(self._put)
        for number in made:
            self._open(lines)
            for edit in self._mtas[number - 1]:
                edit(lines, holds)
        return lines, holds

    def _open(self, lines: _Lines) -> None:
        """A sheet opens without the blank lines below its last row, as a store keeps none."""
        for line in reversed([each for each in self._order if each in lines]):
            if lines[line] is not None:
                return
            del lines[line]

    def _line(self, above: int | None, below: int | None) -> int:
        """A line put in between two of a sheet, one above or below it, or both."""
        low, high = -1, len(self._order)
        if above is not None:
            low = max(map(self._order.index, (above, self._beside.get(above, above))))
        if below is not None:
            high = min(map(self._order.index, (below, self._beside.get(below, below))))
        line = next(self._fresh)
        self._order.insert(self._rng.randint(low + 1, high), line)
        return line

    def _row(self) -> int:
        row = next(self._fresh)
        self._put[row] = (f"Port {row}", 1000 + row)
        return row

    def _make(self) -> None:
        """An MTA of the policy as it stands, of one to three edits its sheet shows."""
        while True:
            order, beside = [*self._order], dict(self._beside)
            found, holds = self._after(range(1, len(self._mtas) + 1))
            self._open(found)
            self._mtas.append([])
            #: The lines this MTA has not touched yet.
            free = {*found}
            for _ in range(self._rng.choice([1, 1, 1, 2, 2, 3])):
                self._edit(free)
            left, _ = self._after(range(1, len(self._mtas) + 1))
            if self._shows(found, left):
                return
            self._mtas.pop()
            self._order, self._beside = order, beside

    def _edit(self, free: set[int]) -> None:
        lines, _ = self._after(range(1, len(self._mtas) + 1))
        sheet = [line for line in self._order if line in lines]
        last = max((at for at, line in enumerate(sheet) if lines[line] is not None), default=-1)
        does = self._rng.choice(["put in", "type", "type", "below"])
        at = self._rng.randint(0, max(last, 0))
        if does == "below" or last < 0:
            # On the first line below the last row, or the next: those it cleared, then new ones.
            above, below = sheet[last] if last >= 0 else None, sheet[last + 1 :]
            for _ in range(self._rng.choice([0, 0, 0, 1])):
                above = below.pop(0) if below else self._put_in(self._line(above, None), None)
            if below:
                line = below.pop(0)
                self._type_on(line, above, below[0] if below else None)
                free.discard(line)
            else:
                self._put_in(self._line(above, None), self._row())
        elif does == "put in":
            line = self._line(sheet[at - 1] if at else None, sheet[at])
            self._put_in(line, self._row() if self._rng.random() < 0.9 else None)
        elif (line := sheet[at]) in free:
            free.discard(line)
            row = lines[line]
            if row is not None:
                self._mtas[-1].append(self._on_row(line, row))
            elif self._rng.random() < 0.5:
                self._mtas[-1].append(_blank_off(line))
            else:
                self._type_on(line, sheet[at - 1] if at else None, sheet[at + 1])

    def _put_in(self, line: int, row: int | None) -> int:
        self._mtas[-1].append(lambda lines, _: lines.update({line: row}))
        return line

    def _type_on(self, line: int, above: int | None, below: int | None) -> None:
        """A row on a blank *line*; or beside it, where that has one that another MTA took off."""
        row = self._row()
        self._beside[line] = beside = self._line(above, below)

        def edit(lines: _Lines, holds: _Holds) -> None:
            lines[line if lines.get(line) is None else beside] = row

        self._mtas[-1].append(edit)

    def _on_row(self, line: int, row: int) -> Edit:
        does = self._rng.choice(["take off", "take off", "clear", "port", "days"])
        new = next(self._fresh)

        def edit(lines: _Lines, holds: _Holds) -> None:
            port, days = holds[row]
            if does == "port":
                holds[row] = (f"Port {new}", days)
            elif does == "days":
                holds[row] = (port, 1000 + new)
            elif (on := {held: at for at, held in lines.items()}.get(row)) is not None:
                if does == "clear":
                    lines[on] = None
                else:
                    del lines[on]
            elif does == "take off" and lines.get(line, 0) is None:
                # The row was put on a blank line by an MTA that is not made: that line is gone.
                del lines[line]

        return edit

    def _shows(self, found: _Lines, left: _Lines) -> bool:
        """Whether the sheet of the last MTA shows what it did to its lines, which were as it
        *found* them and are as it *left* them. It does not where a blank line is put in below the
        last row, nor where a line is put in for one taken off there, either of them blank."""
        was, now = (
            [(line, lines[line]) for line in self._order if line in lines]
            for lines in (found, left)
        )
        for lines in (was, now):
            while lines and lines[-1][1] is None:
                if lines.pop()[0] not in found:
                    return False
        both = {row for _, row in was} & {row for _, row in now} - {None}
        for were, come in zip(_between(was, both), _between(now, both), strict=True):
            blank = any(all(row is None for _, row in part) for part in (were, come))
            if len(were) == len(come) and blank and [n for n, _ in were] != [n for n, _ in come]:
                return False
        return True


def _between(
    lines: list[tuple[int, int | None]], rows: set[int | None]
) -> list[list[tuple[int, int | None]]]:
    """The *lines* above, between and below those of *rows*."""
    parts: list[list[tuple[int, int | None]]] = [[]]
    for line, row in lines:
        if row in rows:
            parts.append([])
        else:
            parts[-1].append((line, row))
    return parts


def _blank_off(line: int) -> Edit:
    def edit(lines: _Lines, holds: _Holds) -> None:
        if lines.get(line, 0) is None:
            del lines[line]

    return edit


@pr_budget(300)
@given(st.randoms(use_true_random=False))
def test_the_policy_is_one_of_those_it_is_read_as(rng: random.Random) -> None:
    term = Term(rng)
    policy = Versions(FORM, term.versions)
    mtas = range(1, len(term.versions))
    for made in itertools.chain.from_iterable(
        itertools.combinations(mtas, count) for count in range(len(mtas) + 1)
    ):
        try:
            ways = policy.readings(made)
        except UnknownPolicyError as unknown:
            assert str(unknown) in {
                NOT_KNOWN,
                "which rows of voyages an MTA changed cannot be told apart",
            }
        else:
            held = [[(r["voyage"], r["port"], r["days"]) for r in way["voyages"]] for way in ways]
            truth = [(r["voyage"], r["port"], r["days"]) for r in term.held(made)["voyages"]]
            assert truth in held, (term.versions, made)
