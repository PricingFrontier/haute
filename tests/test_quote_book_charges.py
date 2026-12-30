"""What a quote charges, as the store keeps it (specs/workbench): worked out from its price as it
is saved, whatever a page sent, and counting only while it is what the quote holds, which binding
it needs; and the columns a project adds beside Haute's, kept as any other table's are."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

from haute._quote_store import QuoteBook, QuoteNotReadyError, Source, open_book
from haute._quote_store._history import read_by_date
from haute._workbench_charge import FullTerm
from haute._workbench_form import FormSpec, with_own_tables
from tests._store_servers import Target
from tests._workbench_helpers import documented_sql, entry_rows
from tests.test_quote_book import ANA, RELEASE, bind, make, op, save, sql, store, undo
from tests.test_quote_book_amend import (
    AS_AN_MTA,
    DOCUMENT,
    VALUES,
    amend,
    form_of,
    opened_on,
    sheets,
)
from tests.test_quote_book_changes import action

__all__ = ["store"]


def _charging() -> FormSpec:
    """The amendment tests' form, whose ``transaction_details`` also holds the days laid up,
    typed, and a levy the pipeline prices."""
    spec = form_of().model_dump(mode="json", by_alias=True)
    details = spec["schema"]["tables"][1]
    details["inputs"].append({"name": "laid_up_days", "type": "int", "label": "Days laid up"})
    details["outputs"].append({"name": "levy", "type": "float"})
    return with_own_tables(FormSpec.model_validate(spec))


#: What the pipeline answers, and what a new quote charges of it: the levy is no part of that.
PRICED = {"full_term_premium": 1000.1, "fee": 75.5, "levy": 50.2}
CHARGED = {"premium": 1000.1, "fee": 75.5, "total": 1075.6}
NOTHING = dict.fromkeys(CHARGED)
TYPED = {**VALUES, "transaction_details": [{"laid_up_days": "30", "premium_charged": "1"}]}


@pytest.fixture
def book(store: Target) -> Iterator[QuoteBook]:
    form = _charging()
    store.make(form)
    with opened_on(store, form) as opened:
        yield opened


def _saved(book: QuoteBook, quote: Any, **priced: Any) -> Any:
    document = {**DOCUMENT, "transaction_details": {**PRICED, **priced}}
    return save(book, quote, values=TYPED, document=document)


def _final(book: QuoteBook, quote: Any) -> Any:
    release = {"version": quote.version, "actor": ANA, "release": RELEASE}
    return book.finalise(quote.reference, quote.option, **release)


def _of(store: Target, option: int = 1) -> dict[str, float | None]:
    """What the store's one policy charges on *option*."""
    names = ", ".join(f"{name}_charged" for name in CHARGED)
    [row] = sql(store, f"SELECT {names} FROM transaction_details WHERE quote_option = {option}")
    return dict(zip(CHARGED, row, strict=True))


def _own(store: Target) -> list[tuple[Any, ...]]:
    """What each option the store holds has in the two columns the project adds."""
    return sql(store, "SELECT laid_up_days, levy FROM transaction_details ORDER BY quote_option")


def _without_amounts(store: Target, option: int = 1) -> None:
    """The entry at *option* as one brought into the store with no amounts."""
    names = ", ".join(f"{name}_charged = NULL" for name in CHARGED)
    store.script(f"UPDATE transaction_details SET {names} WHERE quote_option = {option};")


def _saved_by_an_earlier_haute(store: Target) -> None:
    """The one quote's last save as a Haute that keeps no charges leaves it: its rows hold what
    the save before charged, and its history says nothing of any."""
    store.script("UPDATE haute_activity SET charge = NULL WHERE action = 'saved';")


def test_a_new_quote_charges_its_premium_and_its_fee_and_nothing_a_project_adds(
    book: QuoteBook, store: Target
) -> None:
    _saved(book, make(book, values=TYPED))

    assert _of(store) == CHARGED
    # The project's own are kept as any other table's are.
    assert _own(store) == [(30, 50.2)]
    # Read back among the cells of the sheets, as any amount typed there is.
    opened = book.read("A-1", 1)
    [cells] = opened.values["transaction_details"]
    assert (cells["total_charged"], cells["laid_up_days"]) == ("1075.6", "30")
    assert opened.outputs is not None
    assert opened.outputs["transaction_details"][0]["levy"] == 50.2


def _hiding(*names: str) -> FormSpec:
    """:func:`_charging`'s form with these columns of ``transaction_details`` on a component its
    sheets never show."""
    spec = _charging().model_dump(mode="json", by_alias=True)
    nowhere = {"table": "policy", "column": "address", "op": "equals", "values": ["Nowhere"]}
    hidden = {
        **{"id": "w", "name": "w", "type": "collection", "x": 0, "y": 0, "w": 400, "h": 100},
        "fields": [{"table": "transaction_details", "column": name} for name in names],
        "show_when": {"match": "all", "conditions": [nowhere]},
    }
    spec["pages"][0]["sections"][0]["widgets"] = [hidden]
    return with_own_tables(FormSpec.model_validate(spec))


def test_what_haute_keeps_is_charged_whatever_the_sheets_hide_and_what_a_project_adds_is_not(
    store: Target,
) -> None:
    form = _hiding("laid_up_days", "full_term_premium", "premium_charged")
    store.make(form)
    with opened_on(store, form) as book:
        _saved(book, make(book, values=TYPED))

        assert _of(store) == CHARGED
        # Hidden, a column of the project's own is stored empty, as any other table's is.
        assert _own(store) == [(None, 50.2)]
        assert sql(store, "SELECT full_term_premium FROM transaction_details") == [(1000.1,)]


@pytest.mark.parametrize(
    ("column", "charge", "label"),
    [
        ("full_term_premium", "premium", "Full-term premium"),
        ("fee", "fee", "fee"),
    ],
)
def test_an_amount_the_pipeline_leaves_empty_is_never_taken_for_none(
    book: QuoteBook, store: Target, column: str, charge: str, label: str
) -> None:
    quote = _saved(book, make(book, values=TYPED), **{column: None})

    # What can be worked out is; the total waits for the rest.
    assert _of(store) == {**CHARGED, charge: None, "total": None}
    with pytest.raises(QuoteNotReadyError) as refused:
        _final(book, quote)
    assert refused.value.failing == [f"transaction_details.{label} needs a value"]
    # The project's own is asked for only where its Required is ticked.
    assert _final(book, _saved(book, quote, levy=None)).stage == "final"


def test_the_history_keeps_what_each_save_charged(book: QuoteBook, store: Target) -> None:
    quote = _saved(book, _saved(book, make(book, values=TYPED)), full_term_premium=900.0)
    quote = save(book, quote, values=TYPED, priced=False)
    totals = [
        None if entry.charge is None else entry.charge.total
        for entry in book.activity("A-1", 1).entries
    ]
    # Made and saved unpriced last, neither worked out anything.
    assert totals == [None, 1075.6, 975.5, None]


def test_the_working_kept_names_the_haute_that_did_it_whichever_changed_the_quote_since(
    book: QuoteBook, store: Target
) -> None:
    change = _change(book, _bound(book), "cancellation")
    refund = "SELECT charge FROM haute_activity WHERE quote_option = 2 AND charge IS NOT NULL"
    [[kept]] = sql(store, refund)

    with open_book(
        store.url,
        _charging(),
        environment=store.environment,
        haute_version="99.1",
        clock=book.now,
        sign_in=store.sign_in,
    ) as later:
        later.assign("A-1", 2, version=change.version, actor=ANA, assignee="ben")

    assert sql(store, "SELECT haute_version FROM quote_details WHERE quote_option = 2") == [
        ("99.1",)
    ]
    assert sql(store, refund) == [(kept,)]
    held = json.loads(kept)
    assert (held["haute_version"], held["kind"]) == (book.haute_version, "cancellation")


#: What the first release that binds keeps of a new quote, an MTA, a cancellation and an MTA dated
#: before another, as written.
KEPT = json.loads(
    (Path(__file__).parent / "fixtures" / "workbench" / "kept_charges.json").read_text("utf-8")
)


def _keep(store: Target, charge: dict[str, Any]) -> None:
    """The one quote's save holding *charge*, as another release kept it."""
    held = json.dumps(charge).replace("'", "''")
    store.script(f"UPDATE haute_activity SET charge = '{held}' WHERE charge IS NOT NULL;")


def _within(kept: Any, read: Any) -> bool:
    """Whether *read* says all that *kept* does, whatever it says besides."""
    if isinstance(kept, dict):
        return all(name in read and _within(held, read[name]) for name, held in kept.items())
    if isinstance(kept, list):
        return len(kept) == len(read) and all(map(_within, kept, read))
    return bool(kept == read)


@pytest.mark.parametrize("kind", KEPT)
@pytest.mark.repeats_sqlite
def test_a_charge_kept_with_a_save_is_read_by_every_later_release(
    book: QuoteBook, store: Target, kind: str
) -> None:
    """The history is never written again, so what the first release kept is read as it wrote it.
    Whoever gives a charge another field gives it a default for these."""
    _saved(book, make(book, values=TYPED))
    _keep(store, KEPT[kind])

    [_, saved] = book.activity("A-1", 1).entries

    assert saved.charge is not None
    kept = {name: held for name, held in KEPT[kind].items() if name != "notices"}
    assert _within(kept, saved.charge.model_dump(mode="json"))


def test_a_saved_entry_is_told_of_by_the_release_that_opens_it(
    book: QuoteBook, store: Target
) -> None:
    """Its amounts are read as they were kept, and what is said of them is worked out again, so a
    notice taken out since is not said, and one its amounts call for is."""
    _saved(book, make(book, values=TYPED))
    kept = KEPT["mta"]
    assert kept["notices"]
    _keep(store, kept)
    opened = book.read("A-1", 1).charge
    assert opened is not None and opened.notices == []

    [charged] = [held["premium_charged"] for held in kept["term"]]
    dear = {**kept["premium"], "charged": -charged - 1}
    _keep(store, {**kept, "premium": dear, "notices": []})
    opened = book.read("A-1", 1).charge
    assert opened is not None
    assert opened.notices == ["This refunds more premium than was charged."]


def test_what_runs_from_each_date_is_read_whatever_else_a_release_kept_of_the_charge() -> None:
    """A refund goes by it, so it is read by itself."""
    lines = KEPT["mta_dated_before_another"]["by_date"]
    kept = {"by_date": [{**line, "later": 1} for line in lines], "premium": "of a later shape"}

    read = read_by_date(json.dumps(kept), "A-1/3")

    assert read is not None
    assert [(line.option, line.before, line.after, line.charged) for line in read] == [
        (1, None, 12_000.0, 0.0),
        (None, 12_000.0, 13_200.0, 601.64),
        (2, 14_520.0, 18_150.0, 132.0),
    ]


def test_a_charge_is_read_for_what_this_release_knows_and_one_it_cannot_read_is_logged(
    book: QuoteBook, store: Target
) -> None:
    _saved(book, make(book, values=TYPED))
    kept = KEPT["mta"]
    _keep(store, {**kept, "later": 1, "premium": {**kept["premium"], "later": {"day": 1}}})
    read = book.activity("A-1", 1).entries[-1].charge
    assert read is not None
    assert (read.total, read.premium.worked_out) == (kept["total"], -528.0)
    assert book.read("A-1", 1).charge == read

    _keep(store, {"later": 1})
    with capture_logs() as logs:
        assert book.activity("A-1", 1).entries[-1].charge is None
    assert [(log["event"], log["quote"], log["log_level"]) for log in logs] == [
        ("quote_charge_unreadable", "A-1/1", "warning")
    ]


def test_a_save_without_a_price_leaves_nothing_charged(book: QuoteBook, store: Target) -> None:
    quote = _saved(book, make(book, values=TYPED))
    assert _of(store) == CHARGED

    save(book, quote, values=TYPED, priced=False)

    assert _of(store) == NOTHING
    assert _own(store) == [(30, None)]


def test_an_amendment_changes_what_a_project_adds_and_no_amount_haute_keeps(
    book: QuoteBook, store: Target
) -> None:
    quote = bind(book, _final(book, _saved(book, make(book, values=TYPED))))
    sheet = sheets(book, quote)
    # What a page sends of what nobody types there is not read.
    sheet["transaction_details"][0].update(laid_up_days="45", premium_charged="9", fee="9")

    amend(book, quote, sheet)

    assert _of(store) == CHARGED
    # What the pipeline priced is as it was.
    assert _own(store) == [(45, 50.2)]
    [change] = book.activity("A-1", 1).entries[-1].changes
    assert (change["table"], change["column"]) == ("transaction_details", "laid_up_days")


@pytest.mark.parametrize("lost", [_without_amounts, _saved_by_an_earlier_haute])
def test_a_final_quote_is_not_bound_without_the_amounts_of_its_last_save(
    book: QuoteBook, store: Target, lost: Callable[[Target], None]
) -> None:
    """Every refund of the policy is worked out from what its bound quote charged."""
    final = _final(book, _saved(book, make(book, values=TYPED)))
    lost(store)

    from haute._quote_store._actions import blocked_actions

    for entry in (book.get("A-1", 1), book.policy("A-1").entries[0]):
        reasons = blocked_actions(entry, _charging(), RELEASE, book.now())
        assert "amounts" in reasons["bind"]
    refused = "A-1/1 holds no amounts from its last save: reopen it, then save it and mark it final"
    with pytest.raises(QuoteNotReadyError, match=refused):
        bind(book, final)

    draft = book.reopen("A-1", 1, version=final.version, actor=ANA, reason="Amounts")
    assert bind(book, _final(book, _saved(book, draft))).stage == "bound"
    assert _of(store) == CHARGED


@pytest.mark.parametrize(
    ("relation", "reference", "laid_up"),
    [("alternative", None, 30), ("duplicate", "B-1", 30), ("renewal", "B-1", None)],
)
def test_a_copy_of_a_quote_holds_none_of_its_charges_and_a_renewal_nothing_of_its_entry(
    book: QuoteBook, store: Target, relation: Any, reference: str | None, laid_up: int | None
) -> None:
    _saved(book, make(book, values=TYPED))
    held = book.read("A-1", 1).values
    source = Source("A-1", 1, relation)

    made = book.create(
        operation=op(), actor=ANA, at=book.now(), reference=reference, source=source, values=held
    ).quote

    query = "SELECT laid_up_days, levy, premium_charged, total_charged FROM transaction_details"
    where = f"quote_reference = '{made.reference}' AND quote_option = {made.option}"
    assert sql(store, f"{query} WHERE {where}") == [(laid_up, None, None, None)]


# ── What a change charges ───────────────────────────────────────────────────

#: A policy of 2027, changed on 1 March with 306 of its 365 days left.
BY_THE_DAY = 306 / 365


def _bound(book: QuoteBook) -> Any:
    return bind(book, _final(book, _saved(book, make(book, values=TYPED))))


def _change(book: QuoteBook, version: Any, relation: Any = "mta", **typed: Any) -> Any:
    """A change of *version* made as its window makes it, on 1 March, with *typed* of its
    ``transaction_details``."""
    source = Source(version.reference, version.option, relation, version.content_version)
    return make(book, None, source=source, values=_sheets(typed))  # type: ignore[arg-type]


def _sheets(typed: Any, **details: Any) -> dict[str, Any]:
    """The sheets of a change with *typed* in its ``transaction_details``, those of either
    kind."""
    held = {**AS_AN_MTA, "cancellation_reason": "Sold", **details}
    return {**VALUES, **entry_rows(held, **typed)}


def _price(book: QuoteBook, quote: Any, old: Any = 1000.1, **priced: Any) -> Any:
    """The MTA *quote* saved at :data:`PRICED` with *priced* over it, the details it changes
    pricing at a premium of *old*, or not for the reason it gives; and with *typed* in its
    ``transaction_details``."""
    typed = priced.pop("typed", {})
    details = priced.pop("details", {})
    document = {**DOCUMENT, "transaction_details": {**PRICED, **priced}}
    before = FullTerm(failed=old) if isinstance(old, str) else FullTerm(old)
    return save(book, quote, values=_sheets(typed, **details), document=document, old=before)


def test_an_mta_charges_the_difference_for_the_days_left_and_a_cancellation_what_is_unused(
    book: QuoteBook, store: Target
) -> None:
    bound = _bound(book)
    quote = _change(book, bound)
    assert _of(store, 2) == {**NOTHING}

    mta = action(book, _price(book, quote, full_term_premium=1400.1, typed={"fee": "25"}))

    premium = round(400 * BY_THE_DAY, 2)
    charged = {"premium": premium, "fee": 25.0, "total": pytest.approx(premium + 25)}
    assert _of(store, 2) == charged
    opened = book.read("A-1", 2)
    assert opened.charge is not None
    assert (opened.charge.days, opened.charge.days_left, opened.charge.rates_basis) == (
        365,
        306,
        "Inception",
    )
    assert opened.charge.total == pytest.approx(premium + 25)

    # The cancellation gives both premiums back for the days left, and neither's fees.
    ended = _change(book, mta, "cancellation", fee="50")
    back = -round(1000.1 * BY_THE_DAY + premium, 2)
    assert _of(store, 3) == {"premium": back, "fee": 50.0, "total": pytest.approx(back + 50)}
    with_fees = _sheets({"fee": "50", "refund_fees": True})
    ended = save(book, ended, values=with_fees, priced=False)
    # With them, all the fees charged, beside its own.
    fee = 50.0 - 75.5 - 25.0
    assert sql(store, "SELECT fee FROM transaction_details WHERE quote_option = 3") == [(50.0,)]
    assert _of(store, 3) == {"premium": back, "fee": fee, "total": pytest.approx(back + fee)}
    # Nothing prices a cancellation, so no release is asked of it.
    assert ended.priced_release is None
    assert action(book, ended).stage == "actioned"
    assert (_of(store, 1), _of(store, 2)) == (CHARGED, charged)


def test_a_policy_cancelled_from_inception_costs_nothing_or_the_fees_it_keeps(
    book: QuoteBook, store: Target
) -> None:
    """After an MTA too, which costs nothing then."""
    quote = _change(book, _bound(book))
    mta = action(book, _price(book, quote, full_term_premium=1400.1, typed={"fee": "25"}))
    held = _of(store, 2)

    def cancelled(**details: Any) -> Any:
        source = Source("A-1", 2, "cancellation", mta.content_version)
        return make(book, None, source=source, values=_sheets({}, **details))  # type: ignore[arg-type]

    ended = cancelled(cancelled_from_inception=True, effective_date="2027-10-01")
    assert ended.details["effective_date"] == "2027-01-01"

    def cost() -> float | None:
        return sum(_of(store, option)["total"] or 0 for option in (1, 2, 3))

    # The new quote's fee and the MTA's are kept.
    assert cost() == pytest.approx(75.5 + 25)
    refunding = _sheets({"refund_fees": True}, cancelled_from_inception=True, effective_date="")
    ended = save(book, ended, values=refunding, priced=False)
    assert cost() == pytest.approx(0)

    ended = action(book, ended)
    assert ended.stage == "actioned"
    undone = book.undo("A-1", 3, operation=op(), actor=ANA, version=ended.version, reason="Mistake")
    assert (undone.stage, book.get("A-1", 2).current_option) == ("quote", 2)
    assert _of(store, 2) == held

    # Unticked, it is any cancellation, and dated the same day it refunds the same.
    refunding = _sheets({"refund_fees": True}, effective_date="2027-01-01")
    action(book, save(book, undone, values=refunding, priced=False))
    assert cost() == pytest.approx(0)


def test_an_mta_whose_old_details_cannot_be_priced_is_actioned_on_what_is_typed(
    book: QuoteBook, store: Target
) -> None:
    gone = "the rates of 2027 are gone"
    quote = _price(book, _change(book, _bound(book)), old=gone)

    assert _of(store, 2) == {"premium": None, "fee": 0.0, "total": None}
    kept = book.read("A-1", 2).charge
    assert kept is not None and kept.premium.why == gone
    with pytest.raises(QuoteNotReadyError) as refused:
        action(book, quote)
    assert refused.value.failing == ["its premium could not be worked out: type what it charges"]

    typed = {"premium_override": "10"}
    quote = _price(book, quote, old=gone, typed=typed)
    with pytest.raises(QuoteNotReadyError, match="override_reason needs a value"):
        action(book, quote)
    quote = _price(book, quote, old=gone, typed={**typed, "override_reason": "Agreed"})
    assert _of(store, 2) == {"premium": 10.0, "fee": 0.0, "total": 10.0}
    assert action(book, quote).stage == "actioned"


def test_an_mta_the_pipeline_does_not_price_is_not_actioned_on_a_typed_charge(
    book: QuoteBook,
) -> None:
    """Nor told to type one, which would not let it be actioned."""
    quote = _change(book, _bound(book))

    for typed in ({}, {"premium_override": "10", "override_reason": "Agreed"}):
        quote = _price(book, quote, full_term_premium=None, typed=typed)
        with pytest.raises(QuoteNotReadyError) as refused:
            action(book, quote)
        assert refused.value.failing == ["transaction_details.Full-term premium needs a value"]


def _fees(store: Target) -> list[tuple[Any, ...]]:
    """The fee of each option the store holds, and what it charges of it."""
    return sql(store, "SELECT fee, fee_charged FROM transaction_details ORDER BY quote_option")


def test_the_fee_is_the_pipelines_on_a_new_quote_and_typed_on_every_other_entry(
    book: QuoteBook, store: Target
) -> None:
    made = make(book, values={**VALUES, "transaction_details": [{"fee": "9"}]})
    # Nobody types it there, whatever a page sends, and nothing is charged until it is priced.
    assert _fees(store) == [(None, None)]
    quote = _saved(book, made, fee=100.0)
    assert _fees(store) == [(100.0, 100.0)]
    # What the pipeline filled is among the quote's prices, and no cell of its sheets.
    opened = book.read("A-1", 1)
    assert opened.outputs is not None
    assert opened.outputs["transaction_details"][0]["fee"] == 100.0
    assert "fee" not in opened.values["transaction_details"][0]

    # The pipeline answers its fee of 100 for the MTA too.
    mta = _change(book, bind(book, _final(book, quote)))
    mta = action(book, _price(book, mta, fee=100.0, typed={"fee": "25"}))
    assert _fees(store)[1] == (25.0, 25.0)
    opened = book.read("A-1", 2)
    assert opened.outputs is not None
    assert "fee" not in opened.outputs["transaction_details"][0]
    assert opened.values["transaction_details"][0]["fee"] == "25"

    # A cancellation charges its own beside giving those back, and below 0 is a refund of a part.
    ended = _change(book, mta, "cancellation", fee="50", refund_fees=True)
    assert _fees(store)[2] == (50.0, -75.0)
    save(book, ended, values=_sheets({"fee": "-30"}), priced=False)
    assert _fees(store) == [(100.0, 100.0), (25.0, 25.0), (-30.0, -30.0)]


def test_an_amendment_leaves_the_fee_the_pipeline_filled(book: QuoteBook, store: Target) -> None:
    bound = bind(book, _final(book, _saved(book, make(book, values=TYPED), fee=100.0)))
    sheet = sheets(book, bound)
    sheet["policy"][0]["address"] = "2 Low Rd"
    amend(book, bound, sheet)
    assert _fees(store) == [(100.0, 100.0)]


def test_a_change_starts_with_its_own_charges_and_an_alternative_of_it_with_what_is_typed(
    store: Target,
) -> None:
    form = _charging()
    inputs = {column.name: column for column in form.data_schema.tables[1].inputs}
    inputs["fee"].default_value, inputs["fee"].cancellation_default = "35", "50"
    inputs["laid_up_days"].default_value = "7"
    store.make(form)
    with opened_on(store, form) as book:
        bound = _bound(book)
        held = "SELECT fee, laid_up_days, premium_override FROM transaction_details"
        # What a window sends of the policy's entry is none of its own, its days laid up neither.
        over = {"laid_up_days": "30", "premium_override": "1", "override_reason": "Agreed"}
        source = Source("A-1", 1, "mta", bound.content_version)
        values = {**VALUES, **entry_rows({"effective_date": "2027-03-01"}, **over)}
        first = make(book, None, source=source, values=values)  # type: ignore[arg-type]
        rates = "SELECT rates_basis, rating_date FROM transaction_details WHERE quote_option ="
        assert sql(store, f"{held} WHERE quote_option = 2") == [(35.0, 7, None)]
        [(basis, day)] = sql(store, f"{rates} 2")
        assert (basis, str(day)) == ("Effective date", "2027-03-01")

        typed = {"fee": "20", "premium_override": "1", "override_reason": "Agreed"}
        later = {"rates_basis": "Inception"}
        _price(book, first, typed=typed, details=later)
        sheets_held = book.read("A-1", 2).values
        source = Source("A-1", 2, "alternative")
        second = make(book, None, source=source, values=sheets_held)  # type: ignore[arg-type]

        assert sql(store, f"{held} WHERE quote_option = 3") == [(20.0, None, None)]
        reason = "SELECT override_reason FROM transaction_details WHERE quote_option = 3"
        assert sql(store, reason) == [(None,)]
        [(basis, day)] = sql(store, f"{rates} {second.option}")
        assert (basis, str(day)) == ("Inception", "2027-01-01")

        # A cancellation starts with its own fee, which its window can say otherwise.
        for option, sent, own in ((4, {}, 50.0), (5, {"fee": "0", "laid_up_days": "9"}, 0.0)):
            assert _change(book, bound, "cancellation", **sent).option == option
            assert sql(store, f"{held} WHERE quote_option = {option}") == [(own, 7, None)]


def test_an_mta_and_a_cancellation_each_hold_their_own_of_what_a_project_adds(
    book: QuoteBook, store: Target
) -> None:
    quote = _change(book, _bound(book), laid_up_days="30")
    assert _own(store) == [(30, 50.2), (None, None)]
    mta = action(book, _price(book, quote, levy=61.0, typed={"laid_up_days": "60"}))
    assert _own(store) == [(30, 50.2), (60, 61.0)]
    # It is the entry's, so it is no change of the policy.
    opened = book.read("A-1", 2).charge
    assert opened is not None
    assert "laid_up_days" not in [each.column for each in opened.changed]

    ended = _change(book, mta, "cancellation")
    assert _own(store)[2] == (None, None)
    ended = save(book, ended, values=_sheets({"laid_up_days": "90"}), priced=False)

    # Nothing prices it, so what the pipeline would answer is empty.
    assert _own(store)[2] == (90, None)
    assert action(book, ended).stage == "actioned"


def test_a_policy_with_no_amounts_takes_an_mta_and_a_typed_refund(
    book: QuoteBook, store: Target
) -> None:
    """As one brought into the store with SQL, with no more than what it covers."""
    bound = _bound(book)
    _without_amounts(store)

    mta = action(book, _price(book, _change(book, bound), full_term_premium=1100.1))
    assert _of(store, 2)["premium"] == round(100 * BY_THE_DAY, 2)

    ended = _change(book, mta, "cancellation")
    opened = book.read("A-1", 3).charge
    assert opened is not None and opened.total is None
    assert opened.premium.why == "A-1/1 holds no amounts"
    with pytest.raises(QuoteNotReadyError, match="its premium could not be worked out"):
        action(book, ended)
    # Typed, with a reason, it is actioned; and as it was once that is undone.
    typed = {"premium_override": "-800", "override_reason": "Agreed"}
    done = action(book, save(book, ended, values=_sheets(typed), priced=False))
    assert _of(store, 3)["total"] == -800.0
    ended = undo(book, done)

    # Filled in with SQL, its refund is worked out.
    store.script(
        "UPDATE transaction_details SET premium_charged = 1000.1, fee_charged = 0, "
        "total_charged = 1000.1 WHERE quote_option = 1;"
    )
    assert book.read("A-1", 1).values["transaction_details"][0]["premium_charged"] == "1000.1"
    ended = save(book, book.get("A-1", 3), values=_sheets({}), priced=False)
    assert _of(store, 3)["premium"] == -round(1100.1 * BY_THE_DAY, 2)
    assert action(book, ended).stage == "actioned"


def test_the_docs_sql_reads_what_each_entry_charged(book: QuoteBook, store: Target) -> None:
    charged, _, _ = documented_sql("What each entry charged")
    bind(book, _final(book, _saved(book, make(book, values=TYPED))))
    # A draft is no charge.
    _saved(book, make(book, "B-1", values=TYPED))
    [(inception,)] = sql(
        store, "SELECT inception_date FROM quote_details WHERE quote_reference = 'A-1'"
    )
    charged = charged.replace("2026-", f"{str(inception)[:4]}-")

    [(day, _, premium, total)] = sql(store, charged)
    assert (str(day)[:10], premium, total) == (str(inception)[:10], 1000.1, 1075.6)


def test_the_docs_sql_counts_the_quotes_now_on_offer_alone(book: QuoteBook, store: Target) -> None:
    _, on_offer = documented_sql("Example queries")
    for of_the_page, of_the_form in {
        "vessels AS v": "items AS v",
        "v.vessel_type": "v.described",
        "v.vessel_premium": "v.item_premium",
    }.items():
        assert of_the_page in on_offer
        on_offer = on_offer.replace(of_the_page, of_the_form)

    def final(reference: str | None, source: Source | None = None, **details: Any) -> Any:
        values = {**TYPED, "quote_details": [{**TYPED["quote_details"][0], **details}]}
        made = make(book, reference, source=source, values=values)  # type: ignore[arg-type]
        document = {**DOCUMENT, "transaction_details": PRICED}
        return _final(book, save(book, made, values=values, document=document))

    def counted() -> list[tuple[Any, ...]]:
        return sorted((row[0], row[1], row[2]) for row in sql(store, on_offer))

    # A draft is no offer, and one offer holds a crane and a truck.
    _saved(book, make(book, "D-1", values=TYPED))
    final("K-1")
    assert counted() == [("Crane", 1, 200.0), ("Truck", 1, 312.4)]

    # One archived keeps its stage.
    archived = final("L-1")
    book.archive("L-1", 1, version=archived.version, actor=ANA)
    assert counted() == [("Crane", 1, 200.0), ("Truck", 1, 312.4)]

    # Two options of one reference are both offers, until one of them is bound.
    first = final("B-1")
    second = final(None, Source("B-1", first.option, "alternative"))
    assert counted() == [("Crane", 3, 600.0), ("Truck", 3, pytest.approx(937.2))]
    bind(book, second)
    assert counted() == [("Crane", 1, 200.0), ("Truck", 1, 312.4)]

    # The policy's renewal, in its next term, is on offer beside it.
    renewal = Source("B-1", second.option, "renewal", continues=True)
    final(None, renewal, inception_date="2028-01-01", expiry_date="2028-12-31")
    assert counted() == [("Crane", 2, 400.0), ("Truck", 2, 624.8)]


def test_the_docs_sql_reads_what_was_booked_by_whom_and_what_was_taken_back(
    book: QuoteBook, store: Target
) -> None:
    [by_broker, _] = documented_sql("Example queries")
    _, made, ledger = documented_sql("What each entry charged", store.backend)
    quote = _bound(book)
    # Taken back, and bound again at another price by someone else.
    quote = book.reopen("A-1", 1, version=undo(book, quote).version, actor=ANA, reason="Price")
    quote = _final(book, _saved(book, quote, full_term_premium=900.1))
    quote = bind(book, quote, by="jo@example.com")
    mta = action(book, _price(book, _change(book, quote), old=900.1, full_term_premium=1000.1))
    added = round(100 * BY_THE_DAY, 2)
    # An offer is no charge.
    _saved(book, make(book, "B-1", values=TYPED))

    entries = [(row[1], row[3], row[4], row[5]) for row in sql(store, made)]
    assert entries == [("jo@example.com", 1, "quote", 900.1), (ANA, 2, "mta", added)]
    assert [(row[4], row[5]) for row in sql(store, ledger)] == [
        ("bound", 1075.6),
        ("undone", -1075.6),
        ("bound", 975.6),
        ("actioned", pytest.approx(_of(store, mta.option)["total"])),
    ]
    assert [row[1] for row in sql(store, by_broker)] == [pytest.approx(900.1 + added)]


def test_what_a_change_is_worked_out_from_ends_at_the_version_it_changes(
    book: QuoteBook,
) -> None:
    """Priced again once actioned, as the impact report prices it, a cancellation is not given its
    own refund, nor an MTA what was charged after it."""
    mta = _price(book, _change(book, _bound(book)), full_term_premium=1400.1)
    before_mta = book.previous("A-1", 2)
    mta = action(book, mta)
    source = Source("A-1", 2, "cancellation", mta.content_version)
    later = _sheets({"refund_fees": True}, effective_date="2027-06-01")
    ended = make(book, None, source=source, values=later)  # type: ignore[arg-type]
    before_ended = book.previous("A-1", 3)
    assert [entry["option"] for entry in before_mta["charges"]] == [1]
    assert [entry["option"] for entry in before_ended["charges"]] == [1, 2]

    action(book, ended)

    assert book.previous("A-1", 2) == before_mta
    assert book.previous("A-1", 3) == before_ended
