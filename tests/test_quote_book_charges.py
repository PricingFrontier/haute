"""What a quote charges, as the store keeps it (specs/workbench): worked out from its price as it
is saved, whatever a page sent, and counting only while it is what the quote holds, which binding
it needs."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from haute._quote_store import QuoteBook, QuoteNotReadyError, QuoteStoreError, Source
from haute._workbench_amounts import override_of
from haute._workbench_change import Old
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
    """The endorsement tests' form, whose quotes also charge a levy over the term, an inspection
    the underwriter types on them, and a commission inside the premium."""
    spec = form_of().model_dump(mode="json", by_alias=True)
    amounts = spec["schema"]["tables"][1]
    amounts["inputs"].append(
        {"name": "inspection", "type": "float", "charge": {"charged": "once", "on": ["new"]}}
    )
    amounts["outputs"] += [
        {"name": "levy", "type": "float", "charge": {"charged": "term"}},
        {
            "name": "commission",
            "type": "float",
            "charge": {"charged": "term", "in_total": False},
        },
        {"name": "survey", "type": "float", "charge": {"charged": "once", "on": ["mta"]}},
    ]
    return with_own_tables(FormSpec.model_validate(spec))


#: What the pipeline answers, by its field's name, and what each field charges, by what the
#: columns made for it are named by: the full-term premium's are the premium's.
PRICED = {
    "full_term_premium": 1000.1,
    "fee": 0.0,
    "levy": 50.2,
    "commission": 100.0,
    "survey": None,
}
CHARGED = {
    "premium": 1000.1,
    "fee": 0.0,
    "inspection": 75.5,
    "levy": 50.2,
    "commission": 100.0,
    "survey": 0.0,
    "total": 1125.8,
}
NOTHING = dict.fromkeys(CHARGED)
TYPED = {**VALUES, "transaction_details": [{"inspection": "75.499", "premium_charged": "1"}]}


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


def _charges(store: Target) -> dict[str, float | None]:
    """What the store's one quote charges, by its field's name."""
    names = ", ".join(f"{name}_charged" for name in CHARGED)
    [row] = sql(store, f"SELECT {names} FROM transaction_details")
    return dict(zip(CHARGED, row, strict=True))


def _counts(store: Target) -> tuple[Any, ...]:
    """The version its amounts are of, the version of what it holds, and what its total is of."""
    [row] = sql(store, "SELECT charge_version, content_version, charge_fields FROM quote_details")
    return row


def _saved_by_an_earlier_haute(store: Target) -> None:
    """The one quote saved again by a Haute without its amounts, which leaves them as they are."""
    store.script(
        "UPDATE quote_details SET quote_version = quote_version + 1, "
        "content_version = quote_version + 1;"
    )


def test_a_new_quote_charges_what_it_is_priced_at_and_what_is_typed_on_it(
    book: QuoteBook, store: Target
) -> None:
    quote = _saved(book, make(book, values=TYPED))

    assert _charges(store) == CHARGED
    # The fee of nothing and the commission are no part of what its total is made of.
    assert _counts(store) == (2, 2, "full_term_premium,inspection,levy")
    assert quote.amounts_held
    # Read back among the cells of the sheets, as any amount typed there is.
    [cells] = book.read("A-1", 1).values["transaction_details"]
    assert (cells["total_charged"], cells["inspection"]) == ("1125.8", "75.5")


def test_an_amount_the_sheets_hide_is_charged_and_kept_all_the_same(store: Target) -> None:
    spec = _charging().model_dump(mode="json", by_alias=True)
    fields = [
        {"table": "transaction_details", "column": name}
        for name in ("inspection", "full_term_premium", "premium_charged")
    ]
    nowhere = {"table": "policy", "column": "address", "op": "equals", "values": ["Nowhere"]}
    hidden = {
        **{"id": "w", "name": "w", "type": "collection", "x": 0, "y": 0, "w": 400, "h": 100},
        **{"fields": fields, "show_when": {"match": "all", "conditions": [nowhere]}},
    }
    spec["pages"][0]["sections"][0]["widgets"] = [hidden]
    form = with_own_tables(FormSpec.model_validate(spec))
    store.make(form)
    with opened_on(store, form) as book:
        assert _saved(book, make(book, values=TYPED)).amounts_held

        assert _charges(store) == CHARGED
        assert sql(store, "SELECT inspection, full_term_premium FROM transaction_details") == [
            (75.5, 1000.1)
        ]


def test_an_amount_the_pipeline_leaves_empty_is_never_taken_for_none(
    book: QuoteBook, store: Target
) -> None:
    quote = _saved(book, make(book, values=TYPED), levy=None, commission=None)

    # What can be worked out is; the total, and whether the amounts count, wait for the rest.
    assert _charges(store) == {**CHARGED, "levy": None, "commission": None, "total": None}
    assert (_counts(store), quote.amounts_held) == ((None, 2, None), False)
    with pytest.raises(QuoteNotReadyError) as refused:
        _final(book, quote)
    # An amount charged on MTAs alone is not asked of a new quote.
    assert refused.value.failing == [
        "transaction_details.levy needs a value",
        "transaction_details.commission needs a value",
    ]
    assert _final(book, _saved(book, quote)).amounts_held


def test_the_history_keeps_what_each_save_charged(book: QuoteBook, store: Target) -> None:
    quote = _saved(book, _saved(book, make(book, values=TYPED)), full_term_premium=900.0)
    quote = save(book, quote, values=TYPED, priced=False)
    totals = [
        None if entry.charge is None else entry.charge.total
        for entry in book.activity("A-1", 1).entries
    ]
    # Made and saved unpriced last, neither worked out anything.
    assert totals == [None, 1125.8, 1025.7, None]

    # What another Haute kept in a shape this one does not read is left out, not refused.
    store.script("UPDATE haute_activity SET charge = '{\"later\": 1}' WHERE charge IS NOT NULL;")
    assert {entry.charge for entry in book.activity("A-1", 1).entries} == {None}


def test_a_save_without_a_price_leaves_nothing_charged(book: QuoteBook, store: Target) -> None:
    quote = _saved(book, make(book, values=TYPED))
    assert quote.amounts_held

    unpriced = save(book, quote, values=TYPED, priced=False)

    assert (_charges(store), unpriced.amounts_held) == (NOTHING, False)
    assert _counts(store) == (None, 3, None)


def test_an_amendment_changes_no_amount_and_those_that_counted_do_still(
    book: QuoteBook, store: Target
) -> None:
    quote = bind(book, _final(book, _saved(book, make(book, values=TYPED))))
    sheet = sheets(book, quote)
    sheet["policy"][0]["address"] = "2 Low Rd"
    # What a page sends as worked out is not read.
    sheet["transaction_details"][0]["premium_charged"] = "9"

    after = endorse(book, quote, sheet).quote

    assert (_charges(store), after.amounts_held) == (CHARGED, True)
    version, contents, fields = _counts(store)
    assert version == contents == after.version
    assert fields == "full_term_premium,inspection,levy"


def test_an_amendment_that_would_change_a_typed_amount_is_refused(
    book: QuoteBook, store: Target
) -> None:
    quote = bind(book, _final(book, _saved(book, make(book, values=TYPED))))
    sheet = sheets(book, quote)
    sheet["policy"][0]["address"] = "2 Low Rd"
    sheet["transaction_details"][0]["inspection"] = "9"

    with pytest.raises(QuoteStoreError, match="neither what A-1/1 is nor what it charges"):
        endorse(book, quote, sheet)

    assert (_charges(store), book.get("A-1", 1).amounts_held) == (CHARGED, True)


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

    query = "SELECT inspection, premium_charged, total_charged FROM transaction_details"
    where = f"quote_reference = '{made.reference}' AND quote_option = {made.option}"
    assert sql(store, f"{query} WHERE {where}") == [(75.5, None, None)]
    assert not made.amounts_held


# ── What a change charges ───────────────────────────────────────────────────

#: A policy of 2027, changed on 1 March with 306 of its 365 days left.
BY_THE_DAY = 306 / 365


def _bound(book: QuoteBook) -> Any:
    return bind(book, _final(book, _saved(book, make(book, values=TYPED))))


def _change(book: QuoteBook, version: Any, relation: Any = "mta", **amounts: Any) -> Any:
    """A change of *version* made as its window makes it, on 1 March, with *amounts* typed."""
    source = Source(version.reference, version.option, relation, version.content_version)
    return make(book, None, source=source, values=_sheets(amounts))  # type: ignore[arg-type]


def _sheets(amounts: Any, **details: Any) -> dict[str, Any]:
    """The sheets of a change with *amounts* typed, those of either kind."""
    held = {**AS_AN_MTA, "cancellation_reason": "Sold", **details}
    return {**VALUES, **entry_rows(held, **amounts)}


def _price(book: QuoteBook, quote: Any, old: Any = PRICED, **priced: Any) -> Any:
    """The MTA *quote* saved at :data:`PRICED` with *priced* over it, the details it changes
    pricing at *old*, or not for the reason it gives; and with *amounts* typed."""
    amounts = priced.pop("amounts", {})
    details = priced.pop("details", {})
    document = {**DOCUMENT, "transaction_details": {**PRICED, **priced}}
    before = Old(failed=old) if isinstance(old, str) else Old(old)
    typed = _sheets(amounts, **details)
    return save(book, quote, values=typed, document=document, old=before)


def _of(store: Target, option: int) -> dict[str, float | None]:
    names = ", ".join(f"{name}_charged" for name in CHARGED)
    [row] = sql(store, f"SELECT {names} FROM transaction_details WHERE quote_option = {option}")
    return dict(zip(CHARGED, row, strict=True))


def test_an_mta_charges_the_difference_for_the_days_left_and_a_cancellation_what_is_unused(
    book: QuoteBook, store: Target
) -> None:
    bound = _bound(book)
    quote = _change(book, bound)
    assert _of(store, 2) == NOTHING

    dearer = {"full_term_premium": 1400.1, "levy": 70.2, "commission": 140.0, "survey": 30.0}
    mta = action(book, _price(book, quote, **dearer, amounts={"fee": "25"}))

    charged = {
        "premium": round(400 * BY_THE_DAY, 2),
        "fee": 25.0,
        # Typed on new quotes, it is no charge of an MTA's.
        "inspection": 0.0,
        "levy": round(20 * BY_THE_DAY, 2),
        "commission": round(40 * BY_THE_DAY, 2),
        "survey": 30.0,
    }
    in_total = sum(amount for name, amount in charged.items() if name != "commission")
    assert _of(store, 2) == {**charged, "total": pytest.approx(in_total)}
    opened = book.read("A-1", 2)
    assert opened.charge is not None
    assert (opened.charge.days, opened.charge.days_left, opened.charge.rates_basis) == (
        365,
        306,
        "Inception",
    )
    assert opened.charge.total == pytest.approx(in_total)

    # The cancellation gives both back for the days left, and neither's fees.
    ended = _change(book, mta, "cancellation", fee="50")
    refund = {
        "premium": -round((1000.1 * BY_THE_DAY) + charged["premium"], 2),
        "levy": -round((50.2 * BY_THE_DAY) + charged["levy"], 2),
        "commission": -round((100.0 * BY_THE_DAY) + charged["commission"], 2),
    }
    kept = {**dict.fromkeys(charged, 0.0), **refund, "fee": 50.0}
    total = pytest.approx(refund["premium"] + refund["levy"] + 50.0)
    assert _of(store, 3) == {**kept, "total": total}
    with_fees = _sheets({"fee": "50", "refund_fees": True})
    ended = save(book, ended, values=with_fees, priced=False)
    # With them, all that was charged once, beside its own fee.
    fees = {"inspection": -75.5, "fee": 50.0 - 25.0, "survey": -30.0}
    assert sql(store, "SELECT fee FROM transaction_details WHERE quote_option = 3") == [(50.0,)]
    assert _of(store, 3) == {**kept, **fees, "total": pytest.approx(total.expected - 130.5)}
    # Nothing prices a cancellation, so no release is asked of it.
    assert ended.priced_release is None and ended.amounts_held
    assert action(book, ended).stage == "actioned"
    assert _of(store, 1) == CHARGED and _of(store, 2)["premium"] == charged["premium"]


def test_a_policy_cancelled_from_inception_costs_nothing_or_the_fees_it_keeps(
    book: QuoteBook, store: Target
) -> None:
    """After an MTA and an amendment dated later, which no other change goes back before."""
    dearer = {"full_term_premium": 1400.1, "levy": 70.2, "commission": 140.0, "survey": 30.0}
    quote = _change(book, _bound(book))
    mta = action(book, _price(book, quote, **dearer, amounts={"fee": "25"}))
    sheet = sheets(book, mta)
    sheet["policy"][0]["address"] = "2 Low Rd"
    amended = endorse(book, mta, sheet).quote
    held = _of(store, 2)

    def cancelled(**details: Any) -> Any:
        source = Source("A-1", 2, "cancellation", amended.content_version)
        return make(book, None, source=source, values=_sheets({}, **details))  # type: ignore[arg-type]

    # The same day typed is refused, as is any before the amendment.
    for day in ("2027-01-01", "2027-08-31"):
        with pytest.raises(QuoteNotReadyError, match="must be from 1 September 2027"):
            cancelled(effective_date=day)
    ended = cancelled(cancelled_from_inception=True, effective_date="2027-10-01")
    assert ended.details["effective_date"] == "2027-01-01"

    def cost() -> float | None:
        return sum(_of(store, option)["total"] or 0 for option in (1, 2, 3))

    # What was charged once is kept: the inspection, the MTA's own fee and its survey.
    assert cost() == pytest.approx(75.5 + 25 + 30)
    refunding = _sheets({"refund_fees": True}, cancelled_from_inception=True, effective_date="")
    ended = save(book, ended, values=refunding, priced=False)
    assert cost() == pytest.approx(0)

    ended = action(book, ended)
    assert (ended.stage, ended.earliest) == ("actioned", "2027-01-01")
    undone = book.undo("A-1", 3, operation=op(), actor=ANA, version=ended.version, reason="Mistake")
    stands = book.get("A-1", 2)
    assert (undone.stage, stands.current_option, stands.earliest) == ("quote", 2, "2027-09-01")
    assert (_of(store, 2), stands.amounts_held) == (held, True)

    # Unticked, it is any cancellation, dated after what was made before it.
    with pytest.raises(QuoteNotReadyError, match="must be from 1 September 2027"):
        dated = save(book, undone, values=_sheets({}, effective_date="2027-01-01"), priced=False)
        action(book, dated)


def test_an_mta_whose_old_details_cannot_be_priced_is_actioned_on_what_is_typed(
    book: QuoteBook, store: Target
) -> None:
    quote = _change(book, _bound(book))
    quote = _price(book, quote, old="the rates of 2027 are gone", survey=0.0)

    assert _of(store, 2)["premium"] is None and _of(store, 2)["survey"] == 0.0
    assert not quote.amounts_held
    kept = book.read("A-1", 2).charge
    assert kept is not None
    assert {line.why for line in kept.lines if line.charged is None} == {
        "the rates of 2027 are gone"
    }
    with pytest.raises(QuoteNotReadyError) as refused:
        action(book, quote)
    assert refused.value.failing == [
        f"its {name} could not be worked out: type what it charges"
        for name in ("premium", "levy", "commission")
    ]

    typed = {f"{name}_override": "10" for name in ("premium", "levy", "commission")}
    quote = _price(book, quote, old="the rates of 2027 are gone", survey=0.0, amounts=typed)
    with pytest.raises(QuoteNotReadyError, match="override_reason needs a value"):
        action(book, quote)
    typed["override_reason"] = "Agreed"
    quote = _price(book, quote, old="the rates of 2027 are gone", survey=0.0, amounts=typed)
    assert _of(store, 2)["total"] == 20.0
    assert action(book, quote).stage == "actioned"


def test_an_mta_the_pipeline_does_not_price_is_not_actioned_on_a_typed_charge(
    book: QuoteBook,
) -> None:
    quote = _change(book, _bound(book))
    typed = {"premium_override": "10", "override_reason": "Agreed"}

    quote = _price(book, quote, full_term_premium=None, survey=0.0, amounts=typed)

    assert quote.amounts_held
    with pytest.raises(QuoteNotReadyError) as refused:
        action(book, quote)
    assert refused.value.failing == ["transaction_details.Full-term premium needs a value"]


def test_an_amount_charged_on_mtas_and_left_empty_stops_action(book: QuoteBook) -> None:
    quote = _price(book, _change(book, _bound(book)), survey=None)

    with pytest.raises(QuoteNotReadyError) as refused:
        action(book, quote)

    assert "transaction_details.survey needs a value" in refused.value.failing
    assert action(book, _price(book, quote, survey=0.0)).stage == "actioned"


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
    mta = action(book, _price(book, mta, fee=100.0, survey=0.0, amounts={"fee": "25"}))
    assert _fees(store)[1] == (25.0, 25.0)
    opened = book.read("A-1", 2)
    assert opened.outputs is not None
    assert "fee" not in opened.outputs["transaction_details"][0]
    assert opened.values["transaction_details"][0]["fee"] == "25"

    # A cancellation charges its own beside giving those back.
    ended = _change(book, mta, "cancellation", fee="50", refund_fees=True)
    assert _fees(store)[2] == (50.0, -75.0)
    typed = {"fee": "50", "refund_fees": True, "fee_override": "-30", "override_reason": "Agreed"}
    save(book, ended, values=_sheets(typed), priced=False)
    assert _fees(store) == [(100.0, 100.0), (25.0, 25.0), (50.0, 20.0)]


def test_a_new_quote_the_pipeline_gives_no_fee_is_not_final(book: QuoteBook, store: Target) -> None:
    quote = _saved(book, make(book, values=TYPED), fee=None)
    assert _fees(store) == [(None, None)]
    with pytest.raises(QuoteNotReadyError) as refused:
        _final(book, quote)
    assert "transaction_details.fee needs a value" in refused.value.failing


def test_an_amendment_leaves_the_fee_the_pipeline_filled(book: QuoteBook, store: Target) -> None:
    bound = bind(book, _final(book, _saved(book, make(book, values=TYPED), fee=100.0)))
    sheet = sheets(book, bound)
    sheet["policy"][0]["address"] = "2 Low Rd"
    endorse(book, bound, sheet)
    assert _fees(store) == [(100.0, 100.0)]


def test_an_mta_starts_with_its_own_amounts_and_an_alternative_of_it_with_what_is_typed(
    store: Target,
) -> None:
    form = _charging()
    fee = next(column for column in form.data_schema.tables[1].inputs if column.name == "fee")
    fee.default_value, fee.cancellation_default = "35", "50"
    store.make(form)
    with opened_on(store, form) as book:
        bound = _bound(book)
        held = "SELECT fee, inspection, premium_override FROM transaction_details"
        # What its window sends of the policy's amounts is none of its own.
        over = {"inspection": "75.5", "premium_override": "1", "override_reason": "Agreed"}
        source = Source("A-1", 1, "mta", bound.content_version)
        values = {**VALUES, **entry_rows({"effective_date": "2027-03-01"}, **over)}
        first = make(book, None, source=source, values=values)  # type: ignore[arg-type]
        rates = "SELECT rates_basis, rating_date FROM transaction_details WHERE quote_option ="
        assert sql(store, f"{held} WHERE quote_option = 2") == [(35.0, None, None)]
        [(basis, day)] = sql(store, f"{rates} 2")
        assert (basis, str(day)) == ("Inception", "2027-01-01")

        typed = {"fee": "20", "premium_override": "1", "override_reason": "Agreed"}
        later = {"rates_basis": "Effective date"}
        _price(book, first, survey=0.0, amounts=typed, details=later)
        sheets_held = book.read("A-1", 2).values
        source = Source("A-1", 2, "alternative")
        second = make(book, None, source=source, values=sheets_held)  # type: ignore[arg-type]

        assert sql(store, f"{held} WHERE quote_option = 3") == [(20.0, None, None)]
        reason = "SELECT override_reason FROM transaction_details WHERE quote_option = 3"
        assert sql(store, reason) == [(None,)]
        [(basis, day)] = sql(store, f"{rates} {second.option}")
        assert (basis, str(day)) == ("Effective date", "2027-03-01")

        # A cancellation starts with its own, which its window can say otherwise.
        ended = _change(book, bound, "cancellation")
        assert sql(store, f"{held} WHERE quote_option = {ended.option}") == [(50.0, None, None)]
        ended = _change(book, bound, "cancellation", fee="0")
        assert sql(store, f"{held} WHERE quote_option = {ended.option}") == [(0.0, None, None)]


def _typed_over(book: QuoteBook, cancellation: Any, **refunds: float) -> Any:
    """The *cancellation* saved with *refunds* typed over what was worked out, and 0 over any
    other that could not be."""
    held = book.read(cancellation.reference, cancellation.option).charge
    assert held is not None
    unknown = [line.field for line in held.lines if line.charged is None]
    assert unknown
    refunds = {**dict.fromkeys(unknown, 0), **refunds}
    typed = {override_of(name): str(refund) for name, refund in refunds.items()}
    values = _sheets({**typed, "override_reason": "Agreed"})
    return save(book, cancellation, values=values, priced=False)


def _edited(edit: Callable[[dict[str, Any]], None]) -> FormSpec:
    """:func:`_charging`'s form with its amounts, by field, given to *edit*."""
    spec = _charging().model_dump(mode="json", by_alias=True)
    amounts = spec["schema"]["tables"][1]
    # The columns Haute makes are made again, of the fields as they are edited.
    amounts["inputs"] = [column for column in amounts["inputs"] if column["charge"] is not None]
    edit(amounts)
    return with_own_tables(FormSpec.model_validate(spec))


def _field(amounts: dict[str, Any], name: str) -> dict[str, Any]:
    [field] = [each for each in amounts["inputs"] + amounts["outputs"] if each["name"] == name]
    return field  # type: ignore[no-any-return]


def _added(amounts: dict[str, Any]) -> None:
    """A tax over the term, and a charge typed on cancellations whose standard is 15."""
    amounts["outputs"].append({"name": "stamp", "type": "float", "charge": {"charged": "term"}})
    charge = {"charged": "once", "on": ["cancellation"]}
    recovery = {"name": "recovery", "type": "float", "charge": charge, "default_value": "15"}
    amounts["inputs"].append(recovery)


def _removed(amounts: dict[str, Any]) -> None:
    amounts["outputs"].remove(_field(amounts, "levy"))


def _counted(amounts: dict[str, Any]) -> None:
    _field(amounts, "commission")["charge"]["in_total"] = True


def _moved(amounts: dict[str, Any]) -> None:
    _field(amounts, "inspection").update(
        charge={"charged": "once", "on": ["cancellation"], "in_total": True}, min=0
    )


def _on_a_changed_form(store: Target, form: FormSpec) -> QuoteBook:
    """The store with a policy bound on :func:`_charging`'s form, brought to *form* and opened
    on it, as a release that changes the fields opens it."""
    before = _charging()
    store.make(before)
    with opened_on(store, before) as book:
        _bound(book)
    store.make(form, base=before)
    return opened_on(store, form)


def test_a_field_added_since_a_policy_was_charged_is_nothing_on_it(store: Target) -> None:
    with _on_a_changed_form(store, _edited(_added)) as book:
        ended = _change(book, book.get("A-1", 1), "cancellation")

        # What it was charged goes back for the days left, and what is new is its own.
        refund = {name: -round(CHARGED[name] * BY_THE_DAY, 2) for name in ("premium", "levy")}
        [row] = sql(
            store,
            "SELECT premium_charged, levy_charged, stamp_charged, recovery, recovery_charged, "
            "total_charged FROM transaction_details WHERE quote_option = 2",
        )
        total = round(sum(refund.values()) + 15, 2)
        assert row == (refund["premium"], refund["levy"], 0.0, 15.0, 15.0, pytest.approx(total))
        assert action(book, ended).stage == "actioned"


@pytest.mark.parametrize("edit", [_removed, _counted, _moved])
def test_a_policy_charged_on_fields_changed_since_has_each_refund_typed(
    store: Target, edit: Callable[[dict[str, Any]], None]
) -> None:
    with _on_a_changed_form(store, _edited(edit)) as book:
        bound = book.get("A-1", 1)
        ended = _change(book, bound, "cancellation")

        opened = book.read("A-1", 2).charge
        assert opened is not None and opened.total is None
        assert {line.why for line in opened.lines if line.charged is None} == {
            "A-1/1 was charged on fields that have changed since, so type each refund"
        }
        with pytest.raises(QuoteNotReadyError, match="its premium could not be worked out"):
            action(book, ended)
        fee = {"inspection": -75.5} if edit is _moved else {}
        done = action(book, _typed_over(book, ended, full_term_premium=-800, **fee))
        assert done.stage == "actioned"
        [(total,)] = sql(
            store, "SELECT total_charged FROM transaction_details WHERE quote_option = 2"
        )
        assert total == -800 + fee.get("inspection", 0)

        # What the policy was charged stands as it was, a removed field's column with it.
        assert _of(store, 1) == CHARGED


def test_a_removed_fields_charge_is_kept_as_its_quote_is_amended(store: Target) -> None:
    with _on_a_changed_form(store, _edited(_removed)) as book:
        bound = book.get("A-1", 1)
        sheet = sheets(book, bound)
        sheet["policy"][0]["address"] = "2 Low Rd"

        assert endorse(book, bound, sheet).quote.amounts_held

        assert _of(store, 1) == CHARGED


def test_a_renamed_fields_charge_moved_to_its_new_name_is_refunded(store: Target) -> None:
    with _on_a_changed_form(
        store, _edited(lambda amounts: _field(amounts, "levy").update(name="duty"))
    ) as book:
        bound = book.get("A-1", 1)
        ended = _change(book, bound, "cancellation")
        opened = book.read("A-1", 2).charge
        assert opened is not None and opened.total is None

        store.run(
            "UPDATE transaction_details SET duty = levy, duty_charged = levy_charged",
            "UPDATE quote_details SET charge_fields = 'duty,full_term_premium,inspection' "
            "WHERE quote_option = 1",
        )
        save(book, ended, values=_sheets({}), priced=False)

        [(duty, total)] = sql(
            store,
            "SELECT duty_charged, total_charged FROM transaction_details WHERE quote_option = 2",
        )
        assert duty == -round(50.2 * BY_THE_DAY, 2)
        assert total == pytest.approx(duty - round(1000.1 * BY_THE_DAY, 2))


def test_a_quote_whose_amounts_do_not_count_opens_without_them(
    book: QuoteBook, store: Target
) -> None:
    """As one an earlier Haute saved since, which left them as they were: they stay in its row."""
    _bound(book)
    [amounts] = book.read("A-1", 1).values["transaction_details"]
    assert {name for name in amounts if name.endswith("_charged")} >= {"premium_charged"}

    store.run("UPDATE quote_details SET charge_version = content_version - 1")

    [left] = book.read("A-1", 1).values.get("transaction_details", [{}])
    assert left == {name: held for name, held in amounts.items() if not name.endswith("_charged")}
    assert _of(store, 1)["premium"] is not None


def test_a_policy_bound_before_its_amounts_were_kept_takes_an_mta_and_typed_refunds(
    book: QuoteBook, store: Target
) -> None:
    bound = _bound(book)
    names = ", ".join(f"{name}_charged = NULL" for name in CHARGED)
    store.script(
        f"UPDATE transaction_details SET {names}; "
        "UPDATE quote_details SET charge_version = NULL, charge_fields = NULL;"
    )

    mta = action(book, _price(book, _change(book, bound), full_term_premium=1100.1, survey=0.0))
    assert _of(store, 2)["premium"] == round(100 * BY_THE_DAY, 2)

    ended = _change(book, mta, "cancellation")
    opened = book.read("A-1", 3).charge
    assert opened is not None and opened.total is None
    assert "A-1/1 holds no amounts, so type each refund" in {line.why for line in opened.lines}
    with pytest.raises(QuoteNotReadyError, match="its premium could not be worked out"):
        action(book, ended)
    # Each typed, with a reason, it is actioned; and as it was once that is undone.
    done = action(book, _typed_over(book, ended, full_term_premium=-800))
    assert _of(store, 3)["total"] == -800.0
    ended = undo(book, done)

    # Filled in with SQL, its refund is worked out.
    store.script(
        "UPDATE transaction_details SET premium_charged = 1000.1, levy_charged = 0, "
        "commission_charged = 0, fee_charged = 0, inspection_charged = 0, survey_charged = 0, "
        "total_charged = 1000.1 WHERE quote_option = 1; "
        "UPDATE quote_details SET charge_version = content_version, "
        "charge_fields = 'full_term_premium' WHERE quote_option = 1;"
    )
    assert book.read("A-1", 1).values["transaction_details"][0]["premium_charged"] == "1000.1"
    ended = save(book, book.get("A-1", 3), values=_sheets({}), priced=False)
    assert _of(store, 3)["premium"] == -round(1100.1 * BY_THE_DAY, 2)
    assert action(book, ended).stage == "actioned"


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
    assert (str(day)[:10], premium, total) == (str(inception)[:10], 1000.1, 1125.8)
    assert sql(store, uncounted) == []

    _saved_by_an_earlier_haute(store)

    assert sql(store, charged) == []
    assert [tuple(row) for row in sql(store, uncounted)] == [("A-1", 1, "new", "bound")]
