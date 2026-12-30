"""An MTA as the policy it changes and what is typed on it, and the policy with some of its term's
MTAs made and not the others (``haute._workbench_versions``), rebuilt from the versions alone: what
was typed on each, followed row by row, and what is said where which row that was cannot be
known."""

from __future__ import annotations

import re
from collections.abc import Callable, Hashable, Mapping, Sequence
from itertools import permutations
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from haute._quote_store import QuoteStoreError
from haute._quote_store._rows import cells
from haute._workbench_differences import Compared, matched
from haute._workbench_form import FormSpec
from haute._workbench_tables import MAX_NUMBERED_GAPS, RowGapsError
from haute._workbench_versions import (
    UnknownPolicyError,
    UnplacedRowsError,
    Versions,
    entry_request,
    entry_rows,
    opening_cells,
)
from tests._property_budget import pr_budget
from tests._workbench_helpers import on_sheets, tables_form
from tests.test_quote_book import column
from tests.test_workbench_change import FORM

# ── What an MTA holds ───────────────────────────────────────────────────────

Sheets = dict[str, list[dict[str, Any]]]
Edit = Callable[[Sheets], None]


def ticked(*names: str, match: str = "all") -> dict[str, Any]:
    """Shown while *match* of the policy's boxes *names* are ticked."""
    conditions = [{"table": "policy", "column": name, "op": "ticked"} for name in names]
    return {"match": match, "conditions": conditions}


def fleet(
    shown: Mapping[str, Any] | None = None, *, port: Mapping[str, Any] | None = None
) -> FormSpec:
    """A table of each kind, each with columns that always show and some shown while *shown*, by
    default the cover's being ticked, says so, the port of a line while *port* does if given."""
    shown = ticked("cover") if shown is None else shown
    source = {"file": "perils.csv", "column": "peril"}
    peril = column("peril", options=["Fire", "Storm"], index="values", options_source=source)
    line, name = column("line", "int", index="numbered"), column("name", index="typed")
    worth = column("worth", "float")
    tables: dict[str, tuple[list[Any], list[Any]]] = {
        "policy": (
            [
                column("limit", "float"),
                *(column(box, "bool") for box in ("cover", "crewed", "laid_up")),
            ],
            [column("excess", "float"), column("towed", "bool")],
        ),
        "gear": (
            [line, column("item"), worth, column("hired", "bool")],
            [column("port"), column("spare", "bool")],
        ),
        "craft": ([name, worth], [column("afloat", "bool")]),
        "perils": ([peril, worth], [column("agreed", "bool")]),
        "deck": ([column("cargo"), column("lashed", "bool")], [column("covered", "bool")]),
    }
    one = ("policy", "deck")
    form = tables_form(
        [
            {"name": table, "rows": "one" if table in one else "many", "inputs": [*always, *some]}
            for table, (always, some) in tables.items()
        ]
    )
    sides = [
        (table, [each["name"] for each in columns if each.get("index") != "numbered"], when)
        for table, (always, some) in tables.items()
        for columns, when in ((always, None), (some, shown))
    ]
    if port is not None:
        sides = [
            (of, [each for each in names if each != "port"], when) for of, names, when in sides
        ]
        sides.append(("gear", ["port"], port))
    return on_sheets(form, *sides)


#: What an MTA's sheets hold of the MTA itself.
ENTRY = {"transaction_details": [{"transaction_type": "mta"}]}


def opened(form: FormSpec, policy: Mapping[str, Any]) -> Sheets:
    """The sheets of an MTA of *policy* as the app opens them."""
    rows = {name: part if isinstance(part, list) else [part] for name, part in policy.items()}
    values, dropped = cells(form, {**rows, **ENTRY})
    assert dropped == []
    return {name: [dict(row) for row in held] for name, held in values.items()}


def mta(form: FormSpec, policy: Mapping[str, Any], *edits: Edit) -> dict[str, Any]:
    """The policy an MTA of *policy* leaves with *edits* typed on it, and leaves again once it is
    saved and opened, or a change of it is made in Preview."""
    sheets = opened(form, policy)
    for edit in edits:
        edit(sheets)

    def left(held: Sheets) -> dict[str, Any]:
        request = entry_rows(form, held, {"inputs": policy}).request
        del request["haute_previous"]
        del request["transaction_details"]
        return request

    after = left(sheets)
    assert left(opened(form, after)) == after
    assert left({**opening_cells(form, after), **ENTRY}) == after
    return after


def filled(policy: Mapping[str, Any]) -> dict[str, Any]:
    """*policy* without what it holds nothing in, as an MTA's request leaves it out."""

    def row(held: Mapping[str, Any]) -> dict[str, Any]:
        return {name: value for name, value in held.items() if value is not None}

    parts = {n: [*map(row, p)] if isinstance(p, list) else row(p) for n, p in policy.items()}
    return {name: part for name, part in parts.items() if part}


def held_by(versions: Versions, *made: int) -> dict[str, Any]:
    """The policy of *versions* with those MTAs *made*, which can be read in one way."""
    [policy] = versions.readings(made)
    return filled(policy)


def typed(table: str, at: int = 0, **values: str | bool | None) -> Edit:
    """Types each of *values* on line *at* of *table*, None clearing its cell."""

    def edit(sheets: Sheets) -> None:
        rows = sheets.setdefault(table, [])
        while len(rows) <= at:
            rows.append({})
        rows[at].update({name: value for name, value in values.items() if value is not None})
        for name in [name for name, value in values.items() if value is None]:
            rows[at].pop(name, None)

    return edit


def off(table: str, at: int) -> Edit:
    return lambda sheets: sheets[table].__delitem__(at)


def on(table: str, at: int, **values: str | bool) -> Edit:
    """Puts a line holding *values* on *table* above the one at *at*."""
    return lambda sheets: sheets.setdefault(table, []).insert(at, dict(values))


FLEET = fleet()
UNCOVERED = typed("policy", cover=False)
#: A policy sold before the form gained ``laid_up`` and ``hired``, and hid its excess, which its
#: cover's being unticked does now, with a line whose item it has lost, and a gap below that.
SOLD: dict[str, Any] = {
    "policy": {
        "limit": 5.0,
        "cover": False,
        "crewed": True,
        "laid_up": None,
        "excess": 7.0,
        "towed": None,
    },
    "gear": [
        {"line": 1, "item": "Winch", "worth": 3.0, "hired": None, "port": None, "spare": None},
        {"line": 2, "item": None, "worth": None, "hired": False, "port": None, "spare": None},
        {"line": 4, "item": "Pump", "worth": 4.0, "hired": True, "port": "Hull", "spare": True},
    ],
    "craft": [{"name": "Tug", "worth": 9.0, "afloat": None}],
    "perils": [{"peril": "Fire", "worth": None, "agreed": None}],
    "deck": {"cargo": None, "lashed": None, "covered": None},
}
HELD = filled(SOLD)
WINCH, SHELF, PUMP = HELD["gear"]
#: What each edit leaves otherwise than the policy, by table; the rest is as it was sold.
TYPED: dict[str, tuple[Edit, dict[str, Any]]] = {
    "nothing": (lambda sheets: None, {}),
    "a value over another": (
        typed("policy", limit="6"),
        {"policy": {**HELD["policy"], "limit": 6.0}},
    ),
    "a value as it was": (typed("policy", limit=" 5.00 "), {}),
    "a value where its sheet hides it": (typed("policy", excess="9", towed=True), {}),
    "ticks in boxes that hold nothing": (
        lambda sheets: (typed("policy", laid_up=True)(sheets), typed("gear", hired=True)(sheets)),
        {
            "policy": {**HELD["policy"], "laid_up": True},
            "gear": [{**WINCH, "hired": True}, SHELF, PUMP],
        },
    ),
    "ticks taken out": (
        lambda sheets: (
            typed("policy", crewed=False)(sheets),
            typed("gear", 3, hired=None)(sheets),
        ),
        {
            "policy": {**HELD["policy"], "crewed": False},
            "gear": [WINCH, SHELF, {**PUMP, "hired": False}],
        },
    ),
    "a cell cleared": (
        typed("gear", worth=None),
        {"gear": [{"line": 1, "item": "Winch"}, SHELF, PUMP]},
    ),
    "all of a line cleared": (typed("gear", item="", worth=" "), {"gear": [SHELF, PUMP]}),
    # A line that says nothing the policy said of any is one taken off and another put on.
    "all of a line typed over": (
        typed("gear", item="Saw", worth="8"),
        {"gear": [{"line": 1, "item": "Saw", "worth": 8.0, "hired": False}, SHELF, PUMP]},
    ),
    "all that shows of a line typed over, which holds more than that": (
        typed("gear", 3, item="Saw", worth="8", hired=None),
        {"gear": [WINCH, SHELF, {**PUMP, "item": "Saw", "worth": 8.0, "hired": False}]},
    ),
    # Nothing shows on it, so it is no row, as on a quote.
    "all that shows of that line cleared": (
        typed("gear", 3, item=None, worth=None, hired=None),
        {"gear": [WINCH, SHELF]},
    ),
    "a tick in the line whose item is lost": (
        typed("gear", 1, hired=True),
        {"gear": [WINCH, {"line": 2, "hired": True}, PUMP]},
    ),
    "that line taken off": (off("gear", 1), {"gear": [WINCH, {**PUMP, "line": 3}]}),
    "the line above it taken off": (
        off("gear", 0),
        {"gear": [{**SHELF, "line": 1}, {**PUMP, "line": 3}]},
    ),
    "a line put above it": (
        on("gear", 0, item="Saw"),
        {
            "gear": [
                # Its boxes unticked, as on a quote.
                {"line": 1, "item": "Saw", "hired": False},
                {**WINCH, "line": 2},
                {**SHELF, "line": 3},
                {**PUMP, "line": 5},
            ]
        },
    ),
    "the cover's tick, which shows what it hid": (
        typed("policy", cover=True),
        {
            "policy": {**HELD["policy"], "cover": True, "towed": False},
            "gear": [{**WINCH, "spare": False}, {**SHELF, "spare": False}, PUMP],
            "craft": [{"name": "Tug", "worth": 9.0, "afloat": False}],
            "perils": [{"peril": "Fire", "agreed": False}],
        },
    ),
    "the cover's tick, and on what that shows": (
        typed("policy", cover=True, excess="8", towed=True),
        {
            "policy": {**HELD["policy"], "cover": True, "excess": 8.0, "towed": True},
            "gear": [{**WINCH, "spare": False}, {**SHELF, "spare": False}, PUMP],
            "craft": [{"name": "Tug", "worth": 9.0, "afloat": False}],
            "perils": [{"peril": "Fire", "agreed": False}],
        },
    ),
    "another name": (typed("craft", name="Barge"), {"craft": [{"name": "Barge", "worth": 9.0}]}),
    "a name alone": (on("craft", 1, name="Yacht"), {"craft": [*HELD["craft"], {"name": "Yacht"}]}),
    # Two of one name, and one of none, are refused by whoever reads them.
    "a name twice": (
        on("craft", 1, name="Tug", worth="1"),
        {"craft": [*HELD["craft"], {"name": "Tug", "worth": 1.0}]},
    ),
    "no name": (on("craft", 1, worth="1"), {"craft": [*HELD["craft"], {"worth": 1.0}]}),
    "0 on the row of a value the policy has none of": (
        typed("perils", 1, worth="0"),
        {"perils": [{"peril": "Fire"}, {"peril": "Storm", "worth": 0.0}]},
    ),
    "a table the policy holds nothing in": (
        typed("deck", cargo="Timber"),
        {"deck": {"cargo": "Timber", "lashed": False}},
    ),
    "a tick in a table the policy holds nothing in": (
        typed("deck", lashed=True),
        {"deck": {"lashed": True}},
    ),
}


@pytest.mark.parametrize("what", TYPED)
def test_an_mta_holds_its_policy_but_for_what_is_typed_on_it(what: str) -> None:
    edit, changed = TYPED[what]

    assert mta(FLEET, SOLD, edit) == {**HELD, **changed}


def test_what_is_typed_hides_what_the_policy_showed_and_the_lines_that_showed_nothing_else() -> (
    None
):
    """A line that showed nothing before is there still: nothing typed hid it."""
    line = {"line": 1, "item": None, "worth": None, "hired": None, "port": None, "spare": None}
    policy = {
        **SOLD,
        "policy": {**SOLD["policy"], "cover": True, "towed": True},
        "gear": [
            {**line, "item": "Winch", "port": "Hull", "spare": True},
            {**line, "line": 2, "port": "Leith"},
            {**line, "line": 3, "spare": False},
        ],
    }

    after = mta(FLEET, policy, typed("policy", cover=False))

    held = filled(policy)
    del held["policy"]["excess"], held["policy"]["towed"]
    held["policy"]["cover"] = False
    # Its unticked box is hidden with the rest, so the last line holds nothing and is no row.
    assert after == {**held, "gear": [{"line": 1, "item": "Winch"}]}


def test_a_line_with_nothing_but_unticked_boxes_is_there_whichever_the_mta_hides_or_shows() -> None:
    """As one whose item the form has lost is, by its place where no row has just the same boxes."""
    lines = [
        {"line": 1, "item": "Winch"},
        {"line": 2, "hired": False, "spare": False},
        {"line": 3, "item": "Pump"},
        {"line": 4, "hired": False},
    ]
    policy = {**SOLD, "gear": lines}
    shown, hidden = (
        {**policy["policy"], "cover": cover, "towed": False} for cover in (True, False)
    )

    uncovered = mta(FLEET, {**policy, "policy": shown}, typed("policy", cover=False))
    assert uncovered["gear"] == [lines[0], {"line": 2, "hired": False}, *lines[2:]]
    covered = mta(FLEET, {**policy, "policy": hidden}, typed("policy", cover=True))
    assert covered["gear"] == [
        {**lines[0], "spare": False},
        lines[1],
        {**lines[2], "spare": False},
        {**lines[3], "spare": False},
    ]
    # A box ticked and unticked again, and the first of the two taken off.
    assert mta(FLEET, {**policy, "policy": shown}, typed("gear", 3, spare=False))["gear"] == lines
    assert mta(FLEET, {**policy, "policy": shown}, off("gear", 1))["gear"] == [
        lines[0],
        {**lines[2], "line": 2},
        {**lines[3], "line": 3},
    ]


#: A line the form has lost all but an unticked box of, between others it holds a box or more of.
BARE: list[dict[str, Any]] = [
    {"line": 1, "item": "Winch", "worth": 3.0},
    {"line": 2, "hired": False},
    {"line": 3, "hired": True},
    {"line": 4, "hired": True},
]
_, SECOND, *BELOW = BARE
ADDED = {"item": "Saw", "hired": False, "spare": False}


@pytest.mark.parametrize(
    ("edits", "lines"),
    [
        # Which makes it look like each of those below it.
        ([typed("gear", 1, hired=True)], [{**SECOND, "hired": True}, *BELOW]),
        ([typed("gear", 1, item="Saw")], [{**SECOND, "item": "Saw"}, *BELOW]),
        (
            [typed("gear", 1, spare=False), on("gear", 1, item="Saw")],
            [{**ADDED, "line": 2}, *({**row, "line": row["line"] + 1} for row in BARE[1:])],
        ),
        # Hidden before it was saved.
        ([typed("gear", 1, port="Hull"), typed("policy", cover=False)], BARE[1:]),
    ],
    ids=[
        "a box of it ticked",
        "an item typed on it",
        "a line put on above it",
        "what is hidden typed on it",
    ],
)
def test_a_line_of_unticked_boxes_alone_is_told_by_its_place(
    edits: list[Edit], lines: list[dict[str, Any]]
) -> None:
    """Its other box, which the form has gained since, holds nothing still."""
    policy = {**SOLD, "policy": {**SOLD["policy"], "cover": True}, "gear": BARE}

    assert mta(FLEET, policy, *edits)["gear"] == [BARE[0], *lines]


def test_a_line_that_shares_a_cell_with_a_row_is_it_before_one_told_by_its_place() -> None:
    winch, pump = {"item": "Winch", "spare": False}, {"line": 3, "item": "Pump"}
    lines = [{"line": 1, "hired": False}, {**winch, "line": 2}, pump]
    policy = {**SOLD, "policy": {**SOLD["policy"], "cover": True}, "gear": lines}
    edits = off("gear", 0), typed("gear", worth="9"), on("gear", 1, item="Saw")

    assert mta(FLEET, policy, *edits)["gear"] == [
        {**winch, "line": 1, "worth": 9.0},
        {**ADDED, "line": 2},
        pump,
    ]


#: Lines of one port each, which a condition added since hides, and of what else shows on them.
BERTHS = fleet(port=ticked("laid_up"))
BERTHED: dict[str, Any] = {
    **SOLD,
    "policy": {**SOLD["policy"], "cover": True, "towed": True},
    "gear": [
        {"line": 1, "port": "Leith", "spare": True},
        {"line": 2, "port": "Leith", "spare": False},
        {"line": 3, "port": "Leith"},
    ],
}


def test_a_line_that_goes_is_none_of_those_left_however_alike_they_are() -> None:
    """The first shows its ticked box alone, which the cover's being unticked hides; the others
    showed nothing typed, so they are there as they were."""
    left = [{"line": 2, "port": "Leith"}, {"line": 3, "port": "Leith"}]

    assert mta(BERTHS, BERTHED, UNCOVERED)["gear"] == left
    # Typed on as well it is there, with the port it had.
    retyped = mta(BERTHS, BERTHED, UNCOVERED, typed("gear", item="Saw"))
    assert retyped["gear"] == [{"line": 1, "item": "Saw", "port": "Leith"}, *left]


@pytest.mark.parametrize(
    ("edit", "lines"),
    [
        (typed("gear", item="Saw"), (1, 2)),
        (on("gear", 1, item="Saw"), (2, 3)),
        (on("gear", 0, item="Saw"), (1, 3)),
    ],
    ids=["typed on it", "put on below it", "put on above it"],
)
def test_a_line_is_a_new_one_where_nothing_is_left_of_the_one_it_took_the_place_of(
    edit: Edit, lines: tuple[int, int]
) -> None:
    """All that showed on that one is hidden, so it is gone once the MTA is saved: and the other is
    the same then, its box unticked as on any line put on, though that one held nothing in it."""
    policy = {**BERTHED, "gear": [{"line": 1, "spare": True}, {"line": 2, "item": "Pump"}]}

    after = mta(FLEET, policy, UNCOVERED, edit)

    saw, pump = lines
    assert after["gear"] == [
        {"line": saw, "item": "Saw", "hired": False},
        {"line": pump, "item": "Pump"},
    ]


def test_a_line_that_shows_nothing_on_either_is_the_policys_still() -> None:
    saw = {"line": 3, "item": "Saw", "worth": 1.0}
    policy = {**SOLD, "gear": [{"line": 1, "port": "Leith"}, {"line": 2, "spare": True}, saw]}

    assert mta(FLEET, policy)["gear"] == policy["gear"]
    assert mta(FLEET, policy, typed("gear", 2, worth="2"))["gear"] == [
        *policy["gear"][:2],
        {**saw, "worth": 2.0},
    ]


def test_a_detail_of_the_quote_is_the_mtas_whatever_hides_it() -> None:
    """As every request holds them all."""
    form = on_sheets(
        FLEET, ("policy", ["cover"], None), ("quote_details", ["insured"], ticked("cover"))
    )
    policy = {**SOLD, "quote_details": {"insured": "Acme"}}
    policy["policy"] = {"cover": True}

    uncovered = typed("policy", cover=False)
    assert mta(form, policy, uncovered)["quote_details"]["insured"] == "Acme"
    renamed = typed("quote_details", insured="Beta")
    assert mta(form, policy, uncovered, renamed)["quote_details"]["insured"] == "Beta"


def test_a_tick_is_typed_over_the_number_one() -> None:
    """Which it is no reading of, so that whoever reads the request refuses it."""
    policy = {**SOLD, "policy": {**SOLD["policy"], "limit": 1.0}}

    assert mta(FLEET, policy, typed("policy", limit=True))["policy"]["limit"] is True


def test_a_line_carried_for_what_no_sheet_shows_is_a_row_where_the_policy_has_none() -> None:
    sheets = opened(FLEET, SOLD)
    typed("perils", 1, lost="5")(sheets)
    typed("gear", 5, lost="6")(sheets)

    entry = entry_rows(FLEET, sheets, {"inputs": SOLD}, carried=lambda line: "lost" in line)
    kept, numbers = entry.request, entry.numbers

    assert kept["perils"] == [{"peril": "Fire"}, {"peril": "Storm"}]
    assert kept["gear"][:3] == HELD["gear"]
    assert (numbers["perils"], numbers["gear"]) == ([1, 2], [1, 2, 4, 6])
    # Which nothing says is held, it is none.
    request = entry_rows(FLEET, sheets, {"inputs": SOLD}).request
    assert (request["perils"], request["gear"]) == (HELD["perils"], HELD["gear"])


def test_blank_lines_are_not_weighed_as_what_a_row_became(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A grid shows many more than are filled."""
    from haute import _workbench_differences

    saw = {**PUMP, "item": "Saw", "port": "Oslo"}
    policy = {**SOLD, "gear": [{**PUMP, "line": 1}, {**saw, "line": 2}]}
    edits = (typed("gear", 0, worth="8"), typed("gear", 1, worth="9"), on("gear", 0), on("gear", 0))
    monkeypatch.setattr(_workbench_differences, "_WEIGHED", 4)

    assert mta(FLEET, policy, *edits)["gear"] == [
        {**PUMP, "line": 3, "worth": 8.0},
        {**saw, "line": 4, "worth": 9.0},
    ]


@pytest.mark.parametrize("policy", [SOLD, BERTHED, {}], ids=["sold", "hidden", "nothing"])
def test_a_change_made_in_preview_opens_on_the_cells_the_app_opens_it_on(
    policy: dict[str, Any],
) -> None:
    """All of them whatever its version's sheets show, a line below a gap at its number."""
    form = BERTHS if policy is BERTHED else FLEET

    assert {**opening_cells(form, filled(policy)), **ENTRY} == opened(form, policy)


def test_a_change_made_in_preview_opens_with_nothing_its_version_took_off_the_policy() -> None:
    """It is still on that one's sheets, which hide it."""
    covered = {"policy": {**SOLD["policy"], "cover": True}}
    sheets = opened(FLEET, covered)
    UNCOVERED(sheets)
    assert sheets["policy"][0]["excess"] == "7"

    version = entry_request(FLEET, sheets, {"inputs": covered, "charges": []})

    [policy] = opening_cells(FLEET, version)["policy"]
    assert policy == {"limit": "5", "cover": False, "crewed": True}


def test_a_line_numbered_in_text_opens_at_its_number_and_names_in_the_order_priced() -> None:
    """In which the version the change is compared with holds them too."""
    form = _in_text()
    version = {
        "gear": [{"line": "2", "item": "Winch"}, {"line": "10", "item": "Pump"}],
        "craft": [{"name": "Tug"}, {"name": "Barge"}],
    }

    sheets = opening_cells(form, version)

    assert sheets["gear"] == [{}, {"item": "Winch"}, *[{}] * 7, {"item": "Pump"}]
    assert sheets["craft"] == [{"name": "Tug"}, {"name": "Barge"}]


def _in_text() -> FormSpec:
    """The fleet with its lines numbered in text."""
    document = FLEET.model_dump(mode="json")
    [gear] = [table for table in document["schema"]["tables"] if table["name"] == "gear"]
    next(each for each in gear["inputs"] if each["name"] == "line")["type"] = "str"
    return FormSpec.model_validate(document)


def test_a_line_kept_under_a_name_before_it_was_numbered_opens_in_preview_as_in_the_app() -> None:
    """After those with a number of their own, in the order kept."""
    form = _in_text()
    lines = [("Leeds", "Winch"), ("2", "Pump"), ("02", "Saw")]
    version = {"gear": [{"line": line, "item": item} for line, item in lines]}

    sheets = opening_cells(form, version)

    assert sheets["gear"] == [{}, {"item": "Pump"}, {"item": "Winch"}, {"item": "Saw"}]
    assert {**sheets, **ENTRY} == opened(form, version)


def test_lines_too_far_apart_for_a_sheet_open_no_more_in_preview_than_in_the_app() -> None:
    def version(line: int) -> dict[str, Any]:
        return {"gear": [{"line": 1, "item": "Winch"}, {"line": line, "item": "Pump"}]}

    furthest = version(MAX_NUMBERED_GAPS + 2)
    sheets = opening_cells(FLEET, furthest)
    assert len(sheets["gear"]) == MAX_NUMBERED_GAPS + 2
    assert {**sheets, **ENTRY} == opened(FLEET, furthest)

    said = "gear.line would create 10,001 empty rows in its numbered grid (limit 10,000)."
    with pytest.raises(RowGapsError, match=re.escape(said)):
        opening_cells(FLEET, version(MAX_NUMBERED_GAPS + 3))
    with pytest.raises(QuoteStoreError, match=re.escape(said)):
        opened(FLEET, version(MAX_NUMBERED_GAPS + 3))


@pytest.mark.parametrize("part", [5, "Winch", [5], [WINCH, None], {}, None])
def test_a_part_of_a_version_that_is_no_tables_rows_is_none_of_the_policys(part: Any) -> None:
    """It is refused where it is priced, not here."""
    sheets = opened(FLEET, SOLD)

    entry = entry_rows(FLEET, sheets, {"inputs": {**SOLD, "gear": part}})
    request, numbers = entry.request, entry.numbers

    assert request["gear"] == [
        {"line": 1, "item": "Winch", "worth": 3.0, "hired": False},
        {"line": 4, "item": "Pump", "worth": 4.0, "hired": True},
    ]
    assert numbers["gear"] == [1, 4]


CANCELLATION = {"transaction_type": "cancellation", "effective_date": "2026-08-08"}


@pytest.mark.parametrize("policy", [SOLD, BERTHED, {}], ids=["sold", "hidden", "nothing"])
def test_a_cancellation_holds_all_its_version_does_whatever_is_on_its_sheets(
    policy: dict[str, Any],
) -> None:
    form = BERTHS if policy is BERTHED else FLEET
    others = {"policy": [{"limit": "9", "crewed": True}], "gear": [{"item": "Saw"}]}

    for sheets in (opened(form, policy), {}, others):
        values = {**sheets, "transaction_details": [CANCELLATION]}
        request = entry_request(form, values, {"inputs": policy, "charges": []})

        own = request.pop("transaction_details")
        assert {name: own[name] for name in CANCELLATION} == CANCELLATION
        assert request == {**filled(policy), "haute_previous": {"inputs": policy, "charges": []}}


def test_what_the_app_sets_of_a_cancellation_is_its_own() -> None:
    policy = {**SOLD, "quote_details": {"insured": "Acme", "is_renewal": True}}
    details = {"quote_reference": "A-1", "quote_option": "2", "insured": "Beta"}
    values = {"quote_details": [details], "transaction_details": [CANCELLATION]}

    request = entry_request(FLEET, values, {"inputs": policy, "charges": []})

    own = {"quote_reference": "A-1", "quote_option": 2}
    assert request["quote_details"] == {**own, "insured": "Acme", "is_renewal": True}


CANCELLED = {"transaction_details": [CANCELLATION]}
#: A version's rows whose form has numbered them since, under what each was held by then.
UNDER_OTHER_KEYS = {0: "Hull", -4: "Oslo", 12: "Kiel", 2: "Leith"}


@pytest.mark.parametrize("entry", [ENTRY, CANCELLED], ids=["mta", "cancellation"])
def test_a_change_and_the_version_it_is_priced_against_are_on_the_same_lines(
    entry: Sheets,
) -> None:
    """A pipeline can price a row by its number, so one whose two sides number it differently is
    charged for what nobody typed."""
    held = [{"line": key, "item": item} for key, item in UNDER_OTHER_KEYS.items()]
    policy = {"policy": {"limit": 5.0, "cover": True}, "gear": held}
    previous = {"inputs": policy, "charges": [], "versions": [{"inputs": policy}]}

    request = entry_request(FLEET, {**opened(FLEET, policy), **entry}, previous)

    changed = request["haute_previous"]
    lines = [(row["line"], row["item"]) for row in request["gear"]]
    assert lines == [(2, "Leith"), (12, "Kiel"), (13, "Hull"), (14, "Oslo")]
    assert [(row["line"], row["item"]) for row in changed["inputs"]["gear"]] == lines
    # And so is each version of its term. All else is as it was given, and so is what the caller
    # holds.
    lined = {"inputs": {**policy, "gear": changed["inputs"]["gear"]}}
    assert changed == {**previous, **lined, "versions": [lined]}
    assert held == [{"line": key, "item": item} for key, item in UNDER_OTHER_KEYS.items()]


def test_only_an_editable_change_needs_a_sheet_position_for_every_preset() -> None:
    """One of a value the form no longer allows, which no sheet has a row for."""
    perils = [{"peril": "Fire"}, {"peril": "War", "worth": 9.0}]

    with pytest.raises(UnplacedRowsError) as refused:
        entry_request(FLEET, ENTRY, {"inputs": {"perils": perils}, "charges": []})
    assert refused.value.problem == (
        "the version it changes holds perils row 2 (War), which the form no longer allows, so the "
        "change would take that off the policy"
    )
    assert str(refused.value) == f"The change cannot be priced: {refused.value.problem}."
    cancelled = entry_request(FLEET, CANCELLED, {"inputs": {"perils": perils}, "charges": []})
    assert cancelled["perils"] == cancelled["haute_previous"]["inputs"]["perils"] == perils


@pytest.mark.parametrize("entry", [ENTRY, CANCELLED], ids=["mta", "cancellation"])
@pytest.mark.parametrize(
    "row",
    [
        pytest.param({"line": 3, "master": "Hope"}, id="a column taken off the form"),
        pytest.param({"line": 3, "item": None}, id="a column made an output"),
        pytest.param({"line": 3, "item": " \ufeff "}, id="blank output now an input"),
        pytest.param({"line": "Leeds"}, id="an index numbered since"),
    ],
)
def test_a_row_the_form_leaves_nothing_of_is_on_neither_side_of_a_change(
    row: dict[str, Any], entry: Sheets
) -> None:
    """By where all that was typed in it was."""
    saw = {"line": 1, "item": "Saw", "hired": False, "spare": False}
    previous = {"inputs": {"gear": [saw, row]}, "charges": []}

    request = entry_request(FLEET, {**opened(FLEET, {"gear": [saw]}), **entry}, previous)

    assert request["gear"] == request["haute_previous"]["inputs"]["gear"] == [saw]


def test_a_changes_request_is_read_by_its_version_and_a_quotes_is_what_its_sheets_send() -> None:
    previous = {"inputs": SOLD, "charges": []}
    sheets = opened(FLEET, SOLD)

    request = entry_request(FLEET, sheets, previous)
    assert (request["gear"][0], request["haute_previous"]) == (WINCH, previous)
    del sheets["transaction_details"]
    quote = entry_request(FLEET, sheets, None)
    shown = ("line", "item", "worth", "hired")
    assert quote["gear"] == [{**WINCH, "hired": False}, {name: PUMP[name] for name in shown}]
    assert "haute_previous" not in quote


# ── The policy with some of its MTAs made ───────────────────────────────────


#: The same policy with its cover ticked, which shows the rest of it, and two lines more: one of
#: which shows a box alone, the other an item with it.
COVERED: dict[str, Any] = {
    **SOLD,
    "policy": {**SOLD["policy"], "cover": True, "towed": True},
    "gear": [*SOLD["gear"], {"line": 5, "spare": True}, {"line": 6, "item": "Saw", "spare": True}],
}
EITHER, BOTH = (fleet(ticked("cover", "crewed", match=match)) for match in ("any", "all"))
#: Two MTAs of a policy, each of which hides or shows what the other types on or holds.
TOGETHER: dict[str, tuple[FormSpec, dict[str, Any], Edit, Edit]] = {
    "a value typed where the other's tick shows it": (
        FLEET,
        SOLD,
        typed("policy", cover=True),
        typed("policy", excess="8", towed=True),
    ),
    "a line put on where it does": (
        FLEET,
        SOLD,
        typed("policy", cover=True),
        on("gear", 0, item="Saw"),
    ),
    "a line that shows no more": (FLEET, COVERED, typed("policy", limit="6"), UNCOVERED),
    "one that does not beside others like it": (
        BERTHS,
        BERTHED,
        typed("policy", limit="6"),
        UNCOVERED,
    ),
    "a line that would show without what the other cleared": (
        FLEET,
        COVERED,
        typed("gear", 5, item=None),
        UNCOVERED,
    ),
    "what shows still by the box the other unticked": (
        EITHER,
        COVERED,
        typed("policy", crewed=False),
        UNCOVERED,
    ),
    "what shows once both have ticked theirs": (
        BOTH,
        {**SOLD, "policy": {**SOLD["policy"], "crewed": False}},
        typed("policy", cover=True),
        typed("policy", crewed=True),
    ),
}


@pytest.mark.parametrize("what", TOGETHER)
def test_an_mta_leaves_without_another_what_it_would_have_typed_on_the_policy_alone(
    what: str,
) -> None:
    form, policy, first, second = TOGETHER[what]
    one = mta(form, policy, first)
    both = mta(form, one, second)
    versions = Versions(form, [policy, one, both])

    # Each line where it would be, the blank ones counted.
    assert held_by(versions, 2) == filled(mta(form, policy, second))
    assert held_by(versions, 1) == filled(one)
    assert held_by(versions, 1, 2) == filled(both)


#: The form while everything on it showed, whatever was ticked.
ALWAYS = fleet({"match": "all", "conditions": []})


def test_what_an_mta_holds_where_a_condition_added_since_hides_it_is_what_it_left() -> None:
    one = mta(ALWAYS, COVERED, typed("policy", limit="6"))
    second = typed("policy", cover=False, excess="8")
    versions = Versions(FLEET, [COVERED, one, mta(ALWAYS, one, second)])

    assert held_by(versions, 2) == filled(mta(ALWAYS, COVERED, second))


def test_with_every_mta_up_to_one_made_a_line_that_one_left_is_there_though_nothing_shows() -> None:
    """The port was all it left there, which a condition added since hides."""
    one = mta(ALWAYS, SOLD, typed("policy", limit="6"))
    both = mta(ALWAYS, one, typed("gear", 3, item=None, worth=None, hired=None, spare=None))

    [policy] = Versions(FLEET, [SOLD, one, both]).readings([1, 2])

    assert policy["gear"][-1] == {"line": 4, "hired": False, "port": "Hull", "spare": False}
    assert filled(policy) == filled(both)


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


def sheet(rows: Sequence[Voyage | None]) -> dict[str, Any]:
    """:func:`voyages`, None a line left blank."""
    held = voyages(*[row or (None, None) for row in rows])["voyages"]
    return {"voyages": [line for line, row in zip(held, rows, strict=True) if row]}


def lines(version: Mapping[str, Any]) -> list[tuple[int, Any, Any]]:
    return [(row["voyage"], row["port"], row["days"]) for row in version["voyages"]]


def vessels(**worth: float) -> dict[str, Any]:
    """A version of the policy holding each vessel by its name, worth that."""
    return {"vessels": [{"vessel": name, "worth": held} for name, held in worth.items()]}


def rebuilt(versions: Sequence[Mapping[str, Any]], *made: int) -> dict[str, Any]:
    """The policy with those MTAs *made*, which can be read in one way."""
    [policy] = Versions(FORM, versions).readings(made)
    return policy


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


#: Three voyages with two blank lines, and what two MTAs do to them, by what that shows: with the
#: policy as the second alone leaves it.
SAILED = [LEITH, None, None, HULL, OSLO]
BLANKS: dict[str, tuple[list[Voyage | None], list[Voyage | None], list[Voyage | None]]] = {
    "each a row, on either side of them": (
        [("Leith", 4), None, None, HULL, OSLO],
        [("Leith", 4), None, None, ("Hull", 6), OSLO],
        [LEITH, None, None, ("Hull", 6), OSLO],
    ),
    "each a row put on one of them": (
        [LEITH, None, ("Bergen", 9), HULL, OSLO],
        [LEITH, ("Kiel", 1), ("Bergen", 9), HULL, OSLO],
        [LEITH, ("Kiel", 1), None, HULL, OSLO],
    ),
    "a row put on one, and one on a line put in between": (
        [LEITH, ("Bergen", 9), None, HULL, OSLO],
        [LEITH, ("Bergen", 9), ("Kiel", 1), None, HULL, OSLO],
        [LEITH, None, ("Kiel", 1), None, HULL, OSLO],
    ),
    "the row below them cleared, and the next changed": (
        [LEITH, None, None, None, OSLO],
        [LEITH, None, None, None, ("Oslo", 8)],
        [LEITH, None, None, HULL, ("Oslo", 8)],
    ),
}


@pytest.mark.parametrize("what", BLANKS)
def test_a_row_is_on_the_line_it_would_be_on_the_blank_ones_counted(what: str) -> None:
    """A pipeline can price it by its number."""
    one, both, second = BLANKS[what]
    versions = [sheet(SAILED), sheet(one), sheet(both)]

    assert lines(rebuilt(versions, 2)) == lines(sheet(second))
    for made in range(3):
        assert lines(rebuilt(versions, *range(1, made + 1))) == lines(versions[made])


def test_a_row_an_mta_hides_leaves_its_line_blank_but_for_one_put_on_it() -> None:
    """The third line shows no more once the cover is unticked, and an item is typed there."""
    gear = [{"line": 1, "item": "Winch"}, {"line": 2, "spare": True}, {"line": 3, "item": "Saw"}]
    policy = {"policy": {"limit": 5.0, "cover": True}, "gear": gear}
    one = mta(FLEET, policy, typed("gear", 0, worth="7"))
    both = mta(FLEET, one, UNCOVERED, typed("gear", 1, item="Rope"))

    [left] = Versions(FLEET, [policy, one, both]).readings([2])

    def named(held: Mapping[str, Any]) -> list[tuple[int, str]]:
        return [(row["line"], row["item"]) for row in held["gear"]]

    assert named(left) == named(both) == [(1, "Winch"), (2, "Rope"), (3, "Saw")]


def test_rows_further_apart_than_a_sheet_takes_leave_the_policy_unknown() -> None:
    apart = voyages(LEITH, HULL)
    apart["voyages"][1]["voyage"] = MAX_NUMBERED_GAPS + 3

    said = "voyages.voyage would create 10,001 empty rows in its numbered grid (limit 10,000)"
    with pytest.raises(UnknownPolicyError) as raised:
        rebuilt([apart, voyages(LEITH)], 1)
    assert str(raised.value) == said


def test_a_row_taken_off_by_an_mta_that_is_not_made_is_back_where_it_was() -> None:
    versions = [voyages(LEITH, HULL, OSLO), voyages(LEITH, OSLO), voyages(LEITH, ("Oslo", 8))]

    assert sailed(versions, 2) == [LEITH, HULL, ("Oslo", 8)]


def test_of_rows_exactly_alike_the_one_changed_is_one_the_policy_holds() -> None:
    """Two voyages alike: the first MTA took one off, and the second made the one left longer.
    Which of the two it was says nothing, but without the first there are two, one longer; and
    without the second, one."""
    versions = [voyages(LEITH, LEITH), voyages(LEITH), voyages(("Leith", 9))]

    either = [
        [(row["port"], row["days"]) for row in policy["voyages"]]
        for policy in Versions(FORM, versions).readings([2])
    ]
    assert sorted(either) == [[LEITH, ("Leith", 9)], [("Leith", 9), LEITH]]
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
        "the policy held perils row 3 (War) before, which the form no longer allows"
    )
    assert [row["peril"] for row in rebuilt(versions, 1)["perils"]] == ["Fire"]


def test_a_row_the_form_leaves_nothing_of_is_no_row_of_the_policy() -> None:
    """As one all of whose values were typed in a column that is an output since is."""

    def voyages(*ports: str | None) -> dict[str, Any]:
        rows = enumerate(ports, 1)
        return {"voyages": [{"voyage": at, "port": port} for at, port in rows]}

    # The first MTA took it off, and the second put another on.
    versions = [voyages("Leith", None), voyages("Leith"), voyages("Leith", "Oslo")]

    assert [row["port"] for row in rebuilt(versions, 1)["voyages"]] == ["Leith"]
    assert [row["port"] for row in rebuilt(versions, 2)["voyages"]] == ["Leith", "Oslo"]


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
            try:
                readings = policy.readings([order.index(whose) + 1 for whose in range(day)])
            except UnknownPolicyError as unknown:
                # They could be in too many orders, though which they are is known.
                assert str(unknown) == "the order of the rows of voyages is not known"
                continue
            for reading in readings:
                rows = [(row["port"], row["days"]) for row in reading["voyages"]]
                assert sorted(rows) == sorted(held.values()), (order, day)


@pr_budget(200)
@given(st.lists(st.lists(st.none() | ROWS, max_size=6), min_size=2, max_size=4))
def test_with_every_mta_up_to_one_made_the_policy_is_the_version_that_one_left(
    held: list[list[Voyage | None]],
) -> None:
    """However little one version has to do with the next, each row on its line."""
    versions = [sheet(rows) for rows in held]
    for last, version in enumerate(versions):
        assert lines(rebuilt(versions, *range(1, last + 1))) == lines(version)
