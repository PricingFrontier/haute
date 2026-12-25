"""What a quote charges, as the store keeps it (specs/workbench): worked out from its price as it
is saved, whatever a page sent, and counting only while it is what the quote holds, which binding
it needs; and the columns a project adds beside Haute's, kept as any other table's are."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

from haute._quote_store import QuoteBook, QuoteNotReadyError, QuoteStoreError, Source
from haute._workbench_charge import OldPremium
from haute._workbench_form import FormSpec, with_own_tables
from tests._store_servers import Target
from tests._workbench_helpers import entry_rows
from tests.test_quote_book import ANA, RELEASE, bind, make, op, save, sql, store, undo
from tests.test_quote_book_changes import action
from tests.test_quote_book_endorse import (
    AS_AN_MTA,
    DOCUMENT,
    VALUES,
    endorse,
    form_of,
    opened_on,
    sheets,
)

__all__ = ["store"]


def _charging() -> FormSpec:
    """The endorsement tests' form, whose ``transaction_details`` also holds the days laid up,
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


def _counts(store: Target) -> tuple[Any, ...]:
    """The version its amounts are of, and the version of what it holds."""
    [row] = sql(store, "SELECT charge_version, content_version FROM quote_details")
    return tuple(row)


def _saved_by_an_earlier_haute(store: Target) -> None:
    """The one quote saved again by a Haute without its amounts, which leaves them as they are."""
    store.script(
        "UPDATE quote_details SET quote_version = quote_version + 1, "
        "content_version = quote_version + 1;"
    )


def test_a_new_quote_charges_its_premium_and_its_fee_and_nothing_a_project_adds(
    book: QuoteBook, store: Target
) -> None:
    quote = _saved(book, make(book, values=TYPED))

    assert _of(store) == CHARGED
    assert (_counts(store), quote.amounts_held) == ((2, 2), True)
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
        assert _saved(book, make(book, values=TYPED)).amounts_held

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

    # What can be worked out is; the total, and whether the amounts count, wait for the rest.
    assert _of(store) == {**CHARGED, charge: None, "total": None}
    assert (_counts(store), quote.amounts_held) == ((None, 2), False)
    with pytest.raises(QuoteNotReadyError) as refused:
        _final(book, quote)
    assert refused.value.failing == [f"transaction_details.{label} needs a value"]
    # The project's own is asked for only where its Required is ticked.
    assert _final(book, _saved(book, quote, levy=None)).amounts_held


def test_the_history_keeps_what_each_save_charged(book: QuoteBook, store: Target) -> None:
    quote = _saved(book, _saved(book, make(book, values=TYPED)), full_term_premium=900.0)
    quote = save(book, quote, values=TYPED, priced=False)
    totals = [
        None if entry.charge is None else entry.charge.total
        for entry in book.activity("A-1", 1).entries
    ]
    # Made and saved unpriced last, neither worked out anything.
    assert totals == [None, 1075.6, 975.5, None]


#: What the first release that binds keeps of a new quote, an MTA and a cancellation, as written.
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
def test_a_charge_kept_with_a_save_is_read_by_every_later_release(
    book: QuoteBook, store: Target, kind: str
) -> None:
    """The history is never written again, so what the first release kept is read as it wrote it.
    Whoever gives a charge another field gives it a default for these."""
    _saved(book, make(book, values=TYPED))
    _keep(store, KEPT[kind])

    [_, saved] = book.activity("A-1", 1).entries

    assert saved.charge is not None
    assert _within(KEPT[kind], saved.charge.model_dump(mode="json"))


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
    assert quote.amounts_held

    unpriced = save(book, quote, values=TYPED, priced=False)

    assert (_of(store), unpriced.amounts_held) == (NOTHING, False)
    assert _counts(store) == (None, 3)
    assert _own(store) == [(30, None)]


def test_an_amendment_changes_what_a_project_adds_and_no_amount_haute_keeps(
    book: QuoteBook, store: Target
) -> None:
    quote = bind(book, _final(book, _saved(book, make(book, values=TYPED))))
    sheet = sheets(book, quote)
    # What a page sends as worked out is not read.
    sheet["transaction_details"][0].update(laid_up_days="45", premium_charged="9")

    after = endorse(book, quote, sheet).quote

    assert (_of(store), after.amounts_held) == (CHARGED, True)
    assert _counts(store) == (after.version, after.version)
    # What the pipeline priced is as it was.
    assert _own(store) == [(45, 50.2)]
    [change] = book.activity("A-1", 1).entries[-1].changes
    assert (change["table"], change["column"]) == ("transaction_details", "laid_up_days")


def test_amounts_a_haute_without_them_left_behind_count_for_nothing(
    book: QuoteBook, store: Target
) -> None:
    final = _final(book, _saved(book, make(book, values=TYPED)))
    _saved_by_an_earlier_haute(store)
    final = book.get("A-1", 1)
    assert (final.stage, final.amounts_held) == ("final", False)

    with pytest.raises(QuoteNotReadyError, match="A-1/1 holds no amounts: amend it, then save"):
        bind(book, final)

    # Bound by that Haute all the same, an amendment made by this one leaves them so.
    store.script("UPDATE quote_details SET stage = 'bound';")
    bound = book.get("A-1", 1)
    sheet = sheets(book, bound)
    sheet["policy"][0]["address"] = "2 Low Rd"
    amended = endorse(book, bound, sheet).quote
    assert not amended.amounts_held
    assert _counts(store)[0] == 2
    # Undone, amended, saved and marked final again, it is bound.
    draft = book.amend(
        "A-1",
        1,
        version=undo(book, amended).version,
        actor=ANA,
        reason="Amounts",
    )
    assert bind(book, _final(book, _saved(book, draft))).amounts_held


def test_what_changes_no_contents_leaves_the_amounts_counting(book: QuoteBook) -> None:
    quote = _saved(book, make(book, values=TYPED))

    archived = book.archive("A-1", 1, version=quote.version, actor=ANA)
    restored = book.restore("A-1", 1, version=archived.version, actor=ANA)

    assert restored.version > quote.version
    assert restored.amounts_held


@pytest.mark.parametrize(
    ("relation", "reference"), [("alternative", None), ("duplicate", "B-1"), ("renewal", "B-1")]
)
def test_a_copy_of_a_quote_holds_none_of_its_charges(
    book: QuoteBook, store: Target, relation: Any, reference: str | None
) -> None:
    _saved(book, make(book, values=TYPED))
    held = book.read("A-1", 1).values
    source = Source("A-1", 1, relation)

    made = book.create(
        operation=op(), actor=ANA, at=book.now(), reference=reference, source=source, values=held
    ).quote

    query = "SELECT laid_up_days, levy, premium_charged, total_charged FROM transaction_details"
    where = f"quote_reference = '{made.reference}' AND quote_option = {made.option}"
    assert sql(store, f"{query} WHERE {where}") == [(30, None, None, None)]
    assert not made.amounts_held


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
    before = OldPremium(failed=old) if isinstance(old, str) else OldPremium(old)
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
    assert ended.priced_release is None and ended.amounts_held
    assert action(book, ended).stage == "actioned"
    assert (_of(store, 1), _of(store, 2)) == (CHARGED, charged)


def test_a_policy_cancelled_from_inception_costs_nothing_or_the_fees_it_keeps(
    book: QuoteBook, store: Target
) -> None:
    """After an MTA, which no other change goes back before, and an amendment of it."""
    quote = _change(book, _bound(book))
    mta = action(book, _price(book, quote, full_term_premium=1400.1, typed={"fee": "25"}))
    sheet = sheets(book, mta)
    sheet["policy"][0]["address"] = "2 Low Rd"
    amended = endorse(book, mta, sheet).quote
    held = _of(store, 2)

    def cancelled(**details: Any) -> Any:
        source = Source("A-1", 2, "cancellation", amended.content_version)
        return make(book, None, source=source, values=_sheets({}, **details))  # type: ignore[arg-type]

    # The same day typed is refused, as is any before the MTA.
    for day in ("2027-01-01", "2027-02-28"):
        with pytest.raises(QuoteNotReadyError, match="must be from 1 March 2027"):
            cancelled(effective_date=day)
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
    assert (ended.stage, ended.earliest) == ("actioned", "2027-01-01")
    undone = book.undo("A-1", 3, operation=op(), actor=ANA, version=ended.version, reason="Mistake")
    stands = book.get("A-1", 2)
    assert (undone.stage, stands.current_option, stands.earliest) == ("quote", 2, "2027-03-01")
    assert (_of(store, 2), stands.amounts_held) == (held, True)

    # Unticked, it is any cancellation, dated after what was made before it.
    with pytest.raises(QuoteNotReadyError, match="must be from 1 March 2027"):
        dated = save(book, undone, values=_sheets({}, effective_date="2027-01-01"), priced=False)
        action(book, dated)


def test_an_mta_whose_old_details_cannot_be_priced_is_actioned_on_what_is_typed(
    book: QuoteBook, store: Target
) -> None:
    gone = "the rates of 2027 are gone"
    quote = _price(book, _change(book, _bound(book)), old=gone)

    assert _of(store, 2) == {"premium": None, "fee": 0.0, "total": None}
    assert not quote.amounts_held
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
    quote = _change(book, _bound(book))
    typed = {"premium_override": "10", "override_reason": "Agreed"}

    quote = _price(book, quote, full_term_premium=None, typed=typed)

    assert quote.amounts_held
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
    endorse(book, bound, sheet)
    assert _fees(store) == [(100.0, 100.0)]


def test_a_change_starts_with_its_own_charges_and_an_alternative_of_it_with_what_is_typed(
    store: Target,
) -> None:
    form = _charging()
    fee = next(column for column in form.data_schema.tables[1].inputs if column.name == "fee")
    fee.default_value, fee.cancellation_default = "35", "50"
    store.make(form)
    with opened_on(store, form) as book:
        bound = _bound(book)
        held = "SELECT fee, laid_up_days, premium_override FROM transaction_details"
        # What its window sends of the policy's charges is none of its own; the days laid up are.
        over = {"laid_up_days": "30", "premium_override": "1", "override_reason": "Agreed"}
        source = Source("A-1", 1, "mta", bound.content_version)
        values = {**VALUES, **entry_rows({"effective_date": "2027-03-01"}, **over)}
        first = make(book, None, source=source, values=values)  # type: ignore[arg-type]
        rates = "SELECT rates_basis, rating_date FROM transaction_details WHERE quote_option ="
        assert sql(store, f"{held} WHERE quote_option = 2") == [(35.0, 30, None)]
        [(basis, day)] = sql(store, f"{rates} 2")
        assert (basis, str(day)) == ("Inception", "2027-01-01")

        typed = {"fee": "20", "premium_override": "1", "override_reason": "Agreed"}
        later = {"rates_basis": "Effective date"}
        _price(book, first, typed=typed, details=later)
        sheets_held = book.read("A-1", 2).values
        source = Source("A-1", 2, "alternative")
        second = make(book, None, source=source, values=sheets_held)  # type: ignore[arg-type]

        assert sql(store, f"{held} WHERE quote_option = 3") == [(20.0, None, None)]
        reason = "SELECT override_reason FROM transaction_details WHERE quote_option = 3"
        assert sql(store, reason) == [(None,)]
        [(basis, day)] = sql(store, f"{rates} {second.option}")
        assert (basis, str(day)) == ("Effective date", "2027-03-01")

        # A cancellation starts with its own fee, which its window can say otherwise, and holds
        # its version's days laid up whatever is sent.
        for option, sent, own in ((4, {}, 50.0), (5, {"fee": "0", "laid_up_days": "9"}, 0.0)):
            assert _change(book, bound, "cancellation", **sent).option == option
            assert sql(store, f"{held} WHERE quote_option = {option}") == [(own, 30, None)]


def test_an_mta_can_change_what_a_project_adds_and_a_cancellation_holds_it_as_it_is(
    book: QuoteBook, store: Target
) -> None:
    quote = _change(book, _bound(book), laid_up_days="30")
    mta = action(book, _price(book, quote, levy=61.0, typed={"laid_up_days": "60"}))
    assert _own(store) == [(30, 50.2), (60, 61.0)]
    opened = book.read("A-1", 2).charge
    assert opened is not None
    [changed] = [each for each in opened.changed if each.column == "laid_up_days"]
    assert (changed.table, changed.before, changed.after) == ("transaction_details", 30, 60)

    ended = _change(book, mta, "cancellation", laid_up_days="90")
    assert _own(store)[2] == (60, None)
    ended = save(book, ended, values=_sheets({"laid_up_days": "90"}), priced=False)

    # Nothing prices it, so what the pipeline would answer is empty.
    assert _own(store)[2] == (60, None)
    assert action(book, ended).stage == "actioned"


def test_a_quote_whose_amounts_do_not_count_opens_without_them(
    book: QuoteBook, store: Target
) -> None:
    """As one an earlier Haute saved since, which left them as they were: they stay in its row."""
    _bound(book)
    [amounts] = book.read("A-1", 1).values["transaction_details"]
    charged = {"premium_charged", "fee_charged", "total_charged"}
    assert amounts.keys() >= charged

    store.run("UPDATE quote_details SET charge_version = content_version - 1")

    [left] = book.read("A-1", 1).values.get("transaction_details", [{}])
    assert left == {name: held for name, held in amounts.items() if name not in charged}
    assert _of(store, 1)["premium"] is not None


def test_a_policy_bound_before_its_amounts_were_kept_takes_an_mta_and_a_typed_refund(
    book: QuoteBook, store: Target
) -> None:
    bound = _bound(book)
    names = ", ".join(f"{name}_charged = NULL" for name in CHARGED)
    store.script(
        f"UPDATE transaction_details SET {names}; UPDATE quote_details SET charge_version = NULL;"
    )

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
        "total_charged = 1000.1 WHERE quote_option = 1; "
        "UPDATE quote_details SET charge_version = content_version WHERE quote_option = 1;"
    )
    assert book.read("A-1", 1).values["transaction_details"][0]["premium_charged"] == "1000.1"
    ended = save(book, book.get("A-1", 3), values=_sheets({}), priced=False)
    assert _of(store, 3)["premium"] == -round(1100.1 * BY_THE_DAY, 2)
    assert action(book, ended).stage == "actioned"


def test_an_amendment_that_would_change_what_an_entry_charges_is_refused(
    book: QuoteBook, store: Target
) -> None:
    quote = _price(book, _change(book, _bound(book)), typed={"fee": "25"})
    mta = action(book, quote)
    held = _of(store, 2)
    sheet = sheets(book, mta)
    sheet["transaction_details"][0].update(laid_up_days="45", fee="9")

    with pytest.raises(QuoteStoreError, match="neither what A-1/2 is nor what it charges"):
        endorse(book, mta, sheet)

    assert (_of(store, 2), book.get("A-1", 2).amounts_held) == (held, True)


def test_the_docs_sql_reads_what_each_entry_charged_and_which_amounts_do_not_count(
    book: QuoteBook, store: Target
) -> None:
    page = (
        Path(__file__).parents[1] / "docs/workbench-deployment/database/reading-quotes.md"
    ).read_text(encoding="utf-8")
    [section] = re.findall(r"^## What each entry charged\n(.*?)^## ", page, re.M | re.S)
    [uncounted, charged] = re.findall(r"```sql\n(.*?);\n```", section, re.S)
    bind(book, _final(book, _saved(book, make(book, values=TYPED))))
    # A draft is no charge.
    _saved(book, make(book, "B-1", values=TYPED))
    [(inception,)] = sql(
        store, "SELECT inception_date FROM quote_details WHERE quote_reference = 'A-1'"
    )
    charged = charged.replace("2026-", f"{str(inception)[:4]}-")

    [(day, _, premium, total)] = sql(store, charged)
    assert (str(day)[:10], premium, total) == (str(inception)[:10], 1000.1, 1075.6)
    assert sql(store, uncounted) == []

    _saved_by_an_earlier_haute(store)

    assert sql(store, charged) == []
    assert [tuple(row) for row in sql(store, uncounted)] == [("A-1", 1, "new", "bound")]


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
    assert (before_mta["earliest"], before_ended["earliest"]) == ("2027-01-01", "2027-03-01")
    assert [entry["option"] for entry in before_mta["charges"]] == [1]
    assert [entry["option"] for entry in before_ended["charges"]] == [1, 2]

    action(book, ended)

    assert book.previous("A-1", 2) == before_mta
    assert book.previous("A-1", 3) == before_ended
