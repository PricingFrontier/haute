"""The book's changes of a policy (specs/workbench): an MTA and a cancellation made from the
version the policy stands at, saved, actioned and undone; what each takes from that version;
when one is out of date; and what may rest on a version undone. Each test runs on SQLite and
on each SQL Server or PostgreSQL server the environment names, as tests/test_quote_book.py's
do."""

# The fixtures the two files share are imported, and each test names those it takes.
# ruff: noqa: F401, F811

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest

from haute._quote_store import (
    PricedOutputs,
    QuoteBook,
    QuoteLockedError,
    QuoteNotReadyError,
    QuoteOutOfDateError,
    QuoteStoreError,
    Source,
    StaleQuoteError,
    WriteSupersededError,
    open_book,
)
from haute._quote_store._actions import blocked_actions
from haute._workbench_change import Priced
from haute._workbench_form import FormSpec, PreviousVersion, with_own_tables
from haute._workbench_tables import quote_request
from haute._workbench_versions import opening_cells
from tests._store_servers import Target
from tests._workbench_helpers import documented_sql, on_sheets, reading_quotes
from tests.test_quote_book import (
    ANA,
    FORM,
    HAUTE,
    JO,
    POLICY_YEAR,
    PROJECT,
    RELEASE,
    _sent_as_the_first_was_checked,
    bind,
    book,
    column,
    document,
    final_quote,
    make,
    op,
    policy_values,
    save,
    sql,
    sqlserver_locking,
    store,
    undo,
)

#: The day the changes below take effect on, inside the policy's year.
MIDYEAR = "2027-03-01"
#: What an MTA starts with of a quote whose sheets hide some of it, the browser's in Preview too.
STARTED: dict[str, Any] = json.loads(
    (
        Path(__file__).parents[1] / "frontend/src/utils/__tests__/fixtures/policyStarted.json"
    ).read_text(encoding="utf-8")
)


def change_values(**details: Any) -> dict[str, Any]:
    """The policy's sheets as an MTA's window leaves them: its version's, with a date typed and
    inception's rates."""
    held = policy_values(**{"effective_date": MIDYEAR, "rates_basis": "Inception", **details})
    return {**held, "policy": [{"region": "north", "drivers": "3", "start": "2026-11-01"}]}


def change(
    book: QuoteBook,
    version: Any,
    relation: Any = "mta",
    **details: Any,
) -> Any:
    """An MTA of *version*, or a cancellation, made as its window makes it."""
    if relation == "cancellation":
        details.setdefault("cancellation_reason", "Sold the fleet")
    return make(
        book,
        None,  # type: ignore[arg-type]
        source=Source(version.reference, version.option, relation, version.content_version),
        values=change_values(**details),
    )


def save_change(book: QuoteBook, quote: Any, **kwargs: Any) -> Any:
    kwargs.setdefault("values", change_values())
    return save(book, quote, **kwargs)


def action(book: QuoteBook, quote: Any, **kwargs: Any) -> Any:
    given = {"operation": op(), "actor": ANA, "release": RELEASE, "version": quote.version}
    return book.action(quote.reference, quote.option, **{**given, **kwargs})


def actioned(book: QuoteBook, version: Any, relation: Any = "mta", **details: Any) -> Any:
    """A change of *version* made, saved priced and actioned."""
    typed = change_values(**details)
    if relation == "cancellation":
        typed = change_values(**{"cancellation_reason": "Sold the fleet", **details})
    return action(book, save_change(book, change(book, version, relation, **details), values=typed))


@pytest.fixture
def bound(book: QuoteBook) -> Any:
    return bind(book, final_quote(book))


def _opened(target: Target, form: FormSpec = FORM) -> QuoteBook:
    """The store *target* holds opened by an app of its own."""
    return open_book(
        target.url,
        form,
        environment=target.environment,
        haute_version=HAUTE,
        sign_in=target.sign_in,
    )


# ── Making ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("relation", ["mta", "cancellation"])
def test_a_change_is_the_next_option_of_its_policy_at_quote_and_unpriced(
    book: QuoteBook,
    bound: Any,
    store: Target,
    relation: Any,
) -> None:
    made = change(book, bound, relation)

    assert (made.label, made.stage, made.kind, made.priced) == ("A-1/2", "quote", relation, False)
    assert made.source == Source("A-1", 1, relation, bound.content_version)
    assert (made.bound_option, made.current_option, made.out_of_date) == (1, 1, None)
    assert sql(
        store,
        "SELECT stage, source_relation, source_version, content_version "
        "FROM quote_details WHERE quote_option = 2",
    ) == [("quote", relation, bound.content_version, 1)]
    held = "SELECT transaction_type FROM transaction_details WHERE quote_option = 2"
    assert sql(store, held) == [(relation,)]
    # The policy stands as it did.
    assert book.get("A-1", 1) == bound


def test_an_mta_takes_its_policys_dates_and_name_whatever_a_page_sends(
    book: QuoteBook,
    bound: Any,
) -> None:
    sent = {
        "quote_name": "Another",
        "inception_date": "2020-01-01",
        "expiry_date": "2040-01-01",
        "transaction_type": "quote",
    }
    reason = {"cancellation_reason": "None of these"}
    made = change(book, bound, **sent, **reason)
    saved = save_change(book, made, values=change_values(**sent, **reason, insured="Acme Freight"))

    assert "cancellation_reason" not in book.read("A-1", 2).values["transaction_details"][0]
    for quote in (made, saved):
        assert quote.kind == "mta"
        assert {name: quote.details.get(name) for name in sent} == {
            "quote_name": "Fleet",
            **POLICY_YEAR,
            "transaction_type": "mta",
        }
    # The rest of its details are its own to change.
    assert (saved.details["insured"], saved.details["effective_date"]) == ("Acme Freight", MIDYEAR)


def test_a_cancellation_holds_what_its_version_does_but_its_date_and_reason(
    book: QuoteBook,
    bound: Any,
) -> None:
    held = book.read("A-1", 1).values
    made = change(book, bound, "cancellation", insured="Another")
    as_made = book.read("A-1", 2).values
    other = {**change_values(cancellation_reason="Unpaid", broker="Another"), "vehicles": []}
    saved = save_change(book, made, values=other, priced=False)
    now = book.read("A-1", 2).values

    for quote, sheets, reason in (
        (made, as_made, "Sold the fleet"),
        (saved, now, "Unpaid"),
    ):
        assert quote.details["insured"] == "Acme Haulage" and "broker" not in quote.details
        [transaction] = sheets["transaction_details"]
        assert transaction["cancellation_reason"] == reason
        # It has no rates to choose, and says the day its version's were of.
        assert "rates_basis" not in transaction
        assert transaction["rating_date"] == POLICY_YEAR["inception_date"]
    # Its cells say which boxes are unticked, which the version's leave out.
    ticked = {
        name: [{key: cell for key, cell in row.items() if cell is not False} for row in rows]
        for name, rows in now.items()
    }
    assert (ticked["policy"], ticked["vehicles"]) == (held["policy"], held["vehicles"])


#: Something typed under every column of ``transaction_details``, and what no page works out.
AMOUNTS = {
    "fee": "25",
    "premium_override": "160",
    "refund_fees": True,
    "override_reason": "Agreed",
    "premium_charged": "9999",
    "fee_charged": "9999",
    "total_charged": "9999",
}


def _charging(values: dict[str, Any], amounts: dict[str, Any]) -> dict[str, Any]:
    """*values* with *amounts* typed of the entry's charges, beside what they say it is."""
    held = next(iter(values.get("transaction_details", [])), {})
    return {**values, "transaction_details": [{**held, **amounts}]}


def _amounts(store: Target, option: int) -> dict[str, Any]:
    """What the store holds of what an entry charges, but its empty cells."""
    query = f"SELECT {', '.join(AMOUNTS)} FROM transaction_details WHERE quote_option = {option}"
    [row] = sql(store, query)
    return {name: cell for name, cell in zip(AMOUNTS, row, strict=True) if cell is not None}


def test_an_entry_keeps_of_what_it_charges_only_what_is_typed_on_it(
    book: QuoteBook, store: Target
) -> None:
    sent = {"transaction_details": [AMOUNTS]}
    typed = {**policy_values(), **sent}
    quote = save(book, make(book, values=typed), values=typed)
    release = {"version": quote.version, "actor": ANA, "release": RELEASE}
    bound = bind(book, book.finalise("A-1", 1, **release))
    # What it charges is worked out from its price, and its fee is the price's, whatever the page
    # sent.
    new = {"fee": 0.0, "premium_charged": 500.0, "fee_charged": 0.0, "total_charged": 500.0}
    assert _amounts(store, 1) == new

    mta = change(book, bound)
    mta = save_change(book, mta, values=_charging(change_values(), AMOUNTS))
    amounts = {
        "fee": 25.0,
        "premium_override": 160.0,
        "override_reason": "Agreed",
        "premium_charged": 160.0,
        "fee_charged": 25.0,
        "total_charged": 160.0 + 25.0,
    }
    assert _amounts(store, 2) == amounts
    # A cancellation holds its version's inputs, but what it charges is its own, worked out as
    # it is made: 306 of the 365 days of the premium bound, and all of the MTA's.
    cancellation = change(book, action(book, mta), "cancellation")
    refund = -round(500.0 * 306 / 365 + 160.0, 2)
    assert _amounts(store, 3) == {
        "premium_charged": refund,
        "fee_charged": 0.0,
        "total_charged": refund,
    }
    save_change(
        book,
        cancellation,
        values=_charging(change_values(cancellation_reason="Sold"), AMOUNTS),
        priced=False,
    )
    assert _amounts(store, 3) == {
        **amounts,
        "refund_fees": True,
        # Its own fee, and the MTA's back.
        "fee_charged": 0.0,
        "total_charged": 160.0,
    }
    # The entries before it charge what they did.
    assert (_amounts(store, 1), _amounts(store, 2)) == (new, amounts)


def _hiding(kind: str = "cancellation", *typed: str) -> FormSpec:
    """The policy with sheets hiding on a *kind* what they show on any other entry, its columns
    *typed* there aside, and, unless the region is the south, a limit started at 5,000 and a
    box."""
    schema = FORM.model_dump(mode="json", by_alias=True)["schema"]
    policy = next(table for table in schema["tables"] if table["name"] == "policy")
    limit = column("cover_limit", "float", default_value="5000")
    policy["inputs"] += [limit, column("flood", "bool")]

    def widget(at: int, kind: str, table: str, names: list[str], *tests: dict[str, Any]) -> Any:
        return {
            "id": f"w_{at}",
            "name": f"w_{at}",
            "type": kind,
            **{"x": 0, "y": at * 120, "w": 400, "h": 100},
            "fields": [{"table": table, "column": name} for name in names],
            "show_when": {"match": "all", "conditions": list(tests)},
        }

    kept = {"table": "transaction_details", "column": "transaction_type"}
    whole: dict[str, Any] = {**kept, "op": "not_equals", "values": [kind]}
    south = {"table": "policy", "column": "region", "op": "equals", "values": ["south"]}
    others = [name for name in ("region", "drivers", "telematics") if name not in typed]
    widgets = [
        widget(0, "collection", "policy", others, whole),
        widget(1, "tableInput", "vehicles", ["value", "garaged"], whole),
        widget(2, "collection", "policy", ["cover_limit", "flood"], south, whole),
        widget(3, "collection", "transaction_details", ["transaction_type"]),
        widget(4, "collection", "policy", list(typed)),
    ]
    section = {"id": "s", "title": "s", "height": 600, "widgets": widgets}
    page = {"id": "p", "title": "Sheet 1", "width": 1280, "sections": [section]}
    return with_own_tables(
        FormSpec.model_validate({"name": PROJECT, "schema": schema, "pages": [page]})
    )


def test_a_cancellation_holds_and_prices_what_its_sheets_hide_as_its_version_does(
    store: Target,
) -> None:
    """Hidden there alone, a value is the policy's still; and what the version holds nothing in
    is neither at its default nor unticked."""
    form = _hiding()
    store.make(form)
    with _opened(store, form) as book:
        bound = bind(book, final_quote(book))
        made = change(book, bound, "cancellation")
        saved = save_change(book, made, values=change_values(cancellation_reason="Unpaid"))
        opened = book.read("A-1", 2)
        previous = book.previous("A-1", 2)

    for table, held in (
        ("policy", "region, drivers, telematics, cover_limit, flood"),
        ("vehicles", "row_number, reg, value, garaged"),
    ):
        first, second = (
            sorted(sql(store, f"SELECT {held} FROM {table} WHERE quote_option = {option}"))
            for option in (1, saved.option)
        )
        assert first == second
    unheld = sql(store, "SELECT cover_limit, flood FROM policy WHERE quote_option = 2")
    assert unheld == [(None, None)]
    request = quote_request(form, opened.values)
    assert request["policy"] == {
        name: value for name, value in previous["inputs"]["policy"].items() if value is not None
    }
    assert request["policy"]["telematics"] is False and "flood" not in request["policy"]
    assert [row["garaged"] for row in request["vehicles"]] == [True, False]


def test_an_mta_holds_what_its_sheets_hide_but_what_they_hide_for_what_is_typed(
    store: Target,
) -> None:
    """Hidden for what the entry is, a value is the policy's still, whatever its rules, which
    nobody can reach it to put right; hidden for the region typed, it is left out as on a quote."""
    form = _hiding("mta", "region")
    policy = next(table for table in form.data_schema.tables if table.name == "policy")
    next(each for each in policy.inputs if each.name == "drivers").required = True
    store.make(form)
    held = "SELECT region, drivers, telematics, cover_limit, flood FROM policy"
    with _opened(store, form) as book:
        values = policy_values()
        values["policy"][0].update(region="south", cover_limit="7500", flood=True)
        quote = save(book, make(book, "A-1", values=values), values=values)
        bound = bind(
            book, book.finalise("A-1", 1, version=quote.version, actor=ANA, release=RELEASE)
        )
        [version] = sql(store, held)
        # As one priced by hand could be stored.
        store.script("UPDATE policy SET drivers = NULL;")
        sheets = {
            **book.read("A-1", 1).values,
            "transaction_details": [{"effective_date": MIDYEAR, "rates_basis": "Inception"}],
        }
        source = Source("A-1", 1, "mta", bound.content_version)

        mta = make(book, None, source=source, values=sheets)  # type: ignore[arg-type]
        mta = save_change(book, mta, values=book.read("A-1", 2).values)

        assert version[0] == "south" and version[3:] == (7500.0, 1)
        kept = (version[0], None, *version[2:])
        assert sql(store, f"{held} WHERE quote_option = 2") == [kept]
        assert mta.details["validation_passed"] is True
        rows = "SELECT row_number, reg, value, garaged FROM vehicles WHERE quote_option = "
        assert sorted(sql(store, rows + "2")) == sorted(sql(store, rows + "1")) != []

        moved = book.read("A-1", 2).values
        moved["policy"][0]["region"] = "north"
        save_change(book, mta, values=moved)

    assert sql(store, f"{held} WHERE quote_option = 2") == [("north", None, kept[2], None, None)]


def _passing(shown: dict[str, Any] | None = None) -> FormSpec:
    """The policy with whether the pipeline passes each vehicle, its vehicles on the sheets while
    *shown*, or always."""
    spec = FORM.model_dump(mode="json", by_alias=True)
    vehicles = next(table for table in spec["schema"]["tables"] if table["name"] == "vehicles")
    vehicles["outputs"] = [column("safe", "bool", validation=True)]
    typed = ["reg", "value", "garaged", "mileage"]
    return on_sheets(
        with_own_tables(FormSpec.model_validate(spec)),
        ("policy", ["region"], None),
        ("vehicles", typed, shown),
    )


@pytest.mark.parametrize(
    "third",
    [[{"row_number": 3, "safe": False}], [{"row_number": 3, "safe": None}], []],
    ids=["failed", "empty", "left out"],
)
def test_an_mta_is_actioned_only_once_the_pipeline_passes_every_row_it_holds(
    store: Target, third: list[dict[str, Any]]
) -> None:
    """One its sheets show nothing of is priced all the same, and has not passed where the
    pipeline gives it nothing."""
    south = {"table": "policy", "column": "region", "op": "equals", "values": ["south"]}
    listed, since = _passing(), _passing(south)
    first = {"row_number": 1, "safe": True}

    def answered(*vehicles: dict[str, Any]) -> dict[str, Any]:
        return {**document(), "vehicles": [first, *vehicles]}

    passed = answered({"row_number": 3, "safe": True})
    store.make(listed)
    with _opened(store, listed) as book:
        quote = save(
            book, make(book, values=policy_values()), values=policy_values(), document=passed
        )
        bound = bind(
            book, book.finalise("A-1", 1, version=quote.version, actor=ANA, release=RELEASE)
        )
    with _opened(store, since) as book:
        sheets = {
            **book.read("A-1", 1).values,
            "transaction_details": [{"effective_date": MIDYEAR, "rates_basis": "Inception"}],
        }
        assert "vehicles" not in quote_request(since, sheets)
        source = Source("A-1", 1, "mta", bound.content_version)
        mta = make(book, None, source=source, values=sheets)  # type: ignore[arg-type]

        mta = save_change(book, mta, values=sheets, document=answered(*third))

        assert mta.details["validation_passed"] is False
        with pytest.raises(QuoteNotReadyError, match="vehicles row 3.safe does not pass"):
            action(book, mta)
        mta = save_change(book, mta, values=sheets, document=passed)
        assert mta.details["validation_passed"] is True
        assert action(book, mta).stage == "actioned"


@pytest.mark.parametrize("case", STARTED["cases"], ids=lambda case: case["name"])
@pytest.mark.repeats_sqlite
def test_an_mta_starts_with_what_its_version_holds(store: Target, case: dict[str, Any]) -> None:
    """Preview's is made in the browser (``frontend/src/utils/policyChange.ts``), so both are held
    to the same examples."""
    spec = copy.deepcopy(STARTED["form"])
    values = spec.pop("sample")
    values["policy"][0].update(case.get("typed", {}))
    for widget in spec["pages"][0]["sections"][0]["widgets"]:
        [field] = widget["fields"]
        widget["show_when"]["conditions"] = case["shows"].get(field["column"], [])
    form = FormSpec.model_validate(spec)
    assert opening_cells(form, quote_request(form, values))["policy"] == [case["cells"]]
    store.make(form)
    with _opened(store, form) as book:
        quote = save(book, make(book, "A-1", values=values), values=values, document={})
        bind(book, book.finalise("A-1", 1, version=quote.version, actor=ANA, release=RELEASE))
        opened = book.read("A-1", 1)
        source = Source("A-1", 1, "mta", opened.quote.content_version)
        entry = {"effective_date": MIDYEAR, "rates_basis": "Inception"}

        make(book, None, source=source, values={**opened.values, "transaction_details": [entry]})  # type: ignore[arg-type]

        assert book.read("A-1", 2).values["policy"] == [case["started"]]


def test_a_change_is_made_only_of_the_version_the_policy_stands_at(book: QuoteBook) -> None:
    final = final_quote(book)
    with pytest.raises(QuoteLockedError, match="Bind A-1/1 before making an MTA of it"):
        change(book, final)

    bound = bind(book, final)
    first = actioned(book, bound)
    with pytest.raises(QuoteLockedError, match="A-1/2 is actioned: make an MTA of it rather than"):
        change(book, bound)
    with pytest.raises(QuoteLockedError, match="A-1/2 is actioned: renew it rather than A-1/1"):
        make(book, "R-1", source=Source("A-1", 1, "renewal"))

    second = change(book, first, effective_date="2027-04-01")
    # One at quote is no version of the policy yet.
    with pytest.raises(QuoteLockedError, match="A-1/2 is actioned: make a cancellation of it"):
        change(book, second, "cancellation")
    with pytest.raises(QuoteLockedError, match="Action A-1/3 before renewing it"):
        make(book, "R-1", source=Source("A-1", 3, "renewal"))
    assert second.source.label == "A-1/2"


def test_a_policy_cancelled_takes_no_other_change(book: QuoteBook, bound: Any) -> None:
    made = change(book, bound, "cancellation")
    reader = blocked_actions(made, FORM, RELEASE, book.now(), can_edit=False)
    assert "action" in reader and "export" not in reader
    cancelled = action(book, made)

    assert (cancelled.stage, cancelled.current_option) == ("actioned", 2)
    reasons = blocked_actions(cancelled, FORM, RELEASE, book.now())
    assert reasons["amend"] == "The policy is cancelled"
    assert {"mta", "cancellation", "alternative", "duplicate"} <= reasons.keys()
    assert {"renewal", "undo action"}.isdisjoint(reasons)
    for relation in ("mta", "cancellation"):
        with pytest.raises(QuoteLockedError, match="A-1/2 cancels the policy, which takes no"):
            change(book, cancelled, relation)
    for relation, reference in (("alternative", None), ("duplicate", "D-1")):
        with pytest.raises(QuoteLockedError, match="A-1/2 is a cancellation: nothing but a"):
            make(book, reference, source=Source("A-1", 2, relation))  # type: ignore[arg-type]
    assert make(book, "R-1", source=Source("A-1", 2, "renewal")).stage == "draft"


@pytest.mark.parametrize(
    ("relation", "details", "why"),
    [
        ("mta", {"effective_date": ""}, "transaction_details.effective_date needs a value"),
        (
            "mta",
            {"effective_date": "2026-12-31"},
            "An MTA of A-1/1 cannot be made yet: transaction_details.effective_date must be from "
            "1 January 2027 to 31 December 2027.",
        ),
        ("mta", {"effective_date": "2028-01-01"}, "must be from 1 January 2027"),
        (
            "cancellation",
            {"cancellation_reason": " "},
            "A cancellation of A-1/1 cannot be made yet: transaction_details.cancellation_reason "
            "needs",
        ),
    ],
)
@pytest.mark.repeats_sqlite
def test_a_change_misdated_or_without_a_reason_is_not_made(
    book: QuoteBook,
    bound: Any,
    relation: Any,
    details: dict[str, str],
    why: str,
) -> None:
    with pytest.raises(QuoteNotReadyError, match=why) as refused:
        change(book, bound, relation, **details)

    assert len(refused.value.failing) == 1
    assert len(book.page().quotes) == 1


def test_a_change_is_dated_any_day_the_policy_covers_whatever_was_made_before_it(
    book: QuoteBook,
    bound: Any,
) -> None:
    def dated(version: Any) -> None:
        for relation in ("mta", "cancellation"):
            for day in POLICY_YEAR.values():
                assert change(book, version, relation, effective_date=day).stage == "quote"
            with pytest.raises(QuoteNotReadyError, match="must be from 1 January 2027 to 31 Dec"):
                change(book, version, relation, effective_date="2026-12-31")

    dated(bound)
    dated(actioned(book, bound))


def test_a_change_of_contents_its_window_was_not_filled_from_is_refused(
    book: QuoteBook,
    bound: Any,
) -> None:
    """Undone, reopened, saved and bound again since the window was filled: made, it would put
    the old contents back with nothing to say so."""
    again = _rebound(book, bound)

    assert again.content_version > bound.content_version
    with pytest.raises(StaleQuoteError, match="A-1/1 has changed since you opened it"):
        change(book, bound)
    assert change(book, again).source.content_version == again.content_version


def _rebound(book: QuoteBook, bound: Any) -> Any:
    """The bound quote undone, reopened, saved with other contents and bound again."""
    draft = book.reopen(
        "A-1", 1, version=undo(book, bound).version, actor=ANA, reason="A lower excess"
    )
    ready = save(book, draft, values=policy_values(insured="Acme Logistics"))
    return bind(book, book.finalise("A-1", 1, version=ready.version, actor=ANA, release=RELEASE))


def test_an_alternative_of_an_mta_is_another_of_the_same_version(
    book: QuoteBook,
    bound: Any,
) -> None:
    first = change(book, bound)

    second = make(
        book,
        None,  # type: ignore[arg-type]
        source=Source("A-1", 2, "alternative"),
        values=change_values(expiry_date="2040-01-01", rates_basis="Effective date"),
    )

    assert (second.label, second.kind, second.stage) == ("A-1/3", "mta", "quote")
    # The day it takes effect on and the rates it is priced at are the ones it was made with.
    [held] = book.read("A-1", 3).values["transaction_details"]
    assert (held["effective_date"], held["rates_basis"]) == (MIDYEAR, "Effective date")
    assert (second.source, second.details["expiry_date"]) == (
        first.source,
        POLICY_YEAR["expiry_date"],
    )
    # A duplicate of one is a new quote, saying nothing of a change.
    copied = make(book, "D-1", source=Source("A-1", 2, "duplicate"), values=change_values())
    assert (copied.kind, copied.stage, "effective_date" in copied.details) == (
        "quote",
        "draft",
        False,
    )


def test_a_change_made_under_its_key_again_is_the_one_it_made(
    book: QuoteBook,
    bound: Any,
) -> None:
    given: dict[str, Any] = {
        "operation": op(),
        "actor": ANA,
        "at": book.now(),
        "values": change_values(),
        "reference": None,
        "source": Source("A-1", 1, "mta", bound.content_version),
    }

    assert book.create(**given).quote == book.create(**given).quote
    with pytest.raises(QuoteStoreError, match="It takes the reference of the quote it is made"):
        book.create(**{**given, "operation": op(), "reference": "B-1"})


# ── Actioning and undoing ───────────────────────────────────────────────────


def test_an_actioned_change_is_the_policy_from_then_holding_what_it_held(
    book: QuoteBook,
    bound: Any,
) -> None:
    ready = save_change(book, change(book, bound))
    before = book.read("A-1", 2)

    done = action(book, ready, actor=JO)

    after = book.read("A-1", 2)
    assert (done.stage, done.version, done.content_version) == (
        "actioned",
        ready.version + 1,
        ready.content_version,
    )
    assert (after.outputs, after.values["policy"]) == (before.outputs, before.values["policy"])
    assert done.locked_by == JO and done.locked_at is not None
    assert (done.bound_option, done.current_option) == (1, 2)
    assert book.get("A-1", 1).current_option == 2
    # It takes nothing more than a bound quote does.
    refused = "A-1/2 is actioned: undo that, giving a reason, to change it"
    with pytest.raises(QuoteLockedError, match=refused):
        save_change(book, done)
    with pytest.raises(QuoteLockedError, match=refused):
        book.archive("A-1", 2, version=done.version, actor=ANA)
    with pytest.raises(QuoteLockedError, match="A-1/2 is actioned already"):
        action(book, done)


def test_a_change_is_actioned_only_saved_on_the_release_with_every_check_passed(
    book: QuoteBook,
    bound: Any,
) -> None:
    made = change(book, bound)
    with pytest.raises(QuoteNotReadyError, match="Save A-1/2 without errors before actioning it"):
        action(book, made)

    misdated = save_change(book, made, values=change_values(effective_date="2028-01-01"))
    with pytest.raises(
        QuoteNotReadyError,
        match="A-1/2 cannot be actioned yet: transaction_details.effective_date must be from",
    ):
        action(book, misdated)
    assert misdated.details["validation_passed"] is False

    ready = save_change(book, misdated)
    assert ready.details["validation_passed"] is True
    for refused in (made, misdated):
        assert "action" in blocked_actions(refused, FORM, RELEASE, book.now())
    assert "action" in blocked_actions(ready, FORM, "release-2", book.now())
    assert "action" not in blocked_actions(ready, FORM, RELEASE, book.now())
    reader = blocked_actions(ready, FORM, RELEASE, book.now(), can_edit=False)
    assert "action" in reader and "export" not in reader
    assert "export" in blocked_actions(misdated, FORM, RELEASE, book.now(), can_edit=False)
    with pytest.raises(QuoteNotReadyError, match="save it again before actioning it"):
        action(book, ready, release="release-2")
    assert action(book, ready).stage == "actioned"


@pytest.mark.repeats_sqlite
def test_disabled_actions_explain_the_next_step_for_each_kind_of_entry(book: QuoteBook) -> None:
    def reasons(quote: Any) -> dict[str, str]:
        return blocked_actions(quote, FORM, RELEASE, book.now())

    draft = reasons(make(book, "D-1"))
    assert draft["bind"] == draft["not_taken_up"] == "Mark it final first"
    assert draft["amend"] == "Still a draft: edit it instead"
    assert draft["action"] == draft["undo action"] == "Only an MTA or a cancellation is actioned"
    assert draft["undo bind"] == "D-1/1 is not bound"

    policy = bind(book, final_quote(book))
    assert reasons(policy)["reopen"] == "A-1/1 is bound: undo the bind first"
    pending = change(book, policy)
    cancellation = change(book, policy, "cancellation")
    for entry, what in ((pending, "An MTA"), (cancellation, "A cancellation")):
        why = reasons(entry)
        assert why["amend"] == "Still at quote: edit it instead"
        assert why["bind"] == why["undo bind"] == f"{what} is actioned, not bound"
        assert why["final"] == f"{what} is actioned, not marked final"
        assert why["reopen"] == "Only a quote is reopened"
        assert why["declined"] == "Only a quote is declined"
        assert why["not_taken_up"] == "Only a quote is marked not taken up"

    done = action(book, save_change(book, pending))
    assert reasons(done)["amend"] == "A-1/2 is actioned: make another MTA instead"
    stale = reasons(book.get(cancellation.reference, cancellation.option))
    assert stale["renewal"] == stale["action"] == "Out of date: A-1/2 was actioned since"


def test_a_change_is_neither_marked_final_nor_bound_and_a_quote_not_actioned(
    book: QuoteBook,
    bound: Any,
) -> None:
    ready = save_change(book, change(book, bound))
    said = "A-1/2 is an MTA, which is actioned, never marked final or bound"

    with pytest.raises(QuoteLockedError, match=said):
        book.finalise("A-1", 2, version=ready.version, actor=ANA, release=RELEASE)
    with pytest.raises(QuoteLockedError, match=said):
        bind(book, ready)
    with pytest.raises(QuoteLockedError, match="B-1/1 is no MTA or cancellation"):
        action(book, save(book, make(book, "B-1")))


def test_an_undo_takes_an_actioned_change_back_to_quote_and_only_the_newest(
    book: QuoteBook,
    bound: Any,
) -> None:
    first = actioned(book, bound)
    second = actioned(book, first, effective_date="2027-04-01")

    with pytest.raises(QuoteLockedError, match="A-1/2 is an MTA of A-1/1: undo A-1/2 before"):
        undo(book, bound)
    with pytest.raises(QuoteLockedError, match="A-1/3 is an MTA of A-1/2: undo A-1/3 before"):
        undo(book, first)
    back = undo(book, second, reason="Wrong date")
    assert (back.stage, back.current_option, back.locked_by) == ("quote", 2, None)
    newest = book.activity("A-1", 3).entries[-1]
    assert (newest.action, newest.reason) == ("undone", "Wrong date")

    # At quote it rests on the one before it still.
    with pytest.raises(QuoteLockedError, match="A-1/3 is an MTA of A-1/2: archive A-1/3 before"):
        undo(book, first)
    book.archive("A-1", 3, version=back.version, actor=ANA)
    assert undo(book, first).stage == "quote"


#: The day each entry of A-1 takes effect on and whether it cancels from inception, as the
#: Quotes list reads them in quote_details and as transaction_details says them.
CHANGE_DAYS = (
    "SELECT d.quote_option, d.change_date, t.effective_date, d.change_from_inception, "
    "t.cancelled_from_inception FROM quote_details AS d JOIN transaction_details AS t "
    "ON t.quote_reference = d.quote_reference AND t.quote_option = d.quote_option "
    "ORDER BY d.quote_option"
)


def test_the_list_reads_of_a_change_what_its_own_table_says_through_every_write(
    book: QuoteBook, store: Target, bound: Any
) -> None:
    def said() -> list[tuple[Any, ...]]:
        rows = sql(store, CHANGE_DAYS)
        assert [(str(row[1]), bool(row[3])) for row in rows] == [
            (str(row[2]), bool(row[4])) for row in rows
        ]
        return [
            (row[0], None if row[1] is None else str(row[1])[:10], bool(row[3])) for row in rows
        ]

    mta = change(book, bound)
    assert said() == [(1, None, False), (2, MIDYEAR, False)]
    mta = save_change(book, mta, values=change_values(effective_date="2027-04-01"))
    moved = [(1, None, False), (2, "2027-04-01", False)]
    assert said() == moved

    # Nothing but a save writes either.
    mta = book.archive("A-1", 2, version=mta.version, actor=ANA)
    mta = book.restore("A-1", 2, version=mta.version, actor=ANA)
    mta = undo(book, action(book, mta))
    mta = book.assign("A-1", 2, version=mta.version, actor=ANA, assignee=JO)
    assert said() == moved

    book.archive("A-1", 2, version=mta.version, actor=ANA)
    inception = POLICY_YEAR["inception_date"]
    actioned(book, bound, "cancellation", effective_date=inception, cancelled_from_inception=True)
    assert said() == [*moved, (3, inception, True)]


def test_a_save_that_fails_part_way_leaves_both_tables_as_they_were(
    book: QuoteBook, store: Target, bound: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    mta = save_change(book, change(book, bound))
    before = sql(store, CHANGE_DAYS)
    whole = QuoteBook._write_rows

    def breaks(self: QuoteBook, connection: Any, rows: Any) -> None:
        # As a database that goes away once quote_details and some of the rest are written.
        whole(self, connection, {name: rows[name] for name in list(rows)[:2]})
        raise RuntimeError("gone")

    monkeypatch.setattr(QuoteBook, "_write_rows", breaks)
    with pytest.raises(RuntimeError, match="gone"):
        save_change(book, mta, values=change_values(effective_date="2027-04-01"))

    assert sql(store, CHANGE_DAYS) == before
    assert book.get("A-1", 2).version == mta.version


def test_an_action_and_its_undo_sent_again_act_once(book: QuoteBook, bound: Any) -> None:
    ready = save_change(book, change(book, bound))
    key, back_key = op(), op()

    done = action(book, ready, operation=key)
    assert action(book, ready, operation=key) == done
    back = undo(book, done, operation=back_key)
    assert undo(book, done, operation=back_key) == back

    with pytest.raises(WriteSupersededError, match="Your action of A-1/2 landed at"):
        action(book, ready, operation=key)
    actions = [entry.action for entry in book.activity("A-1", 2).entries]
    assert (actions.count("actioned"), actions.count("undone")) == (1, 1)


# ── Out of date ─────────────────────────────────────────────────────────────


def _refused_out_of_date(book: QuoteBook, quote: Any, why: str) -> None:
    """*quote*, saying *why* it is out of date, takes nothing that would price or carry it on,
    and everything else."""
    stands = book.get(quote.reference, quote.option)
    assert stands.out_of_date == why
    said = f"{quote.label} is out of date: {why}."
    for refused in (
        lambda: save_change(book, stands),
        lambda: action(book, stands),
        lambda: book.previous(quote.reference, quote.option),
        lambda: book.held(quote.reference, quote.option),
        lambda: book.read_to_export(quote.reference, quote.option, release=RELEASE),
        lambda: book.record_export(
            quote.reference, quote.option, version=stands.version, actor=ANA, release=RELEASE
        ),
        lambda: make(book, None, source=Source(quote.reference, quote.option, "alternative")),  # type: ignore[arg-type]
    ):
        with pytest.raises(QuoteOutOfDateError) as caught:
            refused()
        assert (str(caught.value), caught.value.error_code) == (said, "quote_out_of_date")
    assert book.get(quote.reference, quote.option) == stands
    book.set_note(quote.reference, quote.option, actor=JO, note="Make it again")
    make(book, f"D-{op()}", source=Source(quote.reference, quote.option, "duplicate"))


def test_one_of_two_changes_actioned_leaves_the_other_out_of_date_until_it_is_undone(
    book: QuoteBook,
    bound: Any,
) -> None:
    first, second = (save_change(book, change(book, bound)) for _ in range(2))
    done = action(book, second)

    _refused_out_of_date(book, first, "A-1/3 was actioned since")
    listed = {q.option: q.out_of_date for q in book.page().quotes}
    assert listed[2] == "A-1/3 was actioned since" and listed[3] is None

    undo(book, done)
    assert book.get("A-1", 2).out_of_date is None
    assert action(book, first).stage == "actioned"


def test_a_change_restored_after_its_policy_was_undone_and_saved_again_is_out_of_date(
    book: QuoteBook,
    bound: Any,
) -> None:
    ready = save_change(book, change(book, bound))
    put_by = book.archive("A-1", 2, version=ready.version, actor=ANA)
    undone = undo(book, bound)
    # While its policy is undone it changes nothing.
    with pytest.raises(QuoteLockedError, match="A-1/2 changes A-1/1, which was undone since"):
        book.restore("A-1", 2, version=put_by.version, actor=ANA)

    draft = book.reopen("A-1", 1, version=undone.version, actor=ANA, reason="A lower excess")
    saved = save(book, draft, values=policy_values(insured="Acme Logistics"))
    again = book.finalise("A-1", 1, version=saved.version, actor=ANA, release=RELEASE)
    bind(book, again)
    book.restore("A-1", 2, version=put_by.version, actor=ANA)

    _refused_out_of_date(book, ready, "A-1/1 has changed since")


def test_a_policy_undone_and_bound_again_as_it_was_leaves_its_change_in_date(
    book: QuoteBook,
    bound: Any,
) -> None:
    ready = save_change(book, change(book, bound))
    put_by = book.archive("A-1", 2, version=ready.version, actor=ANA)
    bind(book, undo(book, bound))

    restored = book.restore("A-1", 2, version=put_by.version, actor=ANA)

    assert (restored.stage, restored.out_of_date) == ("quote", None)
    assert action(book, restored).stage == "actioned"


def test_a_version_undone_leaves_nothing_of_a_renewal_to_go_on(
    book: QuoteBook,
    bound: Any,
) -> None:
    """Renewed from a change since undone, which could not be renewed now."""
    done = actioned(book, bound)
    renewal = final_quote(book, "R-1", Source("A-1", 2, "renewal"))
    with pytest.raises(QuoteLockedError, match="A-1/2 was renewed to R-1/1: archive R-1/1 before"):
        undo(book, done)
    put_by = book.archive("R-1", 1, version=renewal.version, actor=ANA)
    back = undo(book, done)

    said = "R-1/1 was renewed from A-1/2, which was undone since: action A-1/2 first"
    for quote in (book.read("R-1", 1).quote, book.policy("R-1").entries[0]):
        reasons = blocked_actions(quote, FORM, RELEASE, book.now())
        assert said in reasons["restore"] and said in reasons["alternative"]
    with pytest.raises(QuoteLockedError, match=said):
        book.restore("R-1", 1, version=put_by.version, actor=ANA)
    with pytest.raises(QuoteLockedError, match=said):
        make(book, None, source=Source("R-1", 1, "alternative"))  # type: ignore[arg-type]

    action(book, back)
    restored = book.restore("R-1", 1, version=put_by.version, actor=ANA)
    assert bind(book, restored).stage == "bound"


# ── What it is priced on, and exported as ───────────────────────────────────


def test_the_previous_version_is_the_policys_rows_as_the_store_holds_them(
    book: QuoteBook,
    bound: Any,
) -> None:
    made = change(book, bound)

    section = book.previous("A-1", 2)

    details = section["inputs"]["quote_details"]
    assert {name: details[name] for name in POLICY_YEAR} == POLICY_YEAR
    assert not details.keys() & {"stage", "validation_passed"}
    # Past what a browser holds exactly, and the blank row between the two vehicles is none.
    assert [
        (row["row_number"], row["reg"], row["mileage"]) for row in section["inputs"]["vehicles"]
    ] == [(1, "AB12 CDE", None), (3, "XY34 ZZZ", 9007199254740993)]
    # What each entry of its term charged, from the day it did.
    first = {
        "option": 1,
        "from": POLICY_YEAR["inception_date"],
        "premium_charged": 500.0,
        "fee_charged": 0.0,
    }
    assert section["charges"] == [first]
    assert [each.option for each in PreviousVersion.model_validate(section).charges] == [1]

    # A change of a change is priced on that change, and follows what both charged.
    dearer = {"transaction_details": {"full_term_premium": 700.0}}
    done = action(book, save_change(book, made, document={**document(), **dearer}))
    change(book, done, effective_date="2027-04-01")
    later = book.previous("A-1", 3)
    assert later["inputs"]["policy"]["drivers"] == 3
    # With what the policy cost for the full term before each and after it, only to be shown.
    changed = {
        "option": 2,
        "from": MIDYEAR,
        "full_term_before": 500.0,
        "full_term_after": 700.0,
        "premium_charged": round(200.0 * 306 / 365, 2),
        "fee_charged": 0.0,
    }
    began = {**first, "full_term_before": None, "full_term_after": 500.0}
    assert later["charges"] == [began, changed]
    with pytest.raises(QuoteStoreError, match="A-1/1 changes no policy"):
        book.previous("A-1", 1)


def _covering(*covers: str) -> FormSpec:
    """The policy with a table of a row for each of *covers*."""
    schema = FORM.model_dump(mode="json", by_alias=True)["schema"]
    cover = column(
        "cover",
        options=list(covers),
        index="values",
        options_source={"file": "covers.csv", "column": "cover"},
    )
    tables = [table for table in schema["tables"] if table["name"] in ("quote_details", "premium")]
    return with_own_tables(
        FormSpec.model_validate(
            {
                "name": PROJECT,
                "schema": {
                    "tables": [
                        *tables,
                        {
                            "name": "covers",
                            "rows": "many",
                            "inputs": [cover, column("sum_insured", "int")],
                        },
                    ]
                },
                "pages": FORM.model_dump(by_alias=True)["pages"],
            }
        )
    )


COVERED = {
    "quote_details": policy_values()["quote_details"],
    "covers": [{"cover": "fire", "sum_insured": "1"}, {"cover": "theft", "sum_insured": "2"}],
}
COVERED_PRICE = {"premium": {"total_premium": 1.0, "referred": False}}
WIDE = _covering("fire", "theft")


def _dated(values: Any = COVERED) -> Any:
    """*values* as a change's sheets hold them, its date typed and a cancellation's reason."""
    typed = {"effective_date": MIDYEAR, "cancellation_reason": "Sold the fleet"}
    return {**values, "transaction_details": [typed]}


def _covered(store: Target) -> Any:
    """A policy covering fire and theft, bound by a release that allows both alone."""
    store.make(WIDE)
    with _opened(store, WIDE) as book:
        ready = save(book, make(book, values=COVERED), values=COVERED, document=COVERED_PRICE)
        final = book.finalise("A-1", 1, version=ready.version, actor=ANA, release=RELEASE)
        return bind(book, final)


def _change_covered(book: QuoteBook, bound: Any, relation: Any) -> Any:
    source = Source("A-1", 1, relation, bound.content_version)
    return make(book, None, source=source, values=_dated())  # type: ignore[arg-type]


@pytest.mark.parametrize("already_made", [False, True])
def test_cancellation_preserves_removed_cover_on_creation_save_and_undo(
    store: Target, already_made: bool
) -> None:
    bound = _covered(store)
    if already_made:
        with _opened(store, WIDE) as book:
            _change_covered(book, bound, "cancellation")
    rows = "SELECT cover, sum_insured FROM covers WHERE quote_option = 2 ORDER BY cover"
    with _opened(store, _covering("fire")) as book:
        if not already_made:
            _change_covered(book, bound, "cancellation")
        opened = book.read("A-1", 2)
        assert opened.dropped == ["covers row 2 (theft)"]
        expected = [("fire", 1), ("theft", 2)]
        assert sql(store, rows) == expected
        saved = save(book, opened.quote, values={**opened.values, "covers": []}, priced=False)
        assert sql(store, rows) == expected
        assert book.read("A-1", 2).dropped == opened.dropped
        done = action(book, saved)
        assert undo(book, done).stage == "quote"
        assert sql(store, rows) == expected


def test_a_cancellation_copies_newly_kept_columns_even_on_a_removed_cover(store: Target) -> None:
    bound = _covered(store)
    form = _covering("fire")
    with _opened(store, form) as book:
        made = _change_covered(book, bound, "cancellation")
        prepared = book.prepare_save("A-1", 2, values=_dated(), actor=ANA, at=book.now())

    store.run(
        "ALTER TABLE covers ADD prior_limit BIGINT NULL",
        "UPDATE covers SET prior_limit = 40 WHERE quote_option = 1 AND cover = 'theft'",
    )
    with _opened(store, form) as reopened:
        reopened.commit_save(prepared, operation=op(), version=made.version, priced=None)

    rows = "SELECT cover, prior_limit FROM covers WHERE quote_option = 2 ORDER BY cover"
    assert sql(store, rows) == [("fire", None), ("theft", 40)]


def test_a_version_holding_a_row_the_form_no_longer_allows_takes_no_mta(store: Target) -> None:
    """A row left off the sheets would read as taken off the policy."""
    bound = _covered(store)
    with _opened(store, _covering("fire")) as book:
        with pytest.raises(QuoteNotReadyError, match=r"A-1/1 holds covers row 2 \(theft\)"):
            _change_covered(book, bound, "mta")


def test_an_mta_made_before_its_versions_row_was_disallowed_is_neither_priced_nor_saved(
    store: Target,
) -> None:
    """The row is on none of the sheets the change is typed on or read back to, so pricing it
    would charge for its going, and a save would lose it."""
    bound = _covered(store)
    with _opened(store, WIDE) as book:
        made = _change_covered(book, bound, "mta")
    rows = "SELECT cover, sum_insured FROM covers WHERE quote_option = 2 ORDER BY cover"
    held = sql(store, rows)

    with _opened(store, _covering("fire")) as book:
        opened = book.read("A-1", 2)
        assert opened.dropped == ["covers row 2 (theft)"]
        refused = r"A-1/1 holds covers row 2 \(theft\), which the form no longer allows"
        with pytest.raises(QuoteNotReadyError, match=refused):
            book.written(made, opened.values, at=book.now(), actor=ANA)
        with pytest.raises(QuoteNotReadyError, match=refused):
            save(book, made, values=opened.values, document=COVERED_PRICE)
        with pytest.raises(QuoteNotReadyError, match=refused):
            save(book, made, values=opened.values, priced=False)
        with pytest.raises(QuoteNotReadyError, match=refused):
            another = Source("A-1", 2, "alternative")
            make(book, None, source=another, values=opened.values)  # type: ignore[arg-type]
        assert sql(store, rows) == held

    # Allowed again, it goes on as it was.
    with _opened(store, WIDE) as book:
        values = book.read("A-1", 2).values
        assert save(book, made, values=values, document=COVERED_PRICE).priced


def test_a_change_has_no_row_for_a_value_allowed_since_its_policy_was_saved(
    store: Target,
) -> None:
    """It holds what its version does: an MTA until something is typed in the row its sheets give
    it, and a cancellation, on which nothing of the policy is typed, always."""
    bound = _covered(store)
    wider = _covering("fire", "flood", "theft")
    rows = "SELECT cover, sum_insured FROM covers WHERE quote_option = {} ORDER BY cover"
    held = [("fire", 1), ("theft", 2)]
    with _opened(store, wider) as book:
        cancellation = _change_covered(book, bound, "cancellation")
        assert sql(store, rows.format(2)) == held

        values = book.read("A-1", 2).values
        written = book.written(cancellation, values, at=book.now(), actor=ANA)
        assert (
            quote_request(wider, written)["covers"] == book.previous("A-1", 2)["inputs"]["covers"]
        )
        save(book, cancellation, values=values, document=COVERED_PRICE)
        assert sql(store, rows.format(2)) == held

        mta = _change_covered(book, bound, "mta")
        assert sql(store, rows.format(3)) == held
        sheets = book.read("A-1", 3).values
        sheets["covers"].insert(1, {"cover": "flood"})
        saved = save(book, mta, values=sheets, document=COVERED_PRICE)
        assert sql(store, rows.format(3)) == held
        make(book, None, source=Source("A-1", 3, "alternative"), values=sheets)  # type: ignore[arg-type]
        assert sql(store, rows.format(4)) == held
        sheets["covers"][1]["sum_insured"] = "3"
        save(book, saved, values=sheets, document=COVERED_PRICE)
        assert sql(store, rows.format(3)) == [("fire", 1), ("flood", 3), ("theft", 2)]


def test_a_change_at_quote_is_exported_once_it_could_be_actioned(
    book: QuoteBook,
    bound: Any,
) -> None:
    made = change(book, bound)
    with pytest.raises(QuoteNotReadyError, match="Save A-1/2 without errors before exporting it"):
        book.read_to_export("A-1", 2, release=RELEASE)

    ready = save_change(book, made)
    assert book.read_to_export("A-1", 2, release=RELEASE).quote == ready
    book.record_export("A-1", 2, version=ready.version, actor=JO, release=RELEASE)
    with pytest.raises(QuoteNotReadyError, match="A-1/2 was saved on release release-1, not this"):
        book.read_to_export("A-1", 2, release="release-2")

    # Saved again, the History still says which version was sent, and by which release priced.
    saved = save_change(book, ready)
    sent = next(e for e in book.activity("A-1", 2).entries if e.action == "exported")
    assert (sent.version, sent.priced_release) == (ready.version, RELEASE)
    assert saved.version > ready.version
    # An export is no change of the quote: a write's key still answers after one.
    key = op()
    last = save_change(book, saved, operation=key)
    book.record_export("A-1", 2, version=last.version, actor=JO, release=RELEASE)
    assert save_change(book, saved, operation=key).version == last.version

    put_by = book.archive("A-1", 2, version=last.version, actor=ANA)
    with pytest.raises(QuoteLockedError, match="A-1/2 is archived: restore it to export it"):
        book.read_to_export("A-1", 2, release=RELEASE)
    assert put_by.archived


def test_the_content_version_moves_with_what_a_quote_holds_alone(book: QuoteBook) -> None:
    made = make(book, values=policy_values())
    assert made.content_version == 1
    saved = save(book, made, values=policy_values())
    assigned = book.assign("A-1", 1, version=saved.version, actor=ANA, assignee=JO)
    final = book.finalise("A-1", 1, version=assigned.version, actor=ANA, release=RELEASE)
    held = bind(book, final)

    versions = [quote.content_version for quote in (saved, assigned, final, held)]
    assert versions == [saved.version] * 4
    again = save(
        book,
        book.reopen("A-1", 1, version=undo(book, held).version, actor=ANA, reason="More"),
        values=policy_values(),
    )
    assert again.content_version == again.version


def test_a_quote_kept_before_the_content_version_was_is_changed_and_priced(
    book: QuoteBook,
    bound: Any,
    store: Target,
) -> None:
    store.run("UPDATE quote_details SET content_version = NULL")
    old = book.get("A-1", 1)
    assert old.content_version == 0

    made = change(book, old)

    assert (made.source.content_version, made.out_of_date) == (0, None)
    # What it charged is what its own row says, whatever version of it was counted.
    [charged] = book.previous("A-1", 2)["charges"]
    assert (charged["option"], charged["from"]) == (1, POLICY_YEAR["inception_date"])
    assert (charged["premium_charged"], charged["fee_charged"]) == (500.0, 0.0)
    assert action(book, save_change(book, made)).stage == "actioned"


# ── At once ─────────────────────────────────────────────────────────────────


def _two_actions_at_once_leave_one(target: Target) -> None:
    target.make(FORM)
    with _opened(target) as setting:
        version = bind(setting, final_quote(setting))
        ready = [save_change(setting, change(setting, version)) for _ in range(2)]

    first, second = _sent_as_the_first_was_checked(
        target,
        "_refuse_unready",
        lambda app: action(app, ready[0]),
        lambda app: action(app, ready[1]),
    )

    assert first.stage == "actioned"
    assert isinstance(second, QuoteOutOfDateError), second
    assert sql(target, "SELECT quote_option FROM quote_details WHERE stage = 'actioned'") == [(2,)]


def _two_renewals_at_once_are_two_options_of_the_next_term(target: Target) -> None:
    target.make(FORM)
    with _opened(target) as book:
        bind(book, final_quote(book))
    continued = Source("A-1", 1, "renewal", continues=True)

    def renewed(app: QuoteBook) -> Any:
        return make(app, None, source=continued)  # type: ignore[arg-type]

    made = _sent_as_the_first_was_checked(target, "_made_of", renewed, renewed)

    assert [(each.label, each.term) for each in made] == [("A-1/2", 2), ("A-1/3", 2)]


def _an_undo_and_a_restored_renewal_at_once_leave_one_after_the_other(target: Target) -> None:
    target.make(FORM)
    with _opened(target) as setting:
        pairs = []
        for name in ("A-1", "B-1", "C-1", "D-1", "E-1", "F-1"):
            version = bind(setting, final_quote(setting, name))
            done = actioned(setting, version, "cancellation")
            # Renewed under a reference of its own, or under the same one.
            continues = name in ("C-1", "D-1")
            source = Source(name, 2, "renewal", continues=continues)
            made = final_quote(setting, None if continues else f"{name}-R", source)
            put_by = [made]
            if name in ("E-1", "F-1"):
                # Two terms on under the reference of its own.
                later = Source(made.reference, 1, "renewal", continues=True)
                put_by.append(final_quote(setting, None, later))
            for quote in put_by:
                by = {"version": quote.version, "actor": ANA}
                archived = setting.archive(quote.reference, quote.option, **by)
            pairs.append((done, archived))

    def restored(app: QuoteBook, quote: Any) -> Any:
        return app.restore(quote.reference, quote.option, version=quote.version, actor=ANA)

    for done, put_by in pairs[::2]:
        # The Undo first: the renewal then reads it, and is refused.
        undone, refused = _sent_as_the_first_was_checked(
            target,
            "_refuse_undo",
            lambda app, done=done: undo(app, done),
            lambda app, put_by=put_by: restored(app, put_by),
        )
        assert undone.stage == "quote"
        assert isinstance(refused, QuoteLockedError) and "undone since" in str(refused)
    for done, put_by in pairs[1::2]:
        # The renewal first: the Undo then reads it, and is refused.
        back, refused = _sent_as_the_first_was_checked(
            target,
            "_refuse_restore",
            lambda app, put_by=put_by: restored(app, put_by),
            lambda app, done=done: undo(app, done),
        )
        assert not back.archived
        said = f"archive {put_by.label} before undoing {done.label}"
        assert isinstance(refused, QuoteLockedError) and said in str(refused)


def _a_save_and_an_action_at_once_save_nothing_out_of_date(target: Target) -> None:
    """A change priced as another is actioned: saved after it, it would keep a price made from
    what the policy no longer is."""
    target.make(FORM)
    with _opened(target) as setting:
        version = bind(setting, final_quote(setting))
        first, second = (save_change(setting, change(setting, version)) for _ in range(2))

    done, refused = _sent_as_the_first_was_checked(
        target,
        "_refuse_unready",
        lambda app: action(app, first),
        lambda app: save_change(app, second),
    )

    assert done.stage == "actioned"
    assert isinstance(refused, QuoteOutOfDateError), refused


AT_ONCE = [
    _two_actions_at_once_leave_one,
    _two_renewals_at_once_are_two_options_of_the_next_term,
    _an_undo_and_a_restored_renewal_at_once_leave_one_after_the_other,
    _a_save_and_an_action_at_once_save_nothing_out_of_date,
]


@pytest.mark.parametrize("sent", AT_ONCE)
def test_two_writes_at_once_land_one_after_the_other(store: Target, sent: Any) -> None:
    sent(store)


@pytest.mark.parametrize("sent", AT_ONCE)
def test_two_writes_at_once_on_a_locking_sql_server(
    sqlserver_locking: Target,
    sent: Any,
) -> None:
    sent(sqlserver_locking)


# ── The report's list ───────────────────────────────────────────────────────


def test_the_quotes_paged_narrow_to_the_stages_of_a_change(
    book: QuoteBook,
    bound: Any,
) -> None:
    first = actioned(book, bound)
    change(book, first, effective_date="2027-04-01")

    def listed(*stages: Any) -> list[str]:
        return [q.label for q in book.page(stages=stages).quotes]

    assert listed("actioned") == ["A-1/2"] and listed("quote") == ["A-1/3"]
    assert {quote.current_option for quote in book.page().quotes} == {2}


def test_what_was_written_for_a_change_is_what_a_save_of_it_keeps(
    book: QuoteBook,
    bound: Any,
) -> None:
    """What the price route prices is what the save stores: both ask the book."""
    made = change(book, bound, "cancellation")
    at = book.now()
    sent = change_values(cancellation_reason="Unpaid", insured="Another")

    written = book.written(made, sent, at=at, actor=ANA)
    saved = book.save(
        "A-1",
        2,
        operation=op(),
        version=made.version,
        actor=ANA,
        values=sent,
        priced=PricedOutputs(RELEASE, Priced(document())),
        at=at,
    )

    for table in ("quote_details", "transaction_details"):
        kept, priced = saved.values[table][0], written[table][0]
        # A box the sheets show unticked is the false it was written as.
        assert {name: kept.get(name) for name in priced if name != "archived"} == {
            name: value for name, value in priced.items() if name != "archived"
        }
    assert saved.values["policy"] == written["policy"]
    assert saved.quote.kind == "cancellation"


# ── Read with SQL ───────────────────────────────────────────────────────────


def test_the_docs_sql_reads_the_version_in_force_on_a_day_and_what_a_policy_has_cost(
    book: QuoteBook, bound: Any, store: Target
) -> None:
    in_force, cost = documented_sql("Policies and their changes")

    def on(day: str) -> list[tuple[Any, ...]]:
        assert in_force.count("2026-08-08") == 4
        return sorted(sql(store, in_force.replace("2026-08-08", day)))

    mta = action(book, save_change(book, change(book, bound)))
    # One at quote, and a draft of another reference, are no version of any policy.
    save_change(book, change(book, mta))
    save(book, make(book, "B-1"))

    days = [("2026-12-31", []), ("2027-01-01", [1]), ("2027-02-28", [1]), (MIDYEAR, [2])]
    for day, options in [*days, ("2027-12-31", [2]), ("2028-01-01", [])]:
        assert on(day) == [("A-1", option) for option in options], day

    # The page's way for a project whose cover ends as the expiry date starts.
    [(whole, part)] = re.findall(
        r"\*\*Start of the day\*\*[^`]*write `([^`]*)` in place of `([^`]*)`", reading_quotes()
    )
    assert in_force.count(part) == 1
    in_force = in_force.replace(part, whole)
    assert (on("2027-12-30"), on("2027-12-31")) == ([("A-1", 2)], [])

    ended = change(book, mta, "cancellation", effective_date="2027-06-01")
    cancellation = save_change(
        book,
        ended,
        values=change_values(effective_date="2027-06-01", cancellation_reason="Sold the fleet"),
    )
    action(book, cancellation)

    assert (on("2027-05-31"), on("2027-06-01")) == ([("A-1", 2)], [])
    # The premium of a policy that ran for 151 of its 365 days, its MTA changing no price.
    [(reference, term, premium, total)] = sql(store, cost)
    assert (reference, term, premium, total) == (
        "A-1",
        1,
        pytest.approx(round(500.0 * 151 / 365, 2)),
        pytest.approx(round(500.0 * 151 / 365, 2)),
    )


def test_a_save_prepared_before_another_change_is_actioned_cannot_overwrite_it(
    book: QuoteBook, bound: Any
) -> None:
    draft = change(book, bound, "mta")
    prepared = book.prepare_save(
        "A-1", draft.option, values=change_values(), at=book.now(), actor=ANA
    )
    current = actioned(book, bound)
    with pytest.raises(QuoteOutOfDateError):
        book.commit_save(prepared, operation=op(), version=draft.version, priced=None)
    untouched = book.get("A-1", draft.option)
    assert untouched.version == draft.version
    assert untouched.current_option == current.option
