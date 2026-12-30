"""MTAs made in another order than the one they take effect in (specs/workbench): a term charges
the same, and refunds the same on a cancellation, whichever order its MTAs are made in. Each is
priced and saved as the underwriter app does it, on every database the run has, with a pricer
whose changes multiply; and held to the same sums done here in the order of their dates."""

# The fixtures the files share are imported, and each test names those it takes.
# ruff: noqa: F401, F811

from __future__ import annotations

import copy
import sys
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import date
from itertools import permutations
from typing import Any

import pytest

from haute._quote_store import PricedOutputs, QuoteBook, QuoteNotReadyError, Source, open_book
from haute._workbench_change import Pricer, entry_of, price_entry
from haute._workbench_form import FormSpec, with_own_tables
from haute._workbench_tables import quote_request
from haute._workbench_versions import entry_request
from tests._store_servers import Target
from tests._workbench_helpers import on_sheets, tables_form, with_details
from tests.test_quote_book import (
    ANA,
    HAUTE,
    RELEASE,
    Clock,
    bind,
    column,
    make,
    op,
    sql,
    sql_statements,
    store,
)
from tests.test_quote_book_changes import action

INCEPTION, EXPIRY = date(2027, 1, 1), date(2027, 12, 31)
DAYS = 365

FORM: FormSpec = tables_form(
    [
        {"name": "policy", "rows": "one", "inputs": [column("limit", "float")]},
        {
            "name": "vessels",
            "rows": "many",
            "inputs": [column("vessel", index="typed"), column("worth", "float")],
        },
        {
            "name": "equipment",
            "rows": "many",
            "inputs": [
                column("line", "int", index="numbered"),
                column("item"),
                column("port"),
                column("worth", "float"),
            ],
        },
    ]
)

Sheets = dict[str, list[dict[str, Any]]]
Edit = Callable[[Sheets], None]

#: Priced at 10,000: a hundredth of what everything on it is worth.
POLICY: Sheets = {
    "quote_details": [
        {
            "quote_name": "Harbour",
            "inception_date": INCEPTION.isoformat(),
            "expiry_date": EXPIRY.isoformat(),
        }
    ],
    "policy": [{"limit": "1000000"}],
    "vessels": [{"vessel": "Ferry", "worth": "300000"}, {"vessel": "Tug", "worth": "200000"}],
    "equipment": [
        {"item": "Winch", "port": "Leith", "worth": "100000"},
        {"item": "Barge", "port": "Hull", "worth": "250000"},
        {"item": "Pump", "port": "Leith", "worth": "150000"},
    ],
}


def rated(request: Mapping[str, Any], beside: float = 0.0) -> dict[str, Any]:
    """The full-term premium of *request*: a hundredth of all it holds and what is charged
    *beside* that, a tenth dearer above a limit of a million and by another hundredth for each
    month of the day whose rates price it."""
    worth = sum(
        row["worth"] for name in ("vessels", "equipment") for row in request.get(name) or ()
    )
    month = int(str(request["transaction_details"]["rating_date"])[5:7])
    held = request.get("policy", {}).get("limit") or 0
    limit = 1.1 if held > 1_000_000 else 1.0
    premium = (worth * 0.01 + beside) * limit * (1 + (month - 1) / 100)
    return {"transaction_details": {"full_term_premium": round(premium, 2), "fee": 0.0}}


#: What a tick box adds to the premium, as a rating table with a row for true and one for false
#: has it: nothing where it holds nothing.
BOX = {None: 0.0, False: 100.0, True: 1_000.0}


@dataclass(frozen=True)
class Mta:
    """An MTA as an underwriter makes it: the day it takes effect, what they type over the policy
    as it stands, and the rates and any premium they choose."""

    on: str
    edit: Edit
    rates: str = "Inception"
    override: str = ""
    fee: str = ""

    @property
    def left(self) -> int:
        return (EXPIRY - date.fromisoformat(self.on)).days + 1


def _row(sheets: Sheets, table: str, **held: str) -> dict[str, Any]:
    """The one row of *table* holding *held*."""
    [row] = [each for each in sheets[table] if held.items() <= each.items()]
    return row


def _set(table: str, held: dict[str, str], **typed: str | bool) -> Edit:
    return lambda sheets: _row(sheets, table, **held).update(typed)


def _add(table: str, **row: str) -> Edit:
    return lambda sheets: sheets[table].append(dict(row))


def _drop(table: str, **held: str) -> Edit:
    return lambda sheets: sheets[table].remove(_row(sheets, table, **held))


def _all(*edits: Edit) -> Edit:
    def done(sheets: Sheets) -> None:
        for edit in edits:
            edit(sheets)

    return done


def _nothing(sheets: Sheets) -> None:
    pass


#: A tenth dearer from the day it does.
DEARER = _set("policy", {}, limit="2000000")
CRANE = _add("equipment", item="Crane", port="Hull", worth="500000")


# ── The same sums, done here in the order of the dates ──────────────────────


def _typed(sheets: Sheets, mta: Mta | None = None) -> dict[str, Any]:
    """*sheets* as a request that prices them for the full term on the rates of *mta*."""
    day = mta.on if mta is not None and mta.rates == "Effective date" else INCEPTION.isoformat()
    return {**quote_request(FORM, sheets), "transaction_details": {"rating_date": day}}


def _premium(sheets: Sheets, mta: Mta | None = None) -> float:
    premium: float = rated(_typed(sheets, mta))["transaction_details"]["full_term_premium"]
    return premium


@dataclass(frozen=True)
class Dated:
    """The policy, or an MTA of it, made as it takes effect: the full-term premium before it and
    after it, what it charges, and the days left from then."""

    on: str
    before: float | None
    after: float
    charged: float
    left: int


def dated(*mtas: Mta) -> list[Dated]:
    premium = _premium(POLICY)
    lines = [Dated(INCEPTION.isoformat(), None, premium, premium, DAYS)]
    sheets = copy.deepcopy(POLICY)
    for mta in sorted(mtas, key=lambda each: each.on):
        before = _premium(sheets, mta)
        mta.edit(sheets)
        after = _premium(sheets, mta)
        own = round((after - before) * mta.left / DAYS, 2)
        charged = float(mta.override) if mta.override else own
        lines.append(Dated(mta.on, before, after, charged, mta.left))
    return lines


def in_date_order(*mtas: Mta) -> list[tuple[float, int]]:
    """What the policy and each of *mtas* charges, and the days left of it from then."""
    return [(line.charged, line.left) for line in dated(*mtas)]


def total(charged: list[tuple[float, int]]) -> float:
    return round(sum(premium for premium, _ in charged), 2)


def refund(charged: list[tuple[float, int]], on: str) -> float:
    """What cancelling *on* that day gives back of *charged*."""
    left = (EXPIRY - date.fromisoformat(on)).days + 1
    return -round(sum(premium * min(1.0, left / own) for premium, own in charged), 2)


# ── The same made in the app ────────────────────────────────────────────────


@pytest.fixture
def book(store: Target) -> Iterator[QuoteBook]:
    store.make(FORM)
    with open_book(
        store.url,
        FORM,
        environment=store.environment,
        haute_version=HAUTE,
        clock=Clock(),
        sign_in=store.sign_in,
    ) as opened:
        yield opened


#: What shows on a quote and hides on an MTA about its vessels: by Haute's columns of
#: ``transaction_details``, and by one the project adds there, empty on a quote.
HIDDEN_BY: dict[str, dict[str, Any]] = {
    "what it is": {"column": "transaction_type", "op": "equals", "values": ["quote"]},
    "its date": {"column": "effective_date", "op": "empty", "values": []},
    "the project's own column": {"column": "about", "op": "not_equals", "values": ["Vessels"]},
}
ABOUT_VESSELS = _set("transaction_details", {}, about="Vessels")


@pytest.fixture(params=HIDDEN_BY)
def hiding(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """The same policy on sheets that show its limit and its equipment, which it is priced on, on
    a quote alone, and its vessels on every entry. Taken before :func:`book`, which opens on it."""
    on_a_quote = {"table": "transaction_details", **HIDDEN_BY[request.param]}
    form = on_sheets(
        with_details(FORM, column("about")),
        ("transaction_details", ["transaction_type", "effective_date", "about"], None),
        ("policy", ["limit"], on_a_quote),
        ("equipment", ["item", "port", "worth"], on_a_quote),
        ("vessels", ["vessel", "worth"], None),
    )
    monkeypatch.setattr(sys.modules[__name__], "FORM", form)


@pytest.fixture
def waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    """The same policy with a limit that starts at two million, on sheets that show it while the
    project's own column says the entry is about it. Taken before :func:`book`."""
    spec = FORM.model_dump(mode="json", by_alias=True)
    [policy] = [table for table in spec["schema"]["tables"] if table["name"] == "policy"]
    [limit] = [each for each in policy["inputs"] if each["name"] == "limit"]
    limit["default_value"] = "2000000"
    about = {"table": "transaction_details", "column": "about", "op": "equals"}
    form = on_sheets(
        with_details(FormSpec.model_validate(spec), column("about")),
        ("transaction_details", ["about"], None),
        ("policy", ["limit"], {**about, "values": ["Limit"]}),
        ("equipment", ["item", "port", "worth"], None),
        ("vessels", ["vessel", "worth"], None),
    )
    monkeypatch.setattr(sys.modules[__name__], "FORM", form)


def saved(book: QuoteBook, quote: Any, sheets: Sheets) -> Any:
    """*quote* priced and saved holding *sheets*, as the app does it."""
    written = book.written(quote, sheets, at=book.now(), actor=ANA)
    previous = None
    if quote.kind != "quote":
        previous = book.previous(quote.reference, quote.option, written)
    entry = entry_of(FORM, entry_request(FORM, written, previous))
    priced = price_entry(entry, Pricer(rated, str))
    return book.save(
        quote.reference,
        quote.option,
        operation=op(),
        version=quote.version,
        actor=ANA,
        values=sheets,
        priced=None if quote.kind == "cancellation" else PricedOutputs(RELEASE, priced),
        at=book.now(),
    ).quote


def bound(book: QuoteBook, reference: str = "A-1") -> Any:
    quote = saved(book, make(book, reference, values=POLICY), POLICY)
    return bind(
        book, book.finalise(reference, 1, version=quote.version, actor=ANA, release=RELEASE)
    )


def _changed(book: QuoteBook, stands: Any, relation: str, details: dict[str, str]) -> Any:
    """A change of the version its policy *stands* at, with *details* of its own, at quote."""
    sheets = _held(book, stands)
    sheets["transaction_details"] = [details]
    source = Source(stands.reference, stands.option, relation, stands.content_version)  # type: ignore[arg-type]
    return make(book, None, source=source, values=sheets)  # type: ignore[arg-type]


def _held(book: QuoteBook, quote: Any) -> Sheets:
    held = book.read(quote.reference, quote.option).values
    return {name: [dict(row) for row in rows] for name, rows in held.items()}


def at_quote(book: QuoteBook, stands: Any, mta: Mta) -> Any:
    """*mta* made of the version the policy *stands* at, typed on it, priced and saved."""
    quote = _changed(book, stands, "mta", {"effective_date": mta.on, "rates_basis": mta.rates})
    sheets = _held(book, quote)
    mta.edit(sheets)
    sheets["transaction_details"][0]["fee"] = mta.fee
    if mta.override:
        typed = {"premium_override": mta.override, "override_reason": "Agreed"}
        sheets["transaction_details"][0].update(typed)
    return saved(book, quote, sheets)


def made(book: QuoteBook, *mtas: Mta, reference: str = "A-1") -> Any:
    """The policy with *mtas* made and actioned in that order; the version it stands at."""
    stands = bound(book, reference)
    for mta in mtas:
        stands = action(book, at_quote(book, stands, mta))
    return stands


def charges(store: Target, reference: str = "A-1") -> list[float]:
    """The premium each option of *reference* charged."""
    rows = sql(
        store,
        "SELECT premium_charged FROM transaction_details "
        f"WHERE quote_reference = '{reference}' ORDER BY quote_option",
    )
    return [premium for (premium,) in rows]


def by_date(book: QuoteBook, quote: Any) -> list[tuple[int | None, float | None, float | None]]:
    """The term as the last save of *quote*, an MTA, shows it, in the order of its dates: each
    entry, None for the MTA itself, with the full-term premium before it and after it."""
    charge = book.read(quote.reference, quote.option).charge
    assert charge is not None
    return [(line.option, line.before, line.after) for line in charge.by_date]


def refunded(book: QuoteBook, stands: Any, *days: str) -> list[float | None]:
    """What cancelling the policy as it *stands* gives back on each of *days*."""
    reason = {"cancellation_reason": "Sold"}
    quote = _changed(book, stands, "cancellation", {"effective_date": days[0], **reason})
    back = []
    for day in days:
        sheets = _held(book, quote)
        sheets["transaction_details"][0]["effective_date"] = day
        quote = saved(book, quote, sheets)
        charge = book.read(quote.reference, quote.option).charge
        assert charge is not None
        back.append(charge.premium.charged)
    return back


def test_backdated_reads_batch_the_history_for_pricing_and_impact(book: QuoteBook) -> None:
    def reads(reference: str, *changes: Mta) -> tuple[int, int]:
        stands = made(book, *changes, reference=reference)
        change = at_quote(book, stands, Mta("2027-05-01", lambda _: None))
        with sql_statements(book) as pricing:
            previous = book.previous(reference, change.option)
        with sql_statements(book) as impact:
            held = book.held(reference, change.option)
        assert held.previous is not None
        for source in (previous, held.previous):
            assert [v["option"] for v in source["versions"]] == list(range(1, change.option))
            assert source["versions"][-1]["inputs"] == source["inputs"]
        return len(pricing), len(impact)

    crane = Mta("2027-09-01", CRANE)
    assert reads("A-1", crane) == reads("B-1", crane, Mta("2027-10-01", DEARER))


def test_an_mta_dated_before_another_charges_what_it_would_have_made_first(
    book: QuoteBook, store: Target
) -> None:
    """The example of the specification: a crane from 1 September, then a higher limit from
    1 June, on a policy of 10,000."""
    crane, limit = Mta("2027-09-01", CRANE), Mta("2027-06-01", DEARER)

    stands = made(book, crane, limit)

    assert charges(store) == [10_000.0, 1_671.23, 753.43]
    charge = book.read("A-1", 3).charge
    assert charge is not None
    # What the policy costs for the full term from each date, and what the term is charged from it:
    # 12,424.66, of which it had been charged 11,671.23.
    shown = [line.model_dump(mode="json") for line in charge.by_date]
    columns = ("option", "from", "before", "after", "charged", "total")
    assert [tuple(line[name] for name in columns) for line in shown] == [
        (1, "2027-01-01", None, 10_000, 0, 10_000),
        (None, "2027-06-01", 10_000, 11_000, 586.3, 586.3),
        (2, "2027-09-01", 11_000, 16_500, 167.13, 1_838.36),
    ]
    # What it stands at is the policy with both.
    assert charge.premium.after == 16_500.0
    # Made in the order of their dates, the same to the penny, and so is what is given back.
    other = made(book, limit, crane, reference="B-1")
    assert charges(store, "B-1") == [10_000.0, 586.3, 1_838.36]
    assert sum(charges(store)) == pytest.approx(12_424.66) == sum(charges(store, "B-1"))
    days = ("2027-01-01", "2027-06-01", "2027-07-15", "2027-09-01", "2027-11-30", "2027-12-31")
    back = refunded(book, stands, *days)
    assert back == refunded(book, other, *days)
    assert back == [refund(in_date_order(crane, limit), day) for day in days]
    # What a change of it is told the term was charged from each day.
    said = book.previous("A-1", 4)["charges"]
    assert [(each["option"], each["from"], each["premium_charged"]) for each in said] == [
        (1, "2027-01-01", 10_000.0),
        (2, "2027-09-01", 1_838.36),
        (3, "2027-06-01", 586.3),
    ]


def test_the_next_mta_shows_what_the_policy_cost_from_each_date_whatever_order_it_was_made_in(
    book: QuoteBook, store: Target
) -> None:
    """The premium between two dates was priced for the MTA made last, and is no entry's own."""
    crane, limit = Mta("2027-09-01", CRANE), Mta("2027-06-01", DEARER)
    pump = Mta("2027-11-01", _set("equipment", {"item": "Pump"}, worth="250000"))

    stands = made(book, crane, limit, pump)

    assert by_date(book, stands) == [
        (1, None, 10_000.0),
        (3, 10_000.0, 11_000.0),
        (2, 11_000.0, 16_500.0),
        (None, 16_500.0, 17_600.0),
    ]
    assert charges(store)[-1] == round(1_100 * 61 / DAYS, 2)
    # One made between them moves what each later one starts from, and nothing before it.
    again = at_quote(book, stands, Mta("2027-07-01", _add("vessels", vessel="Launch", worth="1e5")))
    assert by_date(book, again) == [
        (1, None, 10_000.0),
        (3, 10_000.0, 11_000.0),
        (None, 11_000.0, 12_100.0),
        (2, 12_100.0, 17_600.0),
        (4, 17_600.0, 18_700.0),
    ]


#: Three that touch every kind of table, each on rates of its own: the limit, which moves what
#: every other is charged; a line taken off with one put on and the next moved up; and one of the
#: lines after it dearer, with a vessel renamed, which is one off and one on.
THREE = (
    Mta("2027-05-14", DEARER, rates="Effective date"),
    Mta(
        "2027-07-20",
        _all(
            _drop("equipment", item="Barge"), CRANE, _set("vessels", {"vessel": "Tug"}, worth="1")
        ),
    ),
    Mta(
        "2027-10-02",
        _all(
            _set("equipment", {"item": "Pump"}, worth="175000"),
            _set("vessels", {"vessel": "Ferry"}, vessel="Second ferry"),
        ),
        rates="Effective date",
    ),
)


def test_three_mtas_charge_and_refund_the_same_in_whatever_order_they_are_made(
    book: QuoteBook, store: Target
) -> None:
    expected = in_date_order(*THREE)
    days = ("2027-01-01", "2027-06-30", "2027-08-01", "2027-12-31")

    for place, mtas in enumerate(permutations(THREE)):
        reference = f"A-{place}"
        stands = made(book, *mtas, reference=reference)

        # Each order puts them down otherwise, and all come to one total and one table.
        assert round(sum(charges(store, reference)), 2) == total(expected)
        charge = book.read(reference, 4).charge
        assert charge is not None
        shown = [
            (line.effective and line.effective.isoformat(), line.before, line.after, line.total)
            for line in charge.by_date
        ]
        assert shown == [(each.on, each.before, each.after, each.charged) for each in dated(*THREE)]
        assert refunded(book, stands, *days) == [refund(expected, day) for day in days]
        # The policy is the same one, whichever way it came to be.
        worth = f"SELECT item, worth FROM equipment WHERE quote_reference = '{reference}' "
        assert sorted(sql(store, worth + "AND quote_option = 4")) == [
            ("Crane", 500_000.0),
            ("Pump", 175_000.0),
            ("Winch", 100_000.0),
        ]


@pytest.mark.parametrize(
    ("first", "second", "as_dated"),
    [
        pytest.param(
            Mta("2027-09-01", CRANE),
            Mta("2027-06-01", _all(DEARER, _set("equipment", {"item": "Crane"}, worth="700000"))),
            # There is no crane to change before it is on the policy.
            [
                Mta("2027-06-01", DEARER),
                Mta("2027-09-01", _add("equipment", item="Crane", port="Hull", worth="700000")),
            ],
            id="a row the later one put on",
        ),
        pytest.param(
            Mta("2027-09-01", _set("vessels", {"vessel": "Tug"}, worth="400000")),
            Mta("2027-06-01", _set("vessels", {"vessel": "Tug"}, worth="350000")),
            # What is made later holds, from its own day on.
            [Mta("2027-06-01", _set("vessels", {"vessel": "Tug"}, worth="350000"))],
            id="one cell",
        ),
        pytest.param(
            Mta("2027-09-01", _drop("equipment", item="Winch")),
            Mta("2027-06-01", _set("equipment", {"item": "Barge"}, worth="260000", port="Leith")),
            [
                Mta("2027-06-01", _set("equipment", {"item": "Barge"}, worth="260000")),
                Mta("2027-09-01", _drop("equipment", item="Winch")),
            ],
            id="the row under one the later took off",
        ),
        pytest.param(
            Mta("2027-09-01", _set("vessels", {"vessel": "Tug"}, worth="400000")),
            Mta("2027-06-01", _drop("vessels", vessel="Tug")),
            [Mta("2027-06-01", _drop("vessels", vessel="Tug"))],
            id="a row the later one changed taken off",
        ),
        pytest.param(
            Mta("2027-09-01", _drop("vessels", vessel="Tug")),
            Mta("2027-06-01", _add("vessels", vessel="Tug", worth="900000")),
            [
                # Taken off in September and put back in June, it never went.
                Mta("2027-06-01", _set("vessels", {"vessel": "Tug"}, worth="900000")),
            ],
            id="a row the later one took off put back",
        ),
        pytest.param(
            Mta("2027-09-01", CRANE, override="1000"),
            Mta("2027-06-01", DEARER),
            # What is typed over is what was agreed, and nothing made since moves it.
            [Mta("2027-06-01", DEARER), Mta("2027-09-01", CRANE, override="1000")],
            id="the later one's premium typed over",
        ),
        pytest.param(
            Mta("2027-09-01", CRANE, rates="Effective date"),
            Mta("2027-06-01", _nothing),
            [Mta("2027-09-01", CRANE, rates="Effective date")],
            id="nothing changed",
        ),
        pytest.param(
            Mta("2027-06-01", CRANE, rates="Effective date"),
            Mta("2027-06-01", DEARER),
            [Mta("2027-06-01", CRANE, rates="Effective date"), Mta("2027-06-01", DEARER)],
            id="the same day",
        ),
    ],
)
def test_two_that_touch_the_same_things_charge_as_the_policy_they_leave_on_each_day(
    book: QuoteBook, store: Target, first: Mta, second: Mta, as_dated: list[Mta]
) -> None:
    expected = in_date_order(*as_dated)

    stands = made(book, first, second)

    assert round(sum(charges(store)), 2) == total(expected)
    days = ("2027-02-01", "2027-06-01", "2027-08-10", "2027-10-01")
    assert refunded(book, stands, *days) == [refund(expected, day) for day in days]


@pytest.mark.parametrize("mta", THREE, ids=["one cell", "rows of both kinds", "rows renamed"])
def test_one_dated_before_an_mta_that_changed_nothing_charges_what_it_would_without_it(
    book: QuoteBook, store: Target, mta: Mta
) -> None:
    """The policy it changes is rebuilt for its day where the other is dated after it, and is the
    version it was made of where none is: the same policy, so the same charge."""
    made(book, mta, reference="A-1")
    made(book, Mta("2027-12-01", _nothing, rates="Effective date"), mta, reference="B-1")

    [_, alone] = charges(store, "A-1")
    assert charges(store, "B-1") == [10_000.0, 0.0, alone]
    assert "versions" in book.previous("B-1", 3) and "versions" not in book.previous("A-1", 2)


def test_what_an_mtas_sheets_hide_for_what_it_is_is_still_priced_and_kept_as_the_policys(
    hiding: None, book: QuoteBook, store: Target
) -> None:
    """An MTA charges for what is typed on it alone, made in either order, and each leaves the
    policy holding what it did."""
    tug = Mta("2027-09-01", _set("vessels", {"vessel": "Tug"}, worth="400000"))
    ferry = Mta("2027-06-01", _set("vessels", {"vessel": "Ferry"}, worth="350000"))
    told = {mta: replace(mta, edit=_all(mta.edit, ABOUT_VESSELS)) for mta in (tug, ferry)}

    made(book, told[tug], told[ferry], reference="A-1")
    made(book, told[ferry], told[tug], reference="B-1")

    [(new, _), (ferrys, _), (tugs, _)] = in_date_order(ferry, tug)
    assert (new, ferrys, tugs) == (10_000.0, 293.15, 668.49)
    assert charges(store, "A-1") == [new, tugs, ferrys]
    assert charges(store, "B-1") == [new, ferrys, tugs]
    for reference in ("A-1", "B-1"):
        for option in (2, 3):
            held = book.read(reference, option).values
            assert (held["policy"], held["equipment"]) == (POLICY["policy"], POLICY["equipment"])


def test_an_mta_holds_what_its_version_does_and_not_the_default_of_what_that_left_out(
    waiting: None, book: QuoteBook, store: Target
) -> None:
    """A limit the quote's sheets hid opens at its default, which is not the policy's; and one an
    MTA shows and types is, whichever of those after it show it."""

    def limited(sheets: Sheets) -> None:
        # Its field is empty until typed in, as the policy holds nothing there.
        assert not sheets.get("policy")
        sheets["policy"] = [{"limit": "2000000"}]

    about = _set("transaction_details", {}, about="Limit")
    mtas = (
        Mta("2027-03-01", _nothing),
        Mta("2027-06-01", _all(about, limited)),
        Mta("2027-09-01", _nothing),
    )

    made(book, *mtas)

    assert charges(store) == [10_000.0, 0.0, 586.3, 0.0]
    rows = sql(store, 'SELECT "limit" FROM policy ORDER BY quote_option')
    assert [held for (held,) in rows] == [None, None, 2_000_000.0, 2_000_000.0]


def test_an_mta_holds_what_the_policy_does_where_that_is_hidden_and_is_its_default(
    store: Target, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A limit that a release since shows on an MTA alone, and a broker, which a quote holds
    whatever its sheets hide: each the value its column starts with, and the policy's."""
    spec = FORM.model_dump(mode="json", by_alias=True)
    tables = {table["name"]: table["inputs"] for table in spec["schema"]["tables"]}
    [limit] = [each for each in tables["policy"] if each["name"] == "limit"]
    [broker] = [each for each in tables["quote_details"] if each["name"] == "broker"]
    limit["default_value"], broker["default_value"] = "2000000", "House"
    dearest = {"table": "policy", "column": "limit", "op": "above", "values": ["5000000"]}
    on_an_mta = {"table": "transaction_details", "column": "transaction_type", "op": "equals"}
    policy = {**POLICY, "policy": [{"limit": "2000000"}]}
    policy["quote_details"] = [{**POLICY["quote_details"][0], "broker": "House"}]
    monkeypatch.setattr(sys.modules[__name__], "POLICY", policy)
    store.make(FormSpec.model_validate(spec))

    for shown, done in (
        (None, lambda book: bound(book)),
        (
            {**on_an_mta, "values": ["mta"]},
            lambda book: action(
                book, at_quote(book, book.get("A-1", 1), Mta("2027-06-01", _nothing))
            ),
        ),
    ):
        form = on_sheets(
            FormSpec.model_validate(spec),
            ("transaction_details", ["transaction_type"], None),
            ("quote_details", ["broker"], dearest),
            ("policy", ["limit"], shown),
            ("equipment", ["item", "port", "worth"], None),
            ("vessels", ["vessel", "worth"], None),
        )
        monkeypatch.setattr(sys.modules[__name__], "FORM", form)
        with open_book(
            store.url,
            form,
            environment=store.environment,
            haute_version=HAUTE,
            clock=Clock(),
            sign_in=store.sign_in,
        ) as book:
            done(book)

    assert charges(store) == [11_000.0, 0.0]
    assert sql(store, 'SELECT "limit" FROM policy') == [(2_000_000.0,)] * 2
    assert sql(store, "SELECT broker FROM quote_details") == [("House",)] * 2


TOWED = _set("policy", {}, towed=True)


@pytest.fixture
def boxed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The same policy with a box on it, which is required, one on each vessel and one on each line
    of equipment, that its sheets show on an MTA alone, so it holds nothing in them, and one that
    waits on another; each priced by what it holds (:data:`BOX`). Taken before :func:`book`."""
    spec = FORM.model_dump(mode="json", by_alias=True)
    inputs = {table["name"]: table["inputs"] for table in spec["schema"]["tables"]}
    inputs["policy"] += [
        column("towed", "bool", required=True),
        column("laid_up", "bool"),
        column("ice", "bool"),
    ]
    inputs["vessels"].append(column("hired", "bool"))
    inputs["equipment"].append(column("hired", "bool"))
    on_an_mta = {
        "table": "transaction_details",
        "column": "transaction_type",
        "op": "equals",
        "values": ["mta"],
    }
    form = on_sheets(
        FormSpec.model_validate(spec),
        ("transaction_details", ["transaction_type"], None),
        ("policy", ["limit", "laid_up"], None),
        ("policy", ["ice"], {"table": "policy", "column": "laid_up", "op": "ticked"}),
        ("policy", ["towed"], on_an_mta),
        ("equipment", ["item", "port", "worth"], None),
        ("equipment", ["hired"], on_an_mta),
        ("vessels", ["vessel", "worth"], None),
        ("vessels", ["hired"], on_an_mta),
    )

    def priced(request: Mapping[str, Any]) -> dict[str, Any]:
        rows = [request["policy"], *request["vessels"], *(request.get("equipment") or ())]
        boxes = [row.get(name) for row in rows for name in ("towed", "hired", "ice")]
        return plain(request, sum(BOX[held] for held in boxes))

    plain = rated
    monkeypatch.setattr(sys.modules[__name__], "FORM", form)
    monkeypatch.setattr(sys.modules[__name__], "rated", priced)


def held_boxes(store: Target, option: int) -> tuple[list[Any], list[Any], list[Any]]:
    """What *option* holds in its boxes: the policy's, its vessels' and its equipment's."""
    of = f"WHERE quote_option = {option}"
    [policy] = sql(store, f"SELECT towed, laid_up, ice FROM policy {of}")
    vessels = sql(store, f"SELECT hired FROM vessels {of} ORDER BY vessel")
    equipment = sql(store, f"SELECT hired FROM equipment {of} ORDER BY line")
    return list(policy), [held for (held,) in vessels], [held for (held,) in equipment]


def test_an_mta_holds_nothing_in_a_box_left_alone_that_the_policy_holds_nothing_in(
    boxed: None, book: QuoteBook, store: Target
) -> None:
    """Shown on it for the first time, unticked, a box is what the policy was sold with until it is
    ticked; and one ticked and unticked again is as it was."""
    stands = made(
        book,
        Mta("2027-03-01", _nothing),
        Mta("2027-06-01", _all(TOWED, _set("policy", {}, towed=False))),
        Mta("2027-09-01", TOWED),
    )

    nothing = ([None, False, None], [None, None], [None, None, None])
    assert [held_boxes(store, option) for option in (1, 2, 3)] == [nothing] * 3
    assert held_boxes(store, 4) == ([True, False, None], *nothing[1:])
    ticked = round(1_000 * Mta("2027-09-01", TOWED).left / DAYS, 2)
    assert charges(store) == [10_000.0, 0.0, 0.0, ticked]
    charge = book.read(stands.reference, stands.option).charge
    assert charge is not None
    assert [(each.column, each.before, each.after) for each in charge.changed] == [
        ("towed", None, True)
    ]


def test_a_box_an_mta_brings_into_view_and_one_in_a_row_it_adds_are_unticked(
    boxed: None, book: QuoteBook, store: Target
) -> None:
    """As they are on a quote with the same on its sheets; and beside them each of the others
    holds nothing still, a row that moved up among them."""
    ice = _set("policy", {}, laid_up=True)
    tender = _add("vessels", vessel="Tender", worth="1")
    winchless = _all(_drop("equipment", item="Winch"), _add("equipment", item="Buoy", worth="1"))

    made(book, Mta("2027-03-01", _all(ice, tender, winchless)))

    assert held_boxes(store, 2) == ([None, True, False], [None, False, None], [None, None, False])


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_a_box_left_alone_charges_nothing_whichever_order_its_mtas_are_made_in(
    boxed: None, book: QuoteBook, store: Target, order: tuple[int, int]
) -> None:
    mtas = [Mta("2027-03-01", _all(DEARER, TOWED)), Mta("2027-09-01", CRANE)]

    made(book, *(mtas[at] for at in order))

    # The limit makes all of it a tenth dearer, and the crane's box, a new row's, is unticked.
    towed = round((11_000 * 1.1 - 10_000) * mtas[0].left / DAYS, 2)
    crane = round((5_000 + 100) * 1.1 * mtas[1].left / DAYS, 2)
    assert sum(charges(store)) == pytest.approx(10_000 + towed + crane, abs=0.011)


def test_the_policy_on_each_day_is_shown_at_what_it_was_sold_at(
    boxed: None, book: QuoteBook
) -> None:
    """Its boxes hold nothing on every day they did, those of rows that a later MTA took off too."""
    off = Mta("2027-06-01", _all(*(_drop("equipment", item=item) for item in ("Winch", "Barge"))))
    rest = Mta("2027-09-01", _drop("equipment", item="Pump"))
    stands = made(book, off, rest)

    dearer = at_quote(book, stands, Mta("2027-03-01", DEARER))

    assert by_date(book, dearer) == [
        (1, None, 10_000.0),
        (None, 10_000.0, 11_000.0),
        (2, 11_000.0, 7_150.0),
        (3, 7_150.0, 5_500.0),
    ]


def test_a_box_the_form_gained_since_holds_nothing_from_the_day_an_mta_would_show_it(
    boxed: None, store: Target, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The policy as bound hides it, as what it waits on is ticked by an MTA made before the form
    had it."""
    here, since = sys.modules[__name__], FORM
    monkeypatch.setattr(here, "FORM", _without(since, "ice"))
    store.make(FORM)
    with _opened(store) as book:
        stands = made(book, Mta("2027-06-01", _set("policy", {}, laid_up=True)))
    store.make(since, base=FORM)
    monkeypatch.setattr(here, "FORM", since)

    with _opened(store) as book:
        mta = at_quote(book, stands, Mta("2027-03-01", DEARER))
        assert by_date(book, mta) == [
            (1, None, 10_000.0),
            (None, 10_000.0, 11_000.0),
            (2, 11_000.0, 11_000.0),
        ]
        charge = book.read(mta.reference, mta.option).charge
        assert charge is not None
        assert [each.column for each in charge.changed] == ["limit"]
    assert sql(store, "SELECT ice FROM policy") == [(None,)] * 3


def _without(form: FormSpec, name: str) -> FormSpec:
    """*form* before it had the column *name*, on its sheets or anywhere."""
    spec = form.model_dump(mode="json", by_alias=True)
    for table in spec["schema"]["tables"]:
        table["inputs"] = [each for each in table["inputs"] if each["name"] != name]
    for widget in spec["pages"][0]["sections"][0]["widgets"]:
        widget["fields"] = [each for each in widget["fields"] if each["column"] != name]
    return FormSpec.model_validate(spec)


def _with_perils(form: FormSpec, *perils: str) -> FormSpec:
    """*form* with a table of a row for each of *perils*, a sum insured and a box on each."""
    spec = form.model_dump(mode="json", by_alias=True)
    peril = column(
        "peril",
        options=list(perils),
        index="values",
        options_source={"file": "perils.csv", "column": "peril"},
    )
    inputs = [peril, column("sum_insured", "float"), column("excluded", "bool")]
    spec["schema"]["tables"].append({"name": "perils", "rows": "many", "inputs": inputs})
    return with_own_tables(FormSpec.model_validate(spec))


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_the_row_of_a_value_allowed_since_is_an_mtas_once_something_is_typed_in_it(
    store: Target, monkeypatch: pytest.MonkeyPatch, order: tuple[int, int]
) -> None:
    """The sheets give every MTA the row, blank until then, and a pipeline can price a blank one:
    left on it, that would be charged for with nothing typed."""
    here, form, plain = sys.modules[__name__], FORM, rated
    monkeypatch.setattr(here, "FORM", _with_perils(form, "Fire", "Storm"))

    def priced(request: Mapping[str, Any]) -> dict[str, Any]:
        return plain(request, sum(50.0 + BOX[row.get("excluded")] for row in request["perils"]))

    monkeypatch.setattr(here, "rated", priced)
    store.make(FORM)
    with _opened(store) as book:
        stands = bound(book)
    monkeypatch.setattr(here, "FORM", _with_perils(form, "Fire", "Flood", "Storm"))
    blank = Mta("2027-03-01", _all(DEARER, _peril("Flood")))
    mtas = [blank, Mta("2027-09-01", _peril("Flood", sum_insured="5"))]

    with _opened(store) as book:
        for at in order:
            stands = action(book, at_quote(book, stands, mtas[at]))

    held = sql(
        store, "SELECT quote_option, peril, excluded FROM perils ORDER BY quote_option, peril"
    )
    flood = [(option, "Flood", False) for option in ((3,) if order == (0, 1) else (2, 3))]
    as_sold = [(option, peril, False) for option in (1, 2, 3) for peril in ("Fire", "Storm")]
    assert held == sorted([*flood, *as_sold])
    dearer = round(10_300 * 0.1 * mtas[0].left / DAYS, 2)
    covered = round(150 * 1.1 * mtas[1].left / DAYS, 2)
    assert sum(charges(store)) == pytest.approx(10_300 + dearer + covered, abs=0.011)


def _peril(peril: str, **typed: str) -> Edit:
    """*typed* in the row the sheets give *peril*, blank before it where the entry has none."""

    def done(sheets: Sheets) -> None:
        rows = {row["peril"]: row for row in sheets["perils"]}
        rows.setdefault(peril, {"peril": peril}).update(typed)
        sheets["perils"] = list(rows.values())

    return done


def _opened(store: Target) -> QuoteBook:
    """The *store* opened by an app of its own on the form as it now is."""
    return open_book(
        store.url,
        FORM,
        environment=store.environment,
        haute_version=HAUTE,
        clock=Clock(),
        sign_in=store.sign_in,
    )


def test_a_premium_typed_over_one_dated_before_another_is_all_it_charges_from_its_own_day(
    book: QuoteBook, store: Target
) -> None:
    crane = Mta("2027-09-01", CRANE)
    limit = Mta("2027-06-01", DEARER, override="100")

    stands = made(book, crane, limit)

    assert charges(store) == [10_000.0, 1_671.23, 100.0]
    charge = book.read("A-1", 3).charge
    assert charge is not None and charge.premium.worked_out == 753.43
    # Shown so, by the policy it leaves, and nothing more from the crane's day.
    assert by_date(book, stands) == [
        (1, None, 10_000.0),
        (None, 10_000.0, 11_000.0),
        (2, 11_000.0, 16_500.0),
    ]
    assert [(line.charged, line.total) for line in charge.by_date] == [
        (0, 10_000.0),
        (100.0, 100.0),
        (0, 1_671.23),
    ]
    day = "2027-09-15"
    crane_left, limit_left = crane.left, limit.left
    given = refund([(10_000.0, DAYS), (1_671.23, crane_left), (100.0, limit_left)], day)
    assert refunded(book, stands, day) == [given]
    # Its history has nothing to say of that, so it is not asked.
    store.script("UPDATE haute_activity SET charge = '{}' WHERE quote_option = 3;")
    assert refunded(book, stands, day) == [given]


def test_one_dated_after_it_whose_premium_was_typed_over_shows_what_it_charged_alone(
    book: QuoteBook,
) -> None:
    """It is not priced again, so what the policy costs from its day is not known."""
    stands = made(book, Mta("2027-09-01", CRANE, override="1000"), Mta("2027-06-01", DEARER))

    assert by_date(book, stands) == [
        (1, None, 10_000.0),
        (None, 10_000.0, 11_000.0),
        (2, None, None),
    ]
    charge = book.read("A-1", 3).charge
    assert charge is not None
    assert [line.total for line in charge.by_date] == [10_000.0, 586.3, 1_000.0]


def test_one_dated_the_day_another_is_takes_effect_after_it(book: QuoteBook, store: Target) -> None:
    """So it charges for what that one put on the policy, whose premium was typed over, and moves
    only what is dated after both."""
    crane = Mta("2027-06-01", CRANE, override="1000")
    tug = Mta("2027-09-01", _set("vessels", {"vessel": "Tug"}, worth="400000"))
    limit = Mta("2027-06-01", DEARER)

    stands = made(book, crane, tug, limit)

    assert round(sum(charges(store)), 2) == total(in_date_order(crane, limit, tug))
    assert by_date(book, stands) == [
        (1, None, 10_000.0),
        (2, 10_000.0, 15_000.0),
        (None, 15_000.0, 16_500.0),
        (3, 16_500.0, 18_700.0),
    ]


def test_its_fee_is_charged_once_and_refunded_once(book: QuoteBook, store: Target) -> None:
    stands = made(book, Mta("2027-09-01", CRANE, fee="30"), Mta("2027-06-01", DEARER, fee="25"))

    quote = _changed(
        book,
        stands,
        "cancellation",
        {"effective_date": "2027-10-01", "cancellation_reason": "Sold", "refund_fees": True},
    )

    assert [each["fee_charged"] for each in book.previous("A-1", 4)["charges"]] == [0, 30, 25]
    saved(book, quote, _held(book, quote))
    [(fees,)] = sql(store, "SELECT fee_charged FROM transaction_details WHERE quote_option = 4")
    assert fees == -55.0


def test_what_it_charges_from_each_day_is_said_of_every_entry(book: QuoteBook) -> None:
    crane, nothing = Mta("2027-09-01", CRANE), Mta("2027-10-01", _nothing)

    made(book, nothing, crane, Mta("2027-06-01", DEARER))

    charge = book.read("A-1", 4).charge
    assert charge is not None
    assert [(line.option, line.charged, line.total) for line in charge.by_date] == [
        (1, 0, 10_000.0),
        (None, 586.3, 586.3),
        (3, 167.13, 1_838.36),
        (2, 0, 0),
    ]


def test_one_whose_history_does_not_say_what_runs_from_when_holds_no_amounts_to_refund(
    book: QuoteBook, store: Target
) -> None:
    """Never all of it from its own day, which would refund another amount and say nothing."""
    stands = made(book, Mta("2027-09-01", CRANE), Mta("2027-06-01", DEARER))
    store.script("UPDATE haute_activity SET charge = '{}' WHERE quote_option = 3;")

    assert refunded(book, stands, "2027-10-01") == [None]

    charge = book.read("A-1", 4).charge
    assert charge is not None and charge.premium.why == "A-1/3 holds no amounts"
    # One made in order of its date is all from that day, whatever its history says.
    store.script("UPDATE haute_activity SET charge = '{}' WHERE quote_option = 2;")
    [_, crane, limit] = book.previous("A-1", 4)["charges"]
    assert (crane["premium_charged"], limit) == (1_671.23, {"option": 3, "from": "2027-06-01"})
    assert "full_term_after" not in crane


def test_one_that_holds_no_amounts_is_given_none_by_one_dated_before_it(
    book: QuoteBook, store: Target
) -> None:
    """Only what was charged of it since is known, which would be refunded as though it were all."""
    stands = made(book, Mta("2027-09-01", CRANE), Mta("2027-06-01", DEARER))
    store.script("UPDATE haute_activity SET charge = '{}' WHERE quote_option = 3;")

    launch = Mta("2027-03-01", _add("vessels", vessel="Launch", worth="100000"))
    stands = action(book, at_quote(book, stands, launch))

    assert refunded(book, stands, "2027-10-01") == [None]
    [_, crane, limit, own] = book.previous("A-1", 5)["charges"]
    assert "premium_charged" not in limit
    # What it moved the others by is on their lines, and its own on its own.
    assert own["premium_charged"] == round(1_000 * launch.left / DAYS, 2)
    assert crane["premium_charged"] == 1_671.23


def test_an_mta_moved_to_a_day_before_another_is_charged_so_from_its_next_save(
    book: QuoteBook, store: Target
) -> None:
    """Its date is typed on its sheets, so it is what they say as it is priced and saved, not
    the day it was made with."""
    stands = made(book, Mta("2027-09-01", CRANE))
    quote = at_quote(book, stands, Mta("2027-10-01", DEARER))
    after = charges(store)[-1]

    sheets = _held(book, quote)
    sheets["transaction_details"][0]["effective_date"] = "2027-06-01"
    quote = saved(book, quote, sheets)

    assert (after, charges(store)[-1]) == (round(1_500 * 92 / DAYS, 2), 753.43)
    assert [each["option"] for each in book.previous("A-1", 3)["versions"]] == [1, 2]
    # And back, when it holds no version it does not need.
    sheets["transaction_details"][0]["effective_date"] = "2027-10-01"
    saved(book, quote, sheets)
    assert charges(store)[-1] == after
    assert "versions" not in book.previous("A-1", 3)


def test_rows_that_cannot_be_told_apart_leave_the_premium_to_be_typed(
    book: QuoteBook, store: Target
) -> None:
    """The later one made two lines of the winch's, and either could be the one the policy held in
    June."""

    def split(sheets: Sheets) -> None:
        winch = _row(sheets, "equipment", item="Winch")
        place = sheets["equipment"].index(winch)
        two = [{**winch, "worth": "40000"}, {**winch, "worth": "60000"}]
        sheets["equipment"][place : place + 1] = two

    stands = made(book, Mta("2027-09-01", split))
    typed = Mta("2027-06-01", _set("equipment", {"worth": "60000"}, port="Hull"))

    quote = at_quote(book, stands, typed)

    assert charges(store)[-1] is None
    charge = book.read("A-1", 3).charge
    assert charge is not None
    assert charge.premium.why == "which rows of equipment an MTA changed cannot be told apart"
    with pytest.raises(QuoteNotReadyError) as refused:
        action(book, quote)
    assert refused.value.failing == ["its premium could not be worked out: type what it charges"]

    sheets = _held(book, quote)
    sheets["transaction_details"][0] |= {"premium_override": "12", "override_reason": "Agreed"}
    assert action(book, saved(book, quote, sheets)).stage == "actioned"
    assert charges(store)[-1] == 12.0
