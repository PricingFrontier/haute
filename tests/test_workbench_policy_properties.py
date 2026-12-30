"""An MTA is its policy and what is typed on it (specs/workbench), on random policies, each sold on
one form and changed on the one a release since has: an MTA with nothing typed on it holds what its
policy does and charges nothing, one saved again as it opens is as it was, and MTAs that touch
different things come to one policy and one total in whatever order they are made. Each is opened,
priced, charged and written by what the app and its store use, without a database, so that many can
be tried."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from itertools import permutations
from typing import Any

from hypothesis import Phase, find, given, reject, settings
from hypothesis import strategies as st

import tests.test_quote_book_order as made_in
from haute._quote_store._rows import KeptColumns, Rows, cells, input_rows, version_inputs
from haute._workbench_change import Pricer, entry_of, price_entry, work_out
from haute._workbench_form import FormSpec, SchemaTable
from haute._workbench_tables import quote_request
from haute._workbench_versions import entry_request, entry_rows
from tests._property_budget import pr_budget
from tests._workbench_helpers import on_sheets, tables_form
from tests.test_quote_book import column
from tests.test_quote_book_order import CRANE, DEARER, INCEPTION, Edit, Mta, Sheets, _nothing

STARTS = INCEPTION.isoformat()
#: Why the underwriter is asked for the premium of an MTA dated before others, naming the entry
#: that cannot be followed where that is one of those.
ASKED = re.compile(
    r"(A-1/\d+: )?(which rows of gear an MTA changed cannot be told apart"
    r"|the order of the rows of gear is not known)"
)


# ── A policy without a store ────────────────────────────────────────────────


def held(rows: Mapping[str, Rows], *aside: str) -> dict[str, list[str]]:
    """What *rows* hold but in the columns *aside*, by table, in no order, as a store gives none."""
    return {
        table: sorted(
            repr(sorted((n, v) for n, v in row.items() if v is not None and n not in aside))
            for row in each
        )
        for table, each in rows.items()
    }


class Policy:
    """A policy and the MTAs made of it: the rows a store would keep of each, with the values of
    the columns its form has lost, *kept*, and what each charges, priced by *rated*."""

    def __init__(
        self,
        form: FormSpec,
        rows: dict[str, Rows],
        rated: Callable[[Mapping[str, Any]], dict[str, Any]],
        kept: KeptColumns | None = None,
    ) -> None:
        self.form, self.versions = form, [rows]
        self._rated, self._kept = rated, kept
        policy = {**version_inputs(form, rows), "transaction_details": {"rating_date": STARTS}}
        self._made: list[dict[str, Any]] = []
        self._charged(STARTS, rated(policy)["transaction_details"]["full_term_premium"])

    @property
    def charges(self) -> list[float]:
        return [entry["premium_charged"] for entry in self._made]

    def opened(self, *, whole: bool = False) -> Sheets:
        """What the sheets of the last version hold as it opens; with *whole*, as a change is made
        of it, a box a quote holds unticked said to be."""
        values, dropped = cells(self.form, self.versions[-1], self._kept, whole=whole)
        assert not dropped
        return values  # type: ignore[return-value]

    def mta(self, mta: Mta) -> None:
        """*mta* made of the policy as it stands: started, typed on, saved and actioned."""
        details = {"transaction_type": "mta", "effective_date": mta.on, "rates_basis": mta.rates}
        self._save({**self.opened(whole=True), "transaction_details": [details]}, mta.on)
        sheets = self.opened()
        mta.edit(sheets)
        self._undo()
        self._save(sheets, mta.on)

    def saved_again(self) -> None:
        """The last MTA saved as it opens, before it was actioned."""
        sheets, on = self.opened(), self._made[-1]["from"]
        self._undo()
        self._save(sheets, on)

    def _undo(self) -> None:
        self.versions.pop()
        self._made.pop()

    def _save(self, sheets: Sheets, on: str) -> None:
        """An MTA of the policy as it stands whose sheets hold *sheets*, from the day *on*."""
        policy = version_inputs(self.form, self.versions[-1])
        identity = "A-1", len(self.versions) + 1
        previous: dict[str, Any] = {"inputs": policy, "charges": self._made}
        if any(entry["from"] > on for entry in self._made):
            previous["versions"] = [
                {
                    "option": entry["option"],
                    "from": entry["from"],
                    "overridden": False,
                    "inputs": version_inputs(self.form, version),
                }
                for entry, version in zip(self._made, self.versions, strict=True)
            ]
        prepared = entry_rows(self.form, sheets, previous)
        rows = input_rows(self.form, sheets, identity, self._kept, policy, prepared=prepared)
        # Interactive pricing and the prepared save must agree even on hidden and blank rows.
        assert prepared.request == entry_request(self.form, sheets, previous)
        assert rows == input_rows(self.form, sheets, identity, self._kept, policy)
        entry = entry_of(self.form, prepared.request)
        premium = work_out(entry, price_entry(entry, Pricer(self._rated, str))).answer.premium
        if premium.charged is None:
            # Of one dated before others alone the underwriter can be asked for it. Were that
            # often, Hypothesis would fail the test.
            assert "versions" in previous, premium.why
            assert ASKED.fullmatch(premium.why or ""), premium.why
            reject()
        self.versions.append(rows)
        self._charged(on, premium.charged)

    def _charged(self, on: str, premium: float) -> None:
        own = {"option": len(self._made) + 1, "from": on}
        self._made.append({**own, "premium_charged": premium, "fee_charged": 0.0})


def test_a_policy_without_a_store_is_charged_what_the_store_charges() -> None:
    """The example of the specification, as tests/test_quote_book_order.py has it."""
    sold = input_rows(made_in.FORM, made_in.POLICY, ("A-1", 1))
    policy = Policy(made_in.FORM, sold, made_in.rated)

    policy.mta(Mta("2027-09-01", CRANE))
    policy.mta(Mta("2027-06-01", DEARER))

    assert policy.charges == [10_000.0, 1_671.23, 753.43]


# ── Policies, releases and MTAs at random ───────────────────────────────────

TYPE = {"table": "transaction_details", "column": "transaction_type", "op": "equals"}
COVER = {"table": "policy", "column": "cover", "op": "ticked"}
#: When a column shows, by what a form says of it.
SHOWN: dict[str, dict[str, Any] | None] = {
    "always": None,
    "on a quote": {**TYPE, "values": ["quote"]},
    "on an MTA": {**TYPE, "values": ["mta"]},
    "covered": COVER,
    "not covered": {**COVER, "op": "not_ticked"},
}
#: The columns every form shows, by table, and those a release can add, take off, show and hide.
ALWAYS = {
    "policy": {"limit": "float", "cover": "bool"},
    "vessels": {"worth": "float"},
    "gear": {"item": "str"},
    "perils": {"insured": "float"},
    "deck": {"cargo": "str"},
}
MOVES = {
    "policy": {"excess": "float", "moored": "bool"},
    "vessels": {"flag": "str", "hired": "bool"},
    "gear": {"port": "str", "weight": "float", "spare": "bool", "tested": "bool"},
    "perils": {"deductible": "float", "excluded": "bool"},
    "deck": {"stowed": "str", "lashed": "bool"},
}
TYPES = {(of, name): kind for of in ALWAYS for name, kind in {**ALWAYS[of], **MOVES[of]}.items()}
#: Each type as the store names it.
STORED = {"float": "float", "bool": "boolean", "str": "string"}
#: What a form says of a column its pipeline fills, and what one can: text no sheet says among it.
PRICED = "priced"
FILLED: dict[str, st.SearchStrategy[Any]] = {
    "float": st.sampled_from([None, 0.0, 10.0]),
    "bool": st.sampled_from([None, False, True]),
    "str": st.sampled_from([None, "", "  ", "Leith"]),
}
#: What is typed: so little that many rows hold the same.
TYPED: dict[str, st.SearchStrategy[Any]] = {
    "float": st.sampled_from(["10", "20"]),
    "bool": st.booleans(),
    "str": st.sampled_from(["Leith", "Hull"]),
}
#: What tells a row from the others of its table, to type on it.
NAMED = {"vessels": "vessel", "gear": "item", "perils": "peril"}
#: The days the three MTAs take effect: with 292, 219 and 146 of the 365 left, what each charges
#: has two places before it is rounded, so their totals are equal to the penny.
DAYS = ("2027-03-15", "2027-05-27", "2027-08-08")

#: What a form says of each column that moves, by table and name: None where it has none.
States = dict[tuple[str, str], str | None]
#: The cells typed on a row, by its table and its name: None to take it off.
Typed = tuple[str, str | None, dict[str, str | bool] | None]


def _form(states: States, perils: Sequence[str]) -> FormSpec:
    source = {"file": "perils.csv", "column": "peril"}
    index = {
        "vessels": column("vessel", index="typed"),
        "gear": column("line", "int", index="numbered"),
        "perils": column("peril", options=[*perils], index="values", options_source=source),
    }
    tables: list[dict[str, Any]] = []
    fields: list[tuple[str, list[str], dict[str, Any] | None]] = [
        ("transaction_details", ["transaction_type"], None),
        ("vessels", ["vessel"], None),
        ("perils", ["peril"], None),
    ]
    for of in ALWAYS:
        there = {**dict.fromkeys(ALWAYS[of], "always"), **{n: states[of, n] for n in MOVES[of]}}
        shown = {name: state for name, state in there.items() if state not in (None, PRICED)}
        inputs = [column(name, TYPES[of, name]) for name in shown]
        outputs = [column(name, TYPES[of, name]) for name in MOVES[of] if there[name] == PRICED]
        if of in index:
            inputs = [index[of], *inputs]
        rows = "many" if of in index else "one"
        tables.append({"name": of, "rows": rows, "inputs": inputs, "outputs": outputs})
        fields += [(of, [name], SHOWN[state]) for name, state in shown.items()]
    return on_sheets(tables_form(tables), *fields)


def _rated(form: FormSpec, request: Mapping[str, Any]) -> dict[str, Any]:
    """Each row of *request* priced for being there and for what it holds in each column of *form*,
    a box that holds nothing, one unticked and one ticked each at its own, and all that as many
    times as its number where it is a line's; dearer by the limit. A table of one row has it
    whatever it holds, as the pipeline is given it."""
    premium = 1_000.0
    for table in form.data_schema.tables:
        if table.name not in ALWAYS:
            continue
        one = table.rows == "one"
        for row in [request.get(table.name) or {}] if one else request.get(table.name) or []:
            worth = 50.0
            for each in table.typed_inputs:
                value = row.get(each.name)
                if value is None or isinstance(value, bool):
                    worth += {None: 100.0, False: 200.0, True: 300.0}[value]
                else:
                    worth += value * 3 if isinstance(value, float) else 7.0
            premium += worth * row.get("line", 1)
    premium *= 1 + request["policy"]["limit"] / 100
    return {"transaction_details": {"full_term_premium": round(premium, 2), "fee": 0.0}}


@dataclass(frozen=True)
class Case:
    """A policy: what the form it was sold on, and that of a release since, say of each column that
    moves, the perils each allows, what was typed, and what is typed on each of three MTAs, and
    where."""

    sold: States
    since: States
    allowed: tuple[str, ...]
    typed: Sheets
    #: What the pipeline filled on each row of a table, by table and name.
    filled: dict[tuple[str, str], list[Any]]
    mtas: tuple[list[Typed], list[Typed], list[Typed]]
    #: Whether a line put on is typed on the blank one below the winch's, or put in above that.
    on_blank: bool

    def policy(self) -> Policy:
        before, after = _form(self.sold, ("Fire", "Storm")), _form(self.since, self.allowed)
        values = {"quote_details": made_in.POLICY["quote_details"], **self.typed}
        gone = [key for key, state in self.sold.items() if state and not self.since[key]]
        kept = {
            table: [(name, STORED[TYPES[of, name]]) for of, name in gone if of == table]
            for table in ALWAYS
        }
        sold = input_rows(before, values, ("A-1", 1))
        for (of, name), each in self.filled.items():
            for row, value in zip(sold[of], each, strict=False):
                row[name] = value
        return Policy(after, sold, lambda request: _rated(after, request), kept)

    def made(self, *order: int) -> Policy:
        """The policy with the MTAs at *order* made of it in that order."""
        policy = self.policy()
        for at in order:
            policy.mta(Mta(DAYS[at], self._edit(at)))
        return policy

    def _edit(self, at: int) -> Edit:
        def done(sheets: Sheets) -> None:
            for table, name, typed in self.mtas[at]:
                rows = sheets.setdefault(table, [])
                key = {} if name is None else {NAMED[table]: name}
                here = [n for n, row in enumerate(rows) if key.items() <= row.items()]
                if not here and table == "gear":
                    [winch] = [n for n, row in enumerate(rows) if row.get("item") == "Winch"]
                    place = winch + self.on_blank
                    rows[place : place + self.on_blank] = [{**key, **(typed or {})}]
                    continue
                [place] = here or [len(rows)]
                was = rows[place] if here else key
                rows[place : place + 1] = [] if typed is None else [{**was, **typed}]

        return done


@st.composite
def cases(draw: st.DrawFn) -> Case:
    states = st.sampled_from([None, "always", *SHOWN, PRICED])
    moving = [(of, name) for of in MOVES for name in MOVES[of]]
    sold: States = {key: draw(states) for key in moving}
    since: States = {key: draw(st.one_of(st.just(sold[key]), states)) for key in moving}
    allowed = draw(st.sampled_from([("Fire", "Storm"), ("Flood", "Fire", "Storm")]))
    # A release can price what was typed on a line, and have typed what was filled there.
    swapped = draw(st.integers(0, 3)) == 0
    if swapped:
        sold |= {("gear", "port"): PRICED, ("gear", "weight"): "always"}
        since |= {("gear", "port"): "always", ("gear", "weight"): PRICED}

    def filled(of: str, names: Sequence[str]) -> dict[str, Any]:
        """Something typed in some of the columns *names*."""
        optional = {name: TYPED[TYPES[of, name]] for name in names}
        cells: dict[str, Any] = draw(st.fixed_dictionaries({}, optional=optional))
        return cells

    def row(of: str, *always: str, **typed: str | bool) -> dict[str, Any]:
        typing = [name for name in MOVES[of] if sold[of, name] not in (None, PRICED)]
        return {**typed, **filled(of, [*always, *typing])}

    cover, cargo = draw(st.booleans()), draw(st.sampled_from([{}, {"cargo": "Grain"}]))
    # Two lines that say what they are, and others that say little or nothing.
    lines = [row("gear", item="Winch"), row("gear", item="Pump")]
    lines += [row("gear") for _ in range(draw(st.integers(0, 3)))]
    lines += [{"weight": "10"}] if swapped else []
    gear = draw(st.permutations(lines))
    below = gear[gear.index(lines[0]) + 1 :]
    on_blank = below[:1] == [{}] and draw(st.booleans())
    typed: Sheets = {
        "policy": [row("policy", limit="10", cover=cover)],
        "vessels": [row("vessels", "worth", vessel=name) for name in ("Ferry", "Tug")],
        "gear": gear,
        "perils": [row("perils", "insured", peril=name) for name in ("Fire", "Storm")],
        "deck": [row("deck", **cargo)],
    }

    mtas: tuple[list[Typed], list[Typed], list[Typed]] = ([], [], [])

    def types(of: str, name: str | None, cells: Callable[[], dict[str, Any] | None]) -> None:
        """Something typed on one of the MTAs, or on none."""
        at = draw(st.integers(0, len(mtas)))
        if at < len(mtas):
            mtas[at].append((of, name, cells()))

    # MTAs come to the same where none types on what another types, puts on, hides or shows. So
    # what the cover shows is typed on where none of them types that.
    types("policy", None, lambda: {"cover": not cover})
    moved = any(mtas)
    shows = {"always", "on an MTA", *(() if moved else ("covered" if cover else "not covered",))}
    there = {of: [*ALWAYS[of], *(n for n in MOVES[of] if since[of, n] in shows)] for of in MOVES}
    rows: list[tuple[str, str | None]] = [("vessels", "Ferry"), ("perils", "Fire")]
    rows += [("perils", "Storm"), ("policy", None)]
    # Nor where one leaves nothing of a row that another types on.
    if cargo or not moved:
        rows.append(("deck", None))
    for of, name in rows:
        for each in there[of]:
            if each != "cover":
                types(of, name, lambda of=of, each=each: {each: draw(TYPED[TYPES[of, each]])})
    # A line is told by what it holds, so one MTA alone types on each.
    others = [name for name in there["gear"] if name != "item"]
    types("gear", "Winch", lambda: filled("gear", others))
    types("gear", "Crane", lambda: filled("gear", others))
    types("gear", "Pump", lambda: None)
    types("vessels", "Tender", lambda: filled("vessels", there["vessels"]))
    types("vessels", "Tug", lambda: None)
    if "Flood" in allowed:
        types("perils", "Flood", lambda: filled("perils", there["perils"]))
    pipeline = {
        (of, name): draw(st.lists(FILLED[TYPES[of, name]], min_size=6, max_size=6))
        for of, name in moving
        if sold[of, name] == PRICED
    }
    return Case(sold, since, allowed, typed, pipeline, mtas, on_blank)


def _policy(form: FormSpec, rows: Mapping[str, Rows]) -> dict[str, list[str]]:
    """What *rows* say of a policy on *form*, but whose they are: nothing its pipeline fills, no
    text that says nothing, and no line of gear that says nothing at all."""
    outputs = [each.name for table in form.data_schema.tables for each in table.outputs]
    says = {
        table: [{name: _said(value) for name, value in row.items()} for row in rows[table]]
        for table in ALWAYS
    }
    aside = ("quote_reference", "quote_option", *outputs)
    says["gear"] = [
        row
        for row in says["gear"]
        if any(value is not None for name, value in row.items() if name not in (*aside, "line"))
    ]
    return held(says, *aside)


def _said(value: Any) -> Any:
    return None if _blank(value) else value


def _blank(value: Any) -> bool:
    return isinstance(value, str) and not value.strip()


def _empty(value: Any) -> bool:
    return _said(value) is None


def _table(form: FormSpec, name: str) -> SchemaTable:
    [table] = [table for table in form.data_schema.tables if table.name == name]
    return table


@pr_budget(60)
@given(cases())
def test_an_mta_with_nothing_typed_holds_what_its_policy_does_and_charges_nothing(
    case: Case,
) -> None:
    policy = case.policy()

    policy.mta(Mta(DAYS[0], _nothing))

    sold, changed = policy.versions
    assert _policy(policy.form, changed) == _policy(policy.form, sold)
    assert policy.charges[1:] == [0.0]


@pr_budget(40)
@given(cases())
def test_an_mta_saved_again_as_it_opens_is_as_it_was(case: Case) -> None:
    """One dated before another, so priced on each version of the policy."""
    policy = case.made(1, 0)
    was = held(policy.versions[-1]), policy.charges

    policy.saved_again()

    assert (held(policy.versions[-1]), policy.charges) == was


@pr_budget(40)
@given(cases(), st.sampled_from([*permutations(range(3))][1:]))
def test_mtas_come_to_one_policy_and_one_total_in_whatever_order_they_are_made(
    case: Case, order: tuple[int, int, int]
) -> None:
    as_dated, made = case.made(0, 1, 2), case.made(*order)

    form = made.form
    assert _policy(form, made.versions[-1]) == _policy(form, as_dated.versions[-1])
    assert round(sum(made.charges), 2) == round(sum(as_dated.charges), 2)


#: The first policy found will do, as none is read: one in seven is of either kind, but many drawn
#: together can be alike.
FIRST = settings(pr_budget(1_000), phases=[Phase.generate])


def test_some_of_these_policies_hold_what_their_sheets_do_not_send() -> None:
    """Without which an MTA priced on its sheets alone would pass too."""

    def unsent(case: Case) -> bool:
        policy = case.policy()
        sent = quote_request(policy.form, policy.opened())
        holds = version_inputs(policy.form, policy.versions[0])
        return any(sent.get("deck", {}).get(name) != value for name, value in holds["deck"].items())

    find(cases(), unsent, settings=FIRST)


def test_and_some_a_line_with_text_alone_that_says_nothing() -> None:
    """Which the pipeline wrote where a release has something typed."""

    def says_nothing(case: Case) -> bool:
        policy = case.policy()
        typed = [each.name for each in _table(policy.form, "gear").typed_inputs]
        lines = [[row.get(name) for name in typed] for row in policy.versions[0]["gear"]]
        return any(any(map(_blank, line)) and all(map(_empty, line)) for line in lines)

    find(cases(), says_nothing, settings=FIRST)
