"""The policy with some of its term's MTAs made and not the others (``haute._workbench_versions``),
rebuilt from the versions alone: what each MTA changed, followed row by row, and what is said where
which row it changed cannot be known."""

from __future__ import annotations

from collections.abc import Callable, Hashable, Mapping, Sequence
from itertools import permutations
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from haute._workbench_differences import Compared, matched
from haute._workbench_versions import UnknownPolicyError, Versions
from tests._property_budget import pr_budget
from tests.test_workbench_change import FORM

#: A voyage as the policy holds it: where to, and for how many days.
Voyage = tuple[str | None, int | None]

LEITH, HULL, OSLO = ("Leith", 3), ("Hull", 5), ("Oslo", 7)


def voyages(*rows: Voyage) -> dict[str, Any]:
    """A version of the policy holding *rows* in its numbered table."""
    held = [{"voyage": n, "port": port, "days": days} for n, (port, days) in enumerate(rows, 1)]
    return {"voyages": held}


def alike(*rows: Voyage) -> dict[str, Any]:
    """:func:`voyages`, each under the same flag with the same cargo, half of what it holds."""
    held = voyages(*rows)["voyages"]
    return {"voyages": [{**row, "flag": "UK", "cargo": "Grain"} for row in held]}


def vessels(**worth: float) -> dict[str, Any]:
    """A version of the policy holding each vessel by its name, worth that."""
    return {"vessels": [{"vessel": name, "worth": held} for name, held in worth.items()]}


def rebuilt(versions: Sequence[Mapping[str, Any]], *made: int) -> dict[str, Any]:
    return Versions(FORM, versions).holding(made)


def sailed(versions: Sequence[Mapping[str, Any]], *made: int) -> list[Voyage]:
    return [(row["port"], row["days"]) for row in rebuilt(versions, *made)["voyages"]]


def worths(versions: Sequence[Mapping[str, Any]], *made: int) -> dict[str, float]:
    return {row["vessel"]: row["worth"] for row in rebuilt(versions, *made)["vessels"]}


def test_a_one_row_table_holds_each_cell_as_the_last_made_of_those_changing_it_left_it() -> None:
    def detail(insured: str, broker: str) -> dict[str, Any]:
        return {"quote_details": {"insured": insured, "broker": broker, "quote_option": 9}}

    versions = [detail("Acme", "Reed"), detail("Beta", "Reed"), detail("Cora", "Shaw")]

    [first, second, both] = [
        rebuilt(versions, *made)["quote_details"] for made in ([1], [2], [1, 2])
    ]
    assert (first["insured"], first["broker"]) == ("Beta", "Reed")
    assert (second["insured"], second["broker"]) == ("Cora", "Shaw")
    assert both == second


def test_rows_are_followed_by_the_value_of_their_index() -> None:
    versions = [
        vessels(Ferry=8, Tug=4),
        vessels(Tug=6, Barge=2),
        vessels(Barge=3, Tug=7, Yacht=1),
    ]

    # The Ferry the first took off is there without it, and the Barge it put on is not.
    assert worths(versions) == {"Ferry": 8, "Tug": 4}
    assert worths(versions, 1) == {"Tug": 6, "Barge": 2}
    # The second made the Barge dearer, which without the first is not on the policy.
    assert worths(versions, 2) == {"Ferry": 8, "Tug": 7, "Yacht": 1}
    assert worths(versions, 1, 2) == {"Barge": 3, "Tug": 7, "Yacht": 1}


def test_a_numbered_row_is_followed_wherever_another_taken_off_or_put_on_moves_it() -> None:
    versions = [
        voyages(LEITH, HULL, OSLO),
        voyages(HULL, OSLO, ("Bergen", 9)),
        voyages(("Hull", 6), OSLO, ("Bergen", 9)),
    ]

    # The longer voyage to Hull is that one with Leith still above it, and Bergen not there.
    assert sailed(versions, 2) == [LEITH, ("Hull", 6), OSLO]
    assert sailed(versions, 1) == [HULL, OSLO, ("Bergen", 9)]


def test_a_row_taken_off_by_an_mta_that_is_not_made_is_back_where_it_was() -> None:
    versions = [voyages(LEITH, HULL, OSLO), voyages(LEITH, OSLO), voyages(LEITH, ("Oslo", 8))]

    assert sailed(versions, 2) == [LEITH, HULL, ("Oslo", 8)]


def test_of_rows_exactly_alike_the_one_changed_is_one_the_policy_holds() -> None:
    """Two voyages alike: the first MTA took one off, and the second made the one left longer.
    Which of the two it was says nothing, but without the first there are two, one longer; and
    without the second, one."""
    versions = [voyages(LEITH, LEITH), voyages(LEITH), voyages(("Leith", 9))]

    assert sorted(sailed(versions, 2)) == [LEITH, ("Leith", 9)]
    assert sailed(versions, 1) == [LEITH]


#: One line made two in its place, either of which could be the one it was.
SPLIT = [voyages(LEITH), voyages(("Leith", 1), ("Leith", 2)), voyages(("Leith", 1), ("Hull", 2))]
#: One line for another with nothing in common: retyped, or taken off with one put on.
RETYPED = [voyages(LEITH), voyages(HULL), voyages(("Hull", 6))]


@pytest.mark.parametrize("versions", [SPLIT, RETYPED])
def test_a_row_that_could_be_more_than_one_is_unsure_only_where_that_matters(
    versions: list[dict[str, Any]],
) -> None:
    with pytest.raises(UnknownPolicyError) as raised:
        rebuilt(versions, 2)
    assert str(raised.value) == "which rows of voyages an MTA changed cannot be told apart"

    # Made on the version it was, there is nothing to tell.
    assert sailed(versions, 1, 2) == sailed(versions[2:])
    assert sailed(versions, 1) == sailed(versions[1:])
    # Nor where what it changed is another row altogether.
    other = [
        {**each, **vessels(Tug=worth)} for each, worth in zip(versions, (4, 4, 5), strict=True)
    ]
    other[2] |= {"voyages": other[1]["voyages"]}
    assert worths(other, 2) == {"Tug": 5}


#: The voyage to Leith gone to Oslo and below the other, or taken off with one put on; then longer.
MOVED = [voyages(LEITH, HULL), voyages(HULL, ("Oslo", 3)), voyages(HULL, ("Oslo", 6))]


def test_a_row_both_moved_and_changed_is_not_surely_taken_off_nor_put_on() -> None:
    with pytest.raises(UnknownPolicyError, match="which rows of voyages an MTA changed"):
        sailed(MOVED, 2)

    assert sailed(MOVED, 1) == [HULL, ("Oslo", 3)]
    assert sailed(MOVED, 1, 2) == [HULL, ("Oslo", 6)]


@pytest.mark.parametrize(
    ("after", "sure"),
    [
        # Each where it was, whatever it shares with the other.
        ([("Leith", 4), ("Leith", 6)], True),
        ([("Leith", 5), ("Leith", 3)], True),
        # One taken off, and one put on that shares nothing with it.
        ([("Leith", 5), OSLO], True),
        # One put on that is as like the one taken off as that is what it became.
        ([("Leith", 5), ("Oslo", 3)], False),
        ([("Leith", 5), ("Leith", 9)], False),
    ],
)
def test_rows_are_surely_what_they_were_unless_one_is_closer_to_another(
    after: list[Voyage], sure: bool
) -> None:
    columns = ("port", "days")
    table = Compared(name="voyages", columns=columns, key="voyage", numbered=True)
    was, now = (
        [dict(zip(columns, row, strict=True)) for row in rows]
        for rows in ([("Leith", 3), ("Leith", 5)], after)
    )

    assert (matched(table, was, now).unsure == (frozenset(), frozenset())) is sure


@pytest.mark.parametrize("held", [voyages, alike])
@pytest.mark.parametrize("days", [4, 5])
def test_two_rows_that_changed_places_and_were_changed_are_neither_of_them_sure(
    held: Callable[..., dict[str, Any]], days: int
) -> None:
    """At five days Leith shares as much with Hull as it was, which it stands in the place of, and
    more than Leith does, which Hull stands in the place of."""
    versions = [held(LEITH, HULL), held(("Hull", 6), ("Leith", days)), held(("Hull", 6))]

    with pytest.raises(UnknownPolicyError):
        sailed(versions, 2)
    assert sailed(versions, 1, 2) == [("Hull", 6)]


def test_a_row_taken_off_is_never_taken_for_one_changed_that_is_closer_to_its_own() -> None:
    """However much of what they hold is the same in every row."""
    versions = [
        alike(LEITH, HULL, OSLO),
        alike(HULL, ("Oslo", 8)),
        alike(HULL, ("Oslo", 9)),
    ]

    assert sailed(versions, 2) == [LEITH, HULL, ("Oslo", 9)]


@pytest.mark.parametrize(
    ("became", "sure"),
    [
        (("Leith", 3, "Grain"), True),
        # One of its three cells is what many another cargo would share with it.
        (("Leith", 5, "Grain"), False),
        (("Leith", None, None), False),
    ],
)
def test_a_row_is_surely_what_another_became_where_they_share_half_of_what_they_hold(
    became: tuple[Any, ...], sure: bool
) -> None:
    columns = ("port", "days", "goods")
    cargo = Compared(name="cargo", columns=columns, key="line", numbered=True)

    was, now = [[dict(zip(columns, row, strict=True))] for row in (("Leith", 3, "Steel"), became)]
    found = matched(cargo, was, now)

    assert found.pairs == [(0, 0)]
    assert found.unsure == ((frozenset(), frozenset()) if sure else (frozenset([0]),) * 2)


def test_a_row_the_form_no_longer_allows_is_said_where_the_policy_would_hold_it() -> None:
    def perils(*names: str) -> dict[str, Any]:
        return {"perils": [{"peril": name, "excess": 5.0} for name in names]}

    # A cover withdrawn since the first MTA took it off.
    versions = [perils("Fire", "War"), perils("Fire"), perils("Fire", "Storm")]

    with pytest.raises(UnknownPolicyError) as raised:
        rebuilt(versions, 2)
    assert str(raised.value) == (
        "the policy held perils row 2 (War) before, which the form no longer allows"
    )
    assert [row["peril"] for row in rebuilt(versions, 1)["perils"]] == ["Fire"]


def test_rows_past_what_can_be_weighed_are_matched_in_order_and_unsure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from haute import _workbench_differences

    versions = [voyages(LEITH, HULL), voyages(("Leith", 4), ("Hull", 6)), voyages(("Hull", 8))]
    assert sailed(versions, 1, 2) == [("Hull", 8)]
    monkeypatch.setattr(_workbench_differences, "_WEIGHED", 3)

    assert sailed(versions, 1, 2) == [("Hull", 8)]
    with pytest.raises(UnknownPolicyError):
        sailed(versions, 2)


# ── In whatever order they are made ─────────────────────────────────────────

#: So few of each that many rows hold the same.
PORTS, DAYS = st.sampled_from(["Leith", "Hull", "Oslo"]), st.integers(1, 4)
ROWS = st.tuples(PORTS, DAYS)

_Named = dict[Hashable, Voyage]


@st.composite
def terms(draw: st.DrawFn) -> tuple[list[Voyage], list[tuple[dict[int, Any], list[Voyage]]]]:
    """A bound quote's voyages, and what each of two or three MTAs does to some of its own, by
    their places: the voyage each becomes, None for one taken off; with those it puts on."""
    bound = draw(st.lists(ROWS, min_size=1, max_size=5))
    count = draw(st.integers(2, 3))
    mtas: list[tuple[dict[int, Any], list[Voyage]]] = [
        ({}, draw(st.lists(ROWS, max_size=2))) for _ in range(count)
    ]
    for place, (port, days) in enumerate(bound):
        whose = draw(st.integers(0, count))
        if whose < count:
            becomes = st.one_of(
                st.none(),
                st.tuples(PORTS, st.just(days)),
                st.tuples(st.just(port), DAYS),
            )
            mtas[whose][0][place] = draw(becomes)
    return bound, mtas


@pr_budget(120)
@given(terms())
def test_the_same_mtas_leave_the_same_policy_on_each_day_in_whatever_order_they_are_made(
    term: tuple[list[Voyage], list[tuple[dict[int, Any], list[Voyage]]]],
) -> None:
    bound, mtas = term

    def after(rows: _Named, whose: int) -> _Named:
        does, adds = mtas[whose]
        held = {name: does.get(name, row) for name, row in rows.items()}  # type: ignore[call-overload]
        added = {(whose, n): row for n, row in enumerate(adds)}
        return {**{name: row for name, row in held.items() if row is not None}, **added}

    # As they take effect, which is the order they are listed in.
    on_each_day: list[_Named] = [dict(enumerate(bound))]
    for whose in range(len(mtas)):
        on_each_day.append(after(on_each_day[-1], whose))
    for order in permutations(range(len(mtas))):
        versions: list[_Named] = [dict(enumerate(bound))]
        for whose in order:
            versions.append(after(versions[-1], whose))
        policy = Versions(FORM, [voyages(*each.values()) for each in versions])
        for day, held in enumerate(on_each_day):
            made = [order.index(whose) + 1 for whose in range(day)]
            rows = [(row["port"], row["days"]) for row in policy.holding(made)["voyages"]]
            assert sorted(rows) == sorted(held.values()), (order, day)


@pr_budget(200)
@given(st.lists(st.lists(ROWS, max_size=6), min_size=2, max_size=4))
def test_with_every_mta_up_to_one_made_the_policy_is_the_version_that_one_left(
    held: list[list[Voyage]],
) -> None:
    """However little one version has to do with the next, and in the order it holds its rows."""
    versions = [voyages(*rows) for rows in held]
    for last, rows in enumerate(held):
        assert sailed(versions, *range(1, last + 1)) == rows
