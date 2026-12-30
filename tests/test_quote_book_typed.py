"""An MTA is its policy and what is typed on it (specs/workbench): so one with nothing typed holds
what its policy was sold with and charges nothing, whatever the release it is made on shows, hides
or no longer has of that; and one typed on changes that alone."""

# The fixtures the files share are imported, and each test names those it takes.
# ruff: noqa: F811

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from itertools import permutations
from typing import Any

import pytest

import tests.test_quote_book_order as made_in
from haute._quote_store import AmendmentAnswer, QuoteBook, QuoteNotReadyError, Source
from haute._workbench_form import FormSpec
from haute._workbench_input import read_quote
from haute._workbench_tables import pipeline_tables
from haute._workbench_versions import entry_request
from tests._store_servers import Target
from tests._workbench_helpers import documented_sql, on_sheets, tables_form
from tests.test_quote_book import ANA, column, make, op, sql
from tests.test_quote_book import store as store
from tests.test_quote_book_changes import action
from tests.test_quote_book_order import (
    INCEPTION,
    Edit,
    Mta,
    Sheets,
    _changed,
    _nothing,
    _opened,
    _set,
    at_quote,
    bound,
    charges,
)
from tests.test_quote_store_compare import exported

LIMIT, COVER = column("limit", "float"), column("cover", "bool")
ITEM, WORTH, HIRED = column("item"), column("worth", "float"), column("hired", "bool")
CREWED, SPARE = column("crewed", "bool"), column("spare", "bool")
NOTE, REMARK = column("note"), column("remark")
#: What the pipeline writes in each where it is an output of a line: text that says nothing.
WRITTEN = {"note": "", "remark": "  "}
#: A field shown while the policy's cover is ticked, and one while it and another box are.
COVERED = {"table": "policy", "column": "cover", "op": "ticked"}
BOTH = {"match": "all", "conditions": [COVERED, {**COVERED, "column": "crewed"}]}


def _form(
    policy: Sequence[Mapping[str, Any]],
    gear: Sequence[Mapping[str, Any]] = (),
    perils: Sequence[Mapping[str, Any]] = (),
    deck: Sequence[Mapping[str, Any]] = (),
    line: str = "int",
    index: str = "numbered",
    priced: Sequence[Mapping[str, Any]] = (),
    known_by: str = "line",
    **shown: Mapping[str, Any],
) -> FormSpec:
    """A form of the columns of its tables, *policy* and *deck* of one row and the lines of gear
    *known_by* an index of the kind *index* in the type *line*, *priced* being their outputs, all
    but those on its sheet, each of *shown* while its condition holds."""
    tables: list[dict[str, Any]] = [{"name": "policy", "rows": "one", "inputs": [*policy]}]
    if gear:
        key = column(known_by, line, index=index)
        lines = {"inputs": [key, *gear], "outputs": [*priced]}
        tables.append({"name": "gear", "rows": "many", **lines})
    if perils:
        source = {"file": "perils.csv", "column": "peril"}
        peril = column("peril", options=["Fire", "Storm"], index="values", options_source=source)
        tables.append({"name": "perils", "rows": "many", "inputs": [peril, *perils]})
    if deck:
        tables.append({"name": "deck", "rows": "one", "inputs": [*deck]})
    fields = [
        (table["name"], [each["name"]], shown.get(each["name"]))
        for table in tables
        for each in table["inputs"]
        if each.get("index") != "numbered"
    ]
    return on_sheets(tables_form(tables), *fields)


@pytest.fixture
def priced_apart(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every row priced for being there, and every value on it, a box that holds nothing, one
    unticked and one ticked each at its own: all as the pipeline is given them, and dearer by what
    the policy's limit is. An output of :data:`WRITTEN` is what that says on every line."""

    def rated(request: Mapping[str, Any]) -> dict[str, Any]:
        tables = [t for t in pipeline_tables(made_in.FORM) if t.name != "transaction_details"]
        given = {name: part for name, part in request.items() if name != "transaction_details"}
        frames = read_quote(tables, given)
        premium, limit = 1_000.0, 0.0
        for table in tables:
            if table.name == "quote_details":
                continue
            for row in frames[table.port].to_dicts():
                premium += 50.0
                for name, value in row.items():
                    if value is None or isinstance(value, bool):
                        premium += {None: 100.0, False: 200.0, True: 300.0}[value]
                    elif name == "limit":
                        limit = value
                    elif name not in ("quote_reference", "quote_option", "line", "peril"):
                        premium += value * 3 if isinstance(value, float) else 7.0
        amounts = {"full_term_premium": round(premium * (1 + limit / 100), 2), "fee": 0.0}
        answer: dict[str, Any] = {"transaction_details": amounts}
        for table in made_in.FORM.data_schema.tables:
            written = {
                each.name: WRITTEN[each.name] for each in table.outputs if each.name in WRITTEN
            }
            if written and table.index is not None:
                key = table.index.name
                answer[table.name] = [{key: row[key], **written} for row in request[table.name]]
        return answer

    monkeypatch.setattr(made_in, "rated", rated)


@pytest.fixture
def priced_by_line(monkeypatch: pytest.MonkeyPatch, priced_apart: None) -> None:
    """The same, and each line dearer by what its worth is for each line it is down the sheet, one
    known by no number as far down as none is."""
    rated = made_in.rated

    def by_line(request: Mapping[str, Any]) -> dict[str, Any]:
        answer = rated(request)
        for row in request["gear"]:
            key = str(row["line"])
            down = int(key) if key.lstrip("-").isdigit() else 40
            answer["transaction_details"]["full_term_premium"] += down * (row.get("worth") or 0.0)
        return answer

    monkeypatch.setattr(made_in, "rated", by_line)


class Sold:
    """A policy sold on one form, and changed on the one a release since has."""

    def __init__(
        self, store: Target, monkeypatch: pytest.MonkeyPatch, form: FormSpec, typed: Sheets
    ) -> None:
        self._store, self._monkeypatch = store, monkeypatch
        monkeypatch.setattr(made_in, "FORM", form)
        details = {"quote_details": made_in.POLICY["quote_details"]}
        monkeypatch.setattr(made_in, "POLICY", {**details, **typed})
        store.make(form)
        with _opened(store) as book:
            self.stands = bound(book)

    def released(self, form: FormSpec) -> None:
        self._store.make(form, base=made_in.FORM)
        self._monkeypatch.setattr(made_in, "FORM", form)

    def changed(self, *mtas: Mta) -> None:
        """Each of *mtas* made and actioned in that order, each saved again as it opens, which
        leaves what it holds and charges as they were."""
        with _opened(self._store) as book:
            for mta in mtas:
                quote = at_quote(book, self.stands, mta)
                of = quote.option, quote.reference
                was = self.held(*of), charges(self._store, quote.reference)
                again = {k: [dict(row) for row in rows] for k, rows in _values(book, quote).items()}
                quote = made_in.saved(book, quote, again)
                assert (self.held(*of), charges(self._store, quote.reference)) == was
                self.stands = action(book, quote)

    def held(self, option: int, reference: str = "A-1") -> dict[str, list[tuple[Any, ...]]]:
        """Every value the store holds of *option*, its kept columns' among them, by table, its
        rows in one order whichever a database gives them in."""
        tables = [
            table.name
            for table in made_in.FORM.data_schema.tables
            if table.name not in ("quote_details", "transaction_details")
        ]
        of = f"WHERE quote_reference = '{reference}' AND quote_option = {option}"
        return {
            name: sorted(
                (row[2:] for row in sql(self._store, f"SELECT * FROM {name} {of}")), key=repr
            )
            for name in tables
        }

    @property
    def charged(self) -> list[float]:
        return charges(self._store)

    @property
    def premiums(self) -> list[tuple[float | None, float | None]]:
        """The full-term premiums the panel of the last MTA made shows, in the order of their
        dates: before and after the policy and each MTA of it."""
        with _opened(self._store) as book:
            charge = book.read(self.stands.reference, self.stands.option).charge
        assert charge is not None
        return [(line.before, line.after) for line in charge.by_date]


def _tables(form: FormSpec) -> list[Any]:
    return form.data_schema.tables


def _values(book: Any, quote: Any) -> Sheets:
    held: Sheets = book.read(quote.reference, quote.option).values
    return held


Seller = Callable[[FormSpec, Sheets], Sold]
Released = Callable[[FormSpec], None]


@pytest.fixture
def sold(store: Target, monkeypatch: pytest.MonkeyPatch, priced_apart: None) -> Seller:
    return lambda form, typed: Sold(store, monkeypatch, form, typed)


@pytest.fixture
def released(store: Target, monkeypatch: pytest.MonkeyPatch) -> Released:
    """A form released on the store, once the script its export writes has run there."""

    def to(form: FormSpec) -> None:
        store.script(exported(store, form))
        monkeypatch.setattr(made_in, "FORM", form)

    return to


FIVE = [{"limit": "5"}]
GEAR = [{"item": "Winch"}, {"item": "Pump"}, {"item": "Saw", "hired": True}]
PERILS = [{"peril": "Fire", "worth": "5"}, {"peril": "Storm", "hired": True}]
#: What a policy was sold with, and the form of a release since: by what that did to it.
SINCE: dict[str, tuple[FormSpec, Sheets, FormSpec]] = {
    "the fields of some lines are hidden and gone": (
        _form([LIMIT, COVER], [ITEM, WORTH, HIRED]),
        {
            "policy": FIVE,
            "gear": [{"item": "Winch"}, {"worth": "9"}, {"item": "Saw", "worth": "2"}],
        },
        _form([LIMIT, COVER], [ITEM, HIRED], item=COVERED),
    ),
    "nothing": (_form([LIMIT, COVER]), {"policy": FIVE}, _form([LIMIT, COVER])),
    "the only field typed beside a box is gone": (
        _form([LIMIT, COVER]),
        {"policy": FIVE},
        _form([COVER]),
    ),
    "the only field typed on a line is gone": (
        _form([LIMIT], [ITEM, HIRED]),
        {"policy": FIVE, "gear": GEAR},
        _form([LIMIT], [HIRED]),
    ),
    "the only field typed on one line of three is gone": (
        _form([LIMIT], [ITEM, WORTH]),
        {"policy": FIVE, "gear": [{"item": "Winch"}, {"worth": "9"}, {"item": "Pump"}]},
        _form([LIMIT], [ITEM]),
    ),
    "the only field typed on a value's row is gone": (
        _form([LIMIT], perils=[WORTH, HIRED]),
        {"policy": FIVE, "perils": PERILS},
        _form([LIMIT], perils=[HIRED]),
    ),
    "a field typed is hidden": (
        _form([LIMIT, COVER, WORTH]),
        {"policy": [{"limit": "5", "worth": "7"}]},
        _form([LIMIT, COVER, WORTH], worth=COVERED),
    ),
    "a box ticked and one unticked are hidden": (
        _form([LIMIT, COVER, HIRED, column("laid_up", "bool")]),
        {"policy": [{"limit": "5", "hired": True}]},
        _form([LIMIT, COVER, HIRED, column("laid_up", "bool")], hired=COVERED, laid_up=COVERED),
    ),
    # Which a line that shows something is asked for, and this one no longer does.
    "the only field typed on a line is hidden, and another is asked for": (
        _form([LIMIT, COVER], [ITEM, SPARE]),
        {"policy": FIVE, "gear": [{"item": "Winch"}, {"spare": True}]},
        _form([LIMIT, COVER], [{**ITEM, "required": True}, SPARE], spare=COVERED),
    ),
    "fields hidden are shown": (
        _form([LIMIT, COVER, HIRED], [ITEM, WORTH, SPARE], hired=COVERED, spare=COVERED),
        {"policy": FIVE, "gear": [{"item": "Winch"}, {"worth": "9"}]},
        _form([LIMIT, COVER, HIRED], [ITEM, WORTH, SPARE]),
    ),
}


@pytest.mark.parametrize("since", SINCE)
def test_an_mta_with_nothing_typed_is_its_policy_whatever_the_form_shows_of_it_since(
    sold: Seller, since: str
) -> None:
    before, typed, after = SINCE[since]
    policy = sold(before, typed)
    as_sold = policy.held(1)
    policy.released(after)
    kept = policy.held(1)
    assert [len(rows) for rows in kept.values()] == [len(rows) for rows in as_sold.values()]

    # In the order of their dates, and one dated before them both.
    policy.changed(*(Mta(day, _nothing) for day in ("2027-06-01", "2027-09-01", "2027-03-01")))

    assert policy.charged[1:] == [0.0, 0.0, 0.0]
    assert [policy.held(option) for option in (2, 3, 4)] == [kept] * 3
    # The quote's own is what it was sold at, before the release that shows it otherwise.
    [_, *changes] = policy.premiums
    [(before, after)] = set(changes)
    assert before == after is not None


def _off(at: int) -> Edit:
    return lambda sheets: sheets["gear"].__delitem__(at)


def _above(at: int) -> Edit:
    return lambda sheets: sheets["gear"].insert(at, {"hired": True})


def _ticked(at: int, hired: bool) -> Edit:
    return lambda sheets: sheets["gear"][at].update(hired=hired)


@pytest.mark.parametrize(
    ("edit", "lines", "dearer"),
    [
        (_ticked(0, True), [("Winch", True), ("Pump", False), ("Saw", True)], 100),
        # Nothing shows on it now that did, so it is no row, as on a quote.
        (_ticked(2, False), [("Winch", False), ("Pump", False), ("Saw", None)], -350),
        (_off(0), [("Pump", False), ("Saw", True)], -250),
        (_off(1), [("Winch", False), ("Saw", True)], -250),
        (_above(0), [(None, True), ("Winch", False), ("Pump", False), ("Saw", True)], 350),
        (_above(2), [("Winch", False), ("Pump", False), (None, True), ("Saw", True)], 350),
    ],
    ids=[
        "a box ticked",
        "the only box ticked of a line unticked",
        "the first line off",
        "one between two off",
        "a line above the first",
        "a line between two",
    ],
)
def test_a_line_that_shows_an_unticked_box_alone_is_changed_and_moves_as_any_other(
    sold: Seller, edit: Edit, lines: list[tuple[str | None, bool | None]], dearer: int
) -> None:
    """The items, which a release since has taken off the form, stay on the lines they are of."""
    before, typed, after = SINCE["the only field typed on a line is gone"]
    policy = sold(before, typed)
    policy.released(after)

    policy.changed(Mta(INCEPTION.isoformat(), edit))

    held = policy.held(2)["gear"]
    assert [(line, item, None if hired is None else bool(hired)) for line, item, hired in held] == [
        (at, item, hired) for at, (item, hired) in enumerate(lines, 1)
    ]
    # At 50 for a line, 200 for a box unticked and 300 for one ticked, a twentieth dearer.
    assert policy.charged[1:] == [round(dearer * 1.05, 2)]


#: Ten lines, which numbered in text SQL sorts as text: the tenth comes before the second.
TEN = [{"item": f"Item {at}", "worth": f"{at}"} for at in range(1, 11)]


def _dearer(sheets: Sheets) -> None:
    [tenth] = [row for row in sheets["gear"] if row["item"] == "Item 10"]
    tenth["worth"] = "20"


def test_a_line_sql_sorts_before_those_above_it_is_the_policys_own(
    sold: Seller, store: Target
) -> None:
    """Followed in the order of the sheets: in another, a line typed on would be taken for one put
    on in place of one taken off, and the box the form has gained since read as unticked on it."""
    policy = sold(_form([LIMIT], [ITEM, WORTH], line="str"), {"policy": FIVE, "gear": TEN})
    with _opened(store) as book:
        others = [bound(book, reference) for reference in ("A-2", "A-3")]
    policy.released(_form([LIMIT], [ITEM, WORTH, SPARE], line="str"))

    policy.changed(Mta(INCEPTION.isoformat(), _dearer))

    worth = {f"{at}": float(at) for at in range(1, 10)} | {"10": 20.0}
    assert sorted(policy.held(2)["gear"]) == sorted(
        (at, f"Item {at}", each, None) for at, each in worth.items()
    )
    # At three for each of what one is worth, a twentieth dearer.
    assert policy.charged[1:] == [round(30 * 1.05, 2)]

    came_to = []
    mtas = Mta("2027-03-01", _dearer), Mta("2027-09-01", _off(1))
    for stands, order in zip(others, permutations(mtas), strict=True):
        policy.stands = stands
        policy.changed(*order)
        total = round(sum(charges(store, stands.reference)), 2)
        came_to.append((policy.held(3, stands.reference), policy.premiums, total))
    in_date_order, backdated = came_to
    assert backdated == in_date_order


@pytest.mark.parametrize(
    ("type_", "keys"),
    [("str", {"0": 2, "1": 1, "Leeds": 3}), ("int", {"0": 3, "1": 1, "-3": 2})],
    ids=["str", "int"],
)
@pytest.mark.parametrize(
    "what",
    [
        "two out of order",
        pytest.param("a line off", marks=pytest.mark.repeats_sqlite),
        pytest.param("a worth", marks=pytest.mark.repeats_sqlite),
        "nothing",
    ],
)
def test_a_policy_sold_before_its_lines_were_numbered_is_changed_as_one_sold_since(
    sold: Seller,
    priced_by_line: None,
    store: Target,
    monkeypatch: pytest.MonkeyPatch,
    type_: str,
    keys: dict[str, int],
    what: str,
) -> None:
    """It is on its sheets by the lines its rows are given there, and so it is to the pipeline: by
    the key one was typed under, it would be priced as another row than the MTA holds, and be
    followed in another order than its sheets', its unticked boxes read as typed."""
    lines = [
        {"line": key, "item": f"Item {at}", "worth": f"{at * 10}"} for at, key in enumerate(keys, 1)
    ]
    typed = _form([LIMIT], [ITEM, WORTH], line=type_, index="typed")
    policy = sold(typed, {"policy": FIVE, "gear": lines})
    policy.released(_form([LIMIT], [ITEM, WORTH], line=type_))
    # One sold since holds them on the lines the first shows them on.
    placed = sorted(lines, key=lambda line: keys[line["line"]])
    since = [{name: line[name] for name in ("item", "worth")} for line in placed]
    monkeypatch.setitem(made_in.POLICY, "gear", since)
    with _opened(store) as book:
        other = bound(book, "A-2")
    policy.released(_form([LIMIT], [ITEM, WORTH, SPARE], line=type_))

    def worth(sheets: Sheets) -> None:
        sheets["gear"][0]["worth"] = "35"

    mtas = {
        "nothing": [Mta("2027-03-01", _nothing)],
        "a worth": [Mta("2027-03-01", worth)],
        "a line off": [Mta("2027-03-01", _off(0))],
        "two out of order": [Mta("2027-09-01", worth), Mta("2027-03-01", _off(1))],
    }[what]
    came_to = []
    for stands in (policy.stands, other):
        policy.stands = stands
        policy.changed(*mtas)
        held = [policy.held(at, stands.reference) for at in range(2, len(mtas) + 2)]
        came_to.append((held, charges(store, stands.reference)[1:], policy.premiums[1:]))

    before, after = came_to
    assert before == after
    if what == "nothing":
        assert before[1] == [0.0]


def test_a_line_kept_for_a_column_the_form_has_lost_is_counted_and_not_priced(
    sold: Seller, store: Target
) -> None:
    """It is blank on the sheets, so the policy is priced without it, as the MTA is: but the line
    below it is where it is on both."""
    gear = [
        {"line": "1", "item": "Winch"},
        {"line": "2", "worth": "9"},
        {"line": "Leeds", "item": "Pump"},
    ]
    policy = sold(
        _form([LIMIT], [ITEM, WORTH], line="str", index="typed"), {"policy": FIVE, "gear": gear}
    )
    policy.released(_form([LIMIT], [ITEM], line="str"))

    policy.changed(Mta(INCEPTION.isoformat(), _nothing), Mta(INCEPTION.isoformat(), _nothing))

    with _opened(store) as book:
        opens = book.read("A-1", 2)
        request = entry_request(made_in.FORM, opens.values, book.previous("A-1", 2))
    priced = [{"line": "1", "item": "Winch"}, {"line": "3", "item": "Pump"}]
    assert request["gear"] == request["haute_previous"]["inputs"]["gear"] == priced
    # Its line is no blank one, as a save keeps what it holds.
    assert opens.unshown == []
    kept = [("1", "Winch", None), ("2", None, 9.0), ("3", "Pump", None)]
    assert policy.held(2)["gear"] == kept
    assert policy.charged[1:] == [0.0, 0.0]


#: A policy's gear, sold on a form; the form of a release since that leaves nothing of its second
#: line, by what was typed there; and what the app calls that line as the policy opens.
LEFT_NOTHING: dict[str, tuple[FormSpec, list[dict[str, Any]], FormSpec, str]] = {
    "a name in the index before it was numbered": (
        _form([LIMIT], [ITEM], line="str", index="typed"),
        [
            {"line": "Bristol", "item": "Winch"},
            {"line": "Leeds"},
            {"line": "York", "item": "Pump"},
        ],
        _form([LIMIT], [ITEM], line="str"),
        "gear row 2 (Leeds)",
    ),
    "a number in it": (
        _form([LIMIT], [ITEM], index="typed"),
        [{"line": "1", "item": "Winch"}, {"line": "2"}, {"line": "3", "item": "Pump"}],
        _form([LIMIT], [ITEM]),
        "gear row 2",
    ),
    "a field made an output since": (
        _form([LIMIT], [ITEM, WORTH]),
        [{"item": "Winch"}, {"worth": "9"}, {"item": "Pump"}],
        _form([LIMIT], [ITEM], priced=[WORTH]),
        "gear row 2",
    ),
    # What the pipeline wrote there is text no sheet sends, which says nothing on one.
    "and an output with an empty text in it an input": (
        _form([LIMIT], [ITEM, WORTH], priced=[NOTE]),
        [{"item": "Winch"}, {"worth": "9"}, {"item": "Pump"}],
        _form([LIMIT], [ITEM, NOTE], priced=[WORTH]),
        "gear row 2",
    ),
    "and one with spaces alone in it": (
        _form([LIMIT], [ITEM, WORTH], priced=[REMARK]),
        [{"item": "Winch"}, {"worth": "9"}, {"item": "Pump"}],
        _form([LIMIT], [ITEM, REMARK], priced=[WORTH]),
        "gear row 2",
    ),
}


#: What is left of it: the lines above and below that one, where they were, as the index holds them.
LEFT_WITH = [("1", "Winch"), ("3", "Pump")], [(1, "Winch"), (3, "Pump")]


@pytest.mark.parametrize("what", LEFT_NOTHING)
def test_a_line_a_release_leaves_nothing_of_is_named_as_the_quote_opens_and_stops_no_change(
    sold: Seller, store: Target, what: str
) -> None:
    """The policy, and an MTA made of it before the release, which is saved as any other. A
    renewal is without the line, and a cancellation gives back what was paid."""
    before, gear, after, named = LEFT_NOTHING[what]
    policy = sold(before, {"policy": FIVE, "gear": gear})
    with _opened(store) as book:
        waiting = at_quote(book, policy.stands, Mta(INCEPTION.isoformat(), _nothing))
        assert book.read("A-1", 1).unshown == []
    policy.released(after)

    with _opened(store) as book:
        for option in (1, 2):
            opens = book.read("A-1", option)
            assert (opens.dropped, opens.unshown) == ([], [named])
        assert book.amending("A-1", 1).opened.unshown == [named]
        made_in.saved(book, waiting, _values(book, waiting))
        source = Source("A-1", 1, "renewal", continues=True)
        renewal = make(book, None, source=source, values=_values(book, policy.stands))
        for option in (2, renewal.option):
            assert [row[:2] for row in policy.held(option)["gear"]] in LEFT_WITH
            assert book.read("A-1", option).unshown == []
        details = {"effective_date": INCEPTION.isoformat(), "cancellation_reason": "Sold"}
        cancelled = _changed(book, policy.stands, "cancellation", details)
        action(book, made_in.saved(book, cancelled, _values(book, cancelled)))

    paid, waits, _, refund = policy.charged
    assert (waits, refund) == (0.0, -paid)


def _on_the_second_line(sheets: Sheets) -> None:
    sheets["gear"][1] = {**sheets["gear"][1], "item": "Crane"}


@pytest.fixture
def lines_apart(monkeypatch: pytest.MonkeyPatch, priced_apart: None) -> None:
    """Each line dearer the further down its sheet it is, by its number."""
    rated = made_in.rated

    def by_line(request: Mapping[str, Any]) -> dict[str, Any]:
        answer = rated(request)
        lines = (str(row["line"]) for row in request.get("gear") or ())
        down = sum(int(line) for line in lines if line.isdigit())
        answer["transaction_details"]["full_term_premium"] += 13.0 * down
        return answer

    monkeypatch.setattr(made_in, "rated", by_line)


@pytest.mark.parametrize("backdated", [True, False], ids=["dated before one since", "first"])
@pytest.mark.parametrize(
    "edit",
    [
        # Exercise every stored shape and both date orders on each server. Only the edit varies.
        _on_the_second_line,
        pytest.param(_off(0), marks=pytest.mark.repeats_sqlite),
        pytest.param(_off(-1), marks=pytest.mark.repeats_sqlite),
        pytest.param(_set("policy", {}, limit="10"), marks=pytest.mark.repeats_sqlite),
        pytest.param(_nothing, marks=pytest.mark.repeats_sqlite),
    ],
    ids=["the second line", "the one above it off", "the last line off", "the limit", "nothing"],
)
@pytest.mark.parametrize("what", LEFT_NOTHING)
def test_an_mta_of_a_policy_with_a_line_a_release_leaves_nothing_of_is_as_of_one_without_it(
    sold: Seller,
    lines_apart: None,
    store: Target,
    monkeypatch: pytest.MonkeyPatch,
    what: str,
    edit: Edit,
    backdated: bool,
) -> None:
    """One sold with that line of its sheet left blank. Nothing prices the line any more, so it is
    on neither side of what the MTA charges: nor of one dated before another, made before the
    release, that took it off."""
    before, gear, after, _ = LEFT_NOTHING[what]
    policy = sold(before, {"policy": FIVE, "gear": gear})
    if backdated:
        policy.changed(Mta("2027-09-01", _off(1)))
    policy.released(after)
    monkeypatch.setitem(made_in.POLICY, "gear", [{"item": "Winch"}, {}, {"item": "Pump"}])
    with _opened(store) as book:
        never = bound(book, "A-2")

    def comes_to() -> tuple[Any, ...]:
        with _opened(store) as book:
            quote = at_quote(book, policy.stands, Mta("2027-06-01", edit))
            charge = book.read(quote.reference, quote.option).charge
        assert charge is not None
        return policy.held(quote.option, quote.reference), charge.premium, charge.changed

    held, premium, changed = comes_to()
    policy.stands = never
    if backdated:
        # A row that was known by a number goes by it, so the one below that line stayed on its own.
        policy.changed(Mta("2027-09-01", _nothing if what == "a number in it" else _off(1)))

    assert comes_to() == (held, premium, changed)
    assert (premium.charged == 0.0) == (edit is _nothing)


def test_a_line_left_with_an_unticked_box_alone_is_named_and_is_a_line_of_an_mta_still(
    sold: Seller, store: Target
) -> None:
    """A quote's sheets say nothing of a box left unticked, so that line is a blank one of theirs,
    which a save and a renewal leave out. An MTA's say it of each box, so the line is on both sides
    of what it charges."""
    gear = [{"line": "Bristol", "item": "Winch"}, {"line": "Leeds"}]
    typed = _form([LIMIT], [ITEM, HIRED], line="str", index="typed")
    policy = sold(typed, {"policy": FIVE, "gear": gear})
    policy.released(_form([LIMIT], [ITEM, HIRED], line="str"))
    with _opened(store) as book:
        assert book.read("A-1", 1).unshown == ["gear row 2 (Leeds)"]

    policy.changed(Mta(INCEPTION.isoformat(), _set("policy", {}, limit="10")))

    assert [(line, item) for line, item, _ in policy.held(2)["gear"]] == [
        ("1", "Winch"),
        ("2", None),
    ]
    with _opened(store) as book:
        assert book.read("A-1", 2).unshown == []
    # 1,000 for the policy and 50 for its row, then for each line 50, its box unticked 200, and its
    # item 7 or, on the second, 100 for holding none: all dearer by five in the hundred.
    assert policy.charged[1:] == [round((1_050 + 257 + 350) * 0.05, 2)]


def test_an_old_version_whose_lines_are_far_apart_leaves_an_mta_dated_before_it_to_be_typed(
    sold: Seller, store: Target
) -> None:
    """Its keys were codes, before the index was numbered. No sheet takes them now, so the policy
    of its day is not rebuilt; but it is no version the MTA is made of, so that is saved."""
    form = _form([LIMIT], [ITEM], index="typed")
    gear = [{"line": "1", "item": "Winch"}, {"line": "10003", "item": "Pump"}]
    policy = sold(form, {"policy": FIVE, "gear": gear})
    policy.changed(Mta("2027-09-01", _off(1)))
    policy.released(_form([LIMIT], [ITEM]))

    with _opened(store) as book:
        quote = at_quote(book, policy.stands, Mta("2027-06-01", _nothing))
        charge = book.read("A-1", 3).charge
        assert charge is not None and charge.premium.charged is None
        assert charge.premium.why is not None
        assert charge.premium.why.startswith("gear.line would create 10,001 empty rows")

        sheets = _values(book, quote)
        sheets["transaction_details"][0] |= {"premium_override": "0", "override_reason": "None due"}
        assert action(book, made_in.saved(book, quote, sheets)).stage == "actioned"
    assert policy.charged[-1] == 0.0


#: The gear of a policy sold while each line was known by a name, one by nothing else.
NAMED = [{"line": "Bristol", "item": "Winch"}, {"line": "Leeds"}]


def _numbering_sql() -> list[str]:
    """The docs' statements for an index made Numbered, in the names of the gear here."""
    names = {"vessels": "gear", "vessel_name": "called", "vessel": "line", "ABC-1": "A-1"}
    return [
        re.sub("vessels|vessel_name|vessel|ABC-1", lambda name: names[name[0]], statement)
        for statement in documented_sql("Making an index Numbered", page="changes")
    ]


def _amended(book: QuoteBook, quote: Any, edit: Edit) -> None:
    """*quote* amended by *edit* of the sheets it opens on, keeping the price it has."""
    sheets = book.amending(quote.reference, quote.option).opened.values
    edit(sheets)
    over = {"values": sheets, "version": quote.version, "actor": ANA, "at": book.now()}
    changes = book.amendment(quote.reference, quote.option, **over).work.changes
    sent = {**over, "operation": op(), "changes": changes, "amended": "None", "stored": "None"}
    asked = book.amend(quote.reference, quote.option, **sent)
    answer = AmendmentAnswer(asked.confirm, "keep", "Agreed")
    book.amend(quote.reference, quote.option, **sent, answer=answer)


def test_the_docs_order_keeps_the_names_of_an_index_made_numbered(
    sold: Seller, released: Released, store: Target, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Making an index Numbered: its names copied into a field of their own, and again once the
    release has closed the quotes, for those saved since; then the script that opens them."""
    copy_names, _ = _numbering_sql()
    typed, called = {"line": "str", "index": "typed"}, column("called")
    policy = sold(_form([LIMIT], [ITEM], **typed), {"policy": FIVE, "gear": NAMED})
    store.script(exported(store, _form([LIMIT], [ITEM, called], **typed)))
    store.run(copy_names)
    # The app runs the release before until the next is out, and takes quotes.
    with _opened(store) as book:
        sheets, source = _values(book, policy.stands), Source("A-1", 1, "renewal", continues=True)
        draft = made_in.saved(book, make(book, "A-2", values=sheets), sheets)
        renewal = make(book, None, source=source, values=sheets)
        made_in.saved(book, renewal, _values(book, renewal))
        _amended(book, policy.stands, lambda sheets: sheets["gear"].append({"line": "Hull"}))

    release = _form([LIMIT], [ITEM, called], line="str", known_by="line_no")
    with monkeypatch.context() as out:
        out.setattr(made_in, "FORM", release)
        with _opened(store) as book:
            assert "gear.line_no" in str(book.mismatch("quote"))
    store.run(copy_names)
    released(release)

    names = {("A-1", 1): ["Bristol", "Hull", "Leeds"]}
    with _opened(store) as book:
        assert book.mismatch("quote") is None
        for of in (("A-1", 1), ("A-1", 2), ("A-2", 1)):
            gear = book.read(*of).values["gear"]
            assert [row["called"] for row in gear] == names.get(of, ["Bristol", "Leeds"])
        # Saved again, each is known by its line and has its name still.
        draft = book.get(draft.reference, draft.option)
        made_in.saved(book, draft, _values(book, draft))
        policy.stands = book.get("A-1", 1)
    assert policy.held(1, "A-2")["gear"] == [("1", "Winch", "Bristol"), ("2", None, "Leeds")]

    policy.changed(Mta(INCEPTION.isoformat(), _nothing))
    assert policy.charged[-1] == 0.0


def test_the_docs_sql_gives_back_the_name_a_line_is_left_blank_for(
    sold: Seller, released: Released, store: Target
) -> None:
    """Making an index Numbered without keeping its names: a row that held nothing else has its
    own still, whatever an amendment since has put beside it, and the app names it."""
    _, copy_named = _numbering_sql()
    typed, numbered = {"line": "str", "index": "typed"}, {"line": "str"}
    policy = sold(_form([LIMIT], [ITEM], **typed), {"policy": FIVE, "gear": NAMED})
    released(_form([LIMIT], [ITEM], **numbered))
    nothing = Mta(INCEPTION.isoformat(), _nothing)
    with _opened(store) as book:
        _amended(book, policy.stands, lambda sheets: sheets["gear"].append({"item": "Crane"}))
        policy.stands = book.get("A-1", 1)
        assert book.read("A-1", 1).unshown == ["gear row 4 (Leeds)"]

    released(_form([LIMIT], [ITEM, column("called")], **numbered))
    store.run(copy_named)

    held = [("1", "Winch", None), ("3", "Crane", None), ("Leeds", None, "Leeds")]
    assert sorted(policy.held(1)["gear"]) == held
    with _opened(store) as book:
        assert book.read("A-1", 1).unshown == []
    policy.changed(nothing)
    assert policy.held(2)["gear"][-1] == ("4", None, "Leeds")
    assert policy.charged[-1] == 0.0


@pytest.mark.parametrize("covered", [True, False], ids=["hides", "shows"])
def test_an_mta_that_moves_which_boxes_a_line_shows_leaves_the_rest_of_it(
    sold: Seller, covered: bool
) -> None:
    """On lines that show nothing but unticked boxes, the item of each off the form since."""
    lines = [{"item": "Winch"}, {"item": "Saw", "worth": "9"}, {"item": "Pump"}]
    policy = sold(
        _form([LIMIT, COVER], [ITEM, WORTH, HIRED, SPARE], hired=COVERED),
        {"policy": [{"limit": "5", "cover": covered}], "gear": lines},
    )
    policy.released(_form([LIMIT, COVER], [WORTH, HIRED, SPARE], hired=COVERED))

    policy.changed(Mta(INCEPTION.isoformat(), _set("policy", {}, cover=not covered)))

    hired = None if covered else False
    assert policy.held(2)["gear"] == [
        (1, "Winch", None, hired, False),
        (2, "Saw", 9.0, hired, False),
        (3, "Pump", None, hired, False),
    ]
    # At 200 for a box unticked, 300 for one ticked and 100 for one that holds nothing.
    assert policy.charged[1:] == [420.0 * (-1 if covered else 1)]


def _worth(item: str, worth: str) -> Edit:
    def edit(sheets: Sheets) -> None:
        [line] = [row for row in sheets["gear"] if row.get("item") == item]
        line["worth"] = worth

    return edit


WORTHS = {"Winch": "10", "Pump": "30", "Saw": "40"}
#: What two MTAs of a policy each do to its lines: the first, two left blank and two below them.
AROUND_BLANKS: dict[str, tuple[Edit, Edit]] = {
    "one above and one below them": (_worth("Winch", "20"), _worth("Pump", "50")),
    "each puts a line on one": (
        lambda sheets: sheets["gear"][1].update(item="Crane", worth="7"),
        lambda sheets: sheets["gear"][2].update(item="Rope", worth="9"),
    ),
    "one takes off the line below them": (_off(3), _worth("Saw", "50")),
}


@pytest.mark.parametrize("what", AROUND_BLANKS)
def test_a_line_priced_by_its_number_is_charged_the_same_whichever_mta_is_made_first(
    sold: Seller, priced_by_line: None, store: Target, what: str
) -> None:
    """The policy on a day before the last MTA made holds no version of its own: each of its lines
    is where it would be, the blank ones counted, as a pipeline can price it by its number."""
    winch, *rest = [{"item": i, "worth": w} for i, w in WORTHS.items()]
    gear = [winch, {}, {}, *rest]
    policy = sold(_form([LIMIT], [ITEM, WORTH]), {"policy": FIVE, "gear": gear})
    with _opened(store) as book:
        other = bound(book, "A-2")
    first, second = AROUND_BLANKS[what]
    mtas = Mta("2027-03-01", first), Mta("2027-09-01", second)

    came_to = []
    for stands, order in zip((policy.stands, other), permutations(mtas), strict=True):
        policy.stands = stands
        policy.changed(*order)
        total = round(sum(charges(store, stands.reference)), 2)
        came_to.append((policy.held(3, stands.reference), policy.premiums, total))

    in_date_order, backdated = came_to
    assert backdated == in_date_order


def _pump_off(sheets: Sheets) -> None:
    sheets["gear"] = [row for row in sheets["gear"] if row.get("item") != "Pump"]


#: A line put in from March where the pump is, which another MTA takes off from September.
CRANE_IN = Mta("2027-03-01", lambda sheets: sheets["gear"].insert(1, {"item": "Crane"}))
PUMP_OFF = Mta("2027-09-01", _pump_off)
WHERE_NOT_KNOWN = "the order of the rows of gear is not known"


def test_a_line_put_in_where_a_later_mta_took_one_off_is_charged_wherever_it_is(
    sold: Seller, store: Target
) -> None:
    """Made after it, nothing says whether the crane was above the pump: priced either way, the
    policy costs the same."""
    gear = [{"item": item, "worth": worth} for item, worth in WORTHS.items()]
    policy = sold(_form([LIMIT], [ITEM, WORTH]), {"policy": FIVE, "gear": gear})
    with _opened(store) as book:
        other = bound(book, "A-2")

    policy.changed(CRANE_IN, PUMP_OFF)
    in_date_order = policy.held(3), policy.premiums, round(sum(charges(store)), 2)
    policy.stands = other
    policy.changed(PUMP_OFF, CRANE_IN)
    backdated = policy.held(3, "A-2"), policy.premiums, round(sum(charges(store, "A-2")), 2)

    assert backdated == in_date_order


def test_a_line_put_in_where_a_later_mta_took_one_off_is_typed_where_its_number_is_priced(
    sold: Seller, priced_by_line: None, store: Target
) -> None:
    """Above the pump the policy cost one premium from March, and below it another."""
    gear = [{"item": item, "worth": worth} for item, worth in WORTHS.items()]
    policy = sold(_form([LIMIT], [ITEM, WORTH]), {"policy": FIVE, "gear": gear})
    policy.changed(PUMP_OFF)

    with _opened(store) as book:
        quote = at_quote(book, policy.stands, CRANE_IN)
        charge = book.read("A-1", 3).charge
        assert charge is not None
        assert (charge.premium.charged, charge.premium.why) == (None, WHERE_NOT_KNOWN)
        with pytest.raises(QuoteNotReadyError):
            action(book, quote)

        sheets = _values(book, quote)
        sheets["transaction_details"][0] |= {"premium_override": "9", "override_reason": "Agreed"}
        assert action(book, made_in.saved(book, quote, sheets)).stage == "actioned"
    assert policy.charged[-1] == 9.0


#: Two MTAs, what each types showing or making more only together: the form, and what each types.
TOGETHER: dict[str, tuple[FormSpec, Edit, Edit]] = {
    "a box that shows once both have ticked theirs": (
        _form([LIMIT, COVER, CREWED, HIRED], hired=BOTH),
        _set("policy", {}, cover=True),
        _set("policy", {}, crewed=True),
    ),
    "a box of each line that does": (
        _form([LIMIT, COVER, CREWED], [ITEM, HIRED], hired=BOTH),
        _set("policy", {}, cover=True),
        _set("policy", {}, crewed=True),
    ),
    "a box that shows once either has": (
        _form([LIMIT, COVER, CREWED, HIRED], hired={**BOTH, "match": "any"}),
        _set("policy", {}, cover=True),
        _set("policy", {}, crewed=True),
    ),
    "a table nothing was typed in": (
        _form([LIMIT], deck=[ITEM, COVER, HIRED]),
        lambda sheets: sheets.setdefault("deck", [{}])[0].update(item="Timber"),
        lambda sheets: sheets.setdefault("deck", [{}])[0].update(hired=True),
    ),
}


@pytest.mark.parametrize("what", TOGETHER)
def test_two_mtas_leave_one_policy_and_charge_the_same_whichever_is_made_first(
    sold: Seller, store: Target, what: str
) -> None:
    form, first, second = TOGETHER[what]
    gear = {"gear": [{"item": "Winch"}]} if "gear" in {t.name for t in _tables(form)} else {}
    policy = sold(form, {"policy": FIVE, **gear})
    mtas = Mta("2027-03-01", first), Mta("2027-09-01", second)

    came_to = []
    for at, order in enumerate(permutations(mtas), 1):
        reference = f"A-{at}"
        if at > 1:
            with _opened(store) as book:
                policy.stands = bound(book, reference)
        policy.changed(*order)
        total = round(sum(charges(store, reference)), 2)
        came_to.append((policy.held(3, reference), policy.premiums, total))

    in_date_order, backdated = came_to
    assert backdated == in_date_order
