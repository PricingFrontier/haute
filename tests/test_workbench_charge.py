"""What an entry of the quotes charges (specs/workbench): every figure of the specification's
examples, the rounding, the fees, and the charges a refund cannot be worked out from."""

from __future__ import annotations

import math
from datetime import date, timedelta
from fractions import Fraction

import pytest
from hypothesis import given
from hypothesis import strategies as st

from haute._workbench_amounts import Charge, TransactionType, priced_on
from haute._workbench_charge import (
    AmountField,
    Amounts,
    Change,
    Charges,
    Dates,
    Period,
    TermCharge,
    charges,
    rounded_amount,
)
from tests._property_budget import pr_budget

TERM = Charge(charged="term")
YEAR = Period(date(2026, 1, 1), date(2026, 12, 31))
CHANGED = date(2026, 8, 8)
EVERY: list[TransactionType] = ["new", "mta", "cancellation"]


def amount(name: str, charge: Charge, *, output: bool = True) -> AmountField:
    return AmountField(name, charge, priced_on(name, charge, output=output))


def once(name: str, on: list[TransactionType], *, output: bool = True) -> AmountField:
    return amount(name, Charge(charged="once", on=on), output=output)


PREMIUM = amount("premium", TERM)
FEE = once("fee", EVERY, output=False)
LEVY = amount("levy", TERM)
STANDARD = [PREMIUM, FEE]
FIELDS = [*STANDARD, LEVY]


def charged(result: Charges) -> dict[str, float | None]:
    return {line.name: line.charged for line in result.lines}


def term_charge(result: Charges, effective: date, label: str = "ABC-1/1") -> TermCharge:
    """*result*, saved and read back as one of its term's charges."""
    return TermCharge(label, effective, result.counted, charged(result))


def new_quote(amounts: Amounts, fields: list[AmountField] = FIELDS, places: int = 2) -> Charges:
    return charges(fields, places, amounts)


def mta(
    new: Amounts,
    old: Amounts,
    *,
    fields: list[AmountField] = FIELDS,
    on: date = CHANGED,
    period: Period = YEAR,
    overrides: Amounts | None = None,
    places: int = 2,
) -> Charges:
    change = Change("mta", Dates(period, on), old=old)
    return charges(fields, places, new, change=change, overrides=overrides)


def cancellation(
    term: list[TermCharge],
    typed: Amounts | None = None,
    *,
    fields: list[AmountField] = FIELDS,
    on: date = CHANGED,
    period: Period = YEAR,
    refund_fees: bool = False,
    overrides: Amounts | None = None,
    places: int = 2,
) -> Charges:
    change = Change("cancellation", Dates(period, on), term, refund_fees=refund_fees)
    return charges(fields, places, typed or {}, change=change, overrides=overrides)


@pytest.mark.parametrize(
    ("old", "new", "override", "charge", "refund"),
    [
        (12000, 15000, None, 1200, 6000),
        (13200, 16500, None, 1320, 6120),
        (12000, 8000, None, -1600, 3200),
        (13200, 8800, None, -1760, 3040),
        (12000, 12000, None, 0, 4800),
        (13200, 13200, None, 0, 4800),
        (13200, 13200, 160, 160, 4960),
    ],
)
def test_a_change_charges_and_leaves_to_refund_what_the_specification_says(
    old: float, new: float, override: float | None, charge: float, refund: float
) -> None:
    fields = [PREMIUM]
    bound = new_quote({"premium": 12000}, fields)
    change = mta({"premium": new}, {"premium": old}, fields=fields, overrides={"premium": override})
    assert change.total == charge

    term = [term_charge(bound, YEAR.inception), term_charge(change, CHANGED, "ABC-1/2")]
    assert cancellation(term, fields=fields).total == -refund
    assert cancellation(term[:1], fields=fields).total == -4800


def test_a_policy_with_fees_and_a_levy_charges_what_the_specification_says() -> None:
    bound = new_quote({"premium": 12000, "levy": 600, "fee": 100})
    assert (bound.total, bound.counted) == (12700, ("fee", "levy", "premium"))
    change = mta(
        {"premium": 15000, "levy": 750, "fee": 25}, {"premium": 12000, "levy": 600, "fee": 100}
    )
    assert charged(change) == {"premium": 1200, "fee": 25, "levy": 60}
    assert (change.total, change.counted) == (1285, ("fee", "levy", "premium"))

    term = [term_charge(bound, YEAR.inception), term_charge(change, CHANGED, "ABC-1/2")]
    kept = cancellation(term, {"fee": 50})
    assert charged(kept) == {"premium": -6000, "fee": 50, "levy": -300}
    assert kept.total == -6250
    # Its own fee charged, and the policy's and the MTA's given back.
    refunded = cancellation(term, {"fee": 50}, refund_fees=True)
    assert (charged(refunded)["fee"], refunded.total) == (-75, -6375)
    inception = cancellation(term, on=YEAR.inception, refund_fees=True)
    assert charged(inception) == {"premium": -13200, "fee": -125, "levy": -660}
    assert inception.total == -13985


def test_what_is_typed_over_a_cancellations_fee_is_what_it_gives_back_beside_its_own() -> None:
    bound = new_quote({"premium": 12000, "fee": 100}, STANDARD)
    term = [term_charge(bound, YEAR.inception)]

    def fee(typed: float | None, **given: object) -> tuple[float | None, ...]:
        worked = cancellation(term, {"fee": 50}, fields=STANDARD, overrides={"fee": typed}, **given)
        [line] = [line for line in worked.lines if line.name == "fee"]
        return line.own, line.worked_out, line.override, line.charged

    assert fee(None, refund_fees=True) == (50, -100, None, -50)
    assert fee(-30, refund_fees=True) == (50, -100, -30, 20)
    assert fee(0, refund_fees=True) == (50, -100, 0, 50)
    assert fee(-30) == (50, 0, -30, 20)
    # A cancellation's own fee is charged to the penny, like any sum.
    odd = cancellation(term, {"fee": 0.3}, fields=STANDARD, overrides={"fee": -0.1})
    assert charged(odd)["fee"] == 0.2


def test_a_fee_below_nothing_on_an_mta_gives_money_back_and_a_refund_takes_that_off() -> None:
    bound = new_quote({"premium": 12000, "fee": 100}, STANDARD)
    change = mta({"premium": 12000, "fee": -30}, {"premium": 12000}, fields=STANDARD)
    assert (charged(change)["fee"], change.total) == (-30, -30)
    term = [term_charge(bound, YEAR.inception), term_charge(change, CHANGED, "ABC-1/2")]
    ended = cancellation(term, fields=STANDARD, refund_fees=True)
    assert charged(ended)["fee"] == -70


def test_each_charge_is_refunded_by_its_own_days_left() -> None:
    fields = [PREMIUM]
    last, before = YEAR.expiry, YEAR.expiry - timedelta(days=1)
    entry = new_quote({"premium": 365}, fields)
    typed = mta(
        {"premium": 365}, {"premium": 365}, fields=fields, on=before, overrides={"premium": 10}
    )
    small = mta({"premium": 730}, {"premium": 365}, fields=fields, on=last)
    assert small.total == 1
    term = [
        term_charge(entry, YEAR.inception),
        term_charge(typed, before, "ABC-1/2"),
        term_charge(small, last, "ABC-1/3"),
    ]
    assert cancellation(term, fields=fields, on=last).total == -7

    half = Period(date(2026, 1, 1), date(2026, 6, 30))
    term = [term_charge(new_quote({"premium": 6000}, fields), half.inception)]
    assert cancellation(term, fields=fields, on=date(2026, 4, 2), period=half).total == -2983.43

    six, three = (YEAR.expiry - timedelta(days=left - 1) for left in (6, 3))
    typed = mta(
        {"premium": 3650}, {"premium": 3650}, fields=fields, on=six, overrides={"premium": 1.01}
    )
    term = [
        term_charge(new_quote({"premium": 3650}, fields), YEAR.inception),
        term_charge(typed, six),
    ]
    assert cancellation(term, fields=fields, on=three).total == -30.51


class TestRounding:
    @pytest.mark.parametrize(
        ("value", "places", "rounded"),
        [
            (0.005, 2, 0.01),
            (-0.005, 2, -0.01),
            # A binary float holds each of these a little under the half it is written as.
            (1.005, 2, 1.01),
            (-1.005, 2, -1.01),
            (2.675, 2, 2.68),
            (0.5, 0, 1.0),
            (-0.5, 0, -1.0),
            (100.004, 2, 100.0),
            (100.006, 2, 100.01),
            (1e22, 2, 1e22),
            (1234567.891, 3, 1234567.891),
        ],
    )
    def test_an_amount_goes_to_the_nearest_and_a_half_away_from_zero(
        self, value: float, places: int, rounded: float
    ) -> None:
        assert rounded_amount(value, places) == rounded

    def test_no_amount_is_left_as_it_is_and_never_negative_nothing(self) -> None:
        assert math.isnan(rounded_amount(math.nan, 2))
        assert rounded_amount(math.inf, 2) == math.inf
        assert math.copysign(1, rounded_amount(-0.001, 2)) == 1

    def test_a_charge_of_exactly_half_a_penny_goes_away_from_zero_on_both_signs(self) -> None:
        # One day of a two-day policy: half of a penny's difference.
        period = Period(date(2026, 1, 1), date(2026, 1, 2))
        last = {"fields": [PREMIUM], "period": period, "on": period.expiry}
        assert mta({"premium": 10.01}, {"premium": 10}, **last).total == 0.01
        assert mta({"premium": 10}, {"premium": 10.01}, **last).total == -0.01
        assert mta({"premium": 11}, {"premium": 10}, places=0, **last).total == 1
        assert mta({"premium": 10}, {"premium": 11}, places=0, **last).total == -1

    def test_a_sum_a_binary_float_gets_wrong_is_right(self) -> None:
        assert 0.1 + 0.2 != 0.3
        assert new_quote({"premium": 0.1, "levy": 0.2, "fee": 0}).total == 0.3
        prices = {"premium": 100.01, "levy": 0, "fee": 0}
        old = {"premium": 100.0, "levy": 0}
        assert mta(prices, old, on=YEAR.inception).total == 0.01

    @pr_budget()
    @given(
        first=st.integers(0, 10**9),
        steps=st.lists(
            st.tuples(
                st.integers(0, 364),
                st.integers(0, 10**9),
                st.integers(0, 10**9),
                st.none() | st.integers(-(10**8), 10**8),
            ),
            max_size=4,
        ),
        end=st.integers(0, 364),
        places=st.integers(0, 3),
    )
    def test_the_changes_and_the_refund_sum_to_the_cost_worked_out_day_by_day(
        self,
        first: int,
        steps: list[tuple[int, int, int, int | None]],
        end: int,
        places: int,
    ) -> None:
        """Changes on any rates, the old details priced again and some charges typed over, then
        a cancellation: what the policy costs in all is what each entry charges a day over the
        days it is in force, to within half the last decimal place for each amount rounded."""
        fields = [PREMIUM]
        scale = 10**places
        steps = sorted((step for step in steps if step[0] <= end), key=lambda step: step[0])
        cancelled = YEAR.inception + timedelta(days=end)
        entry = new_quote({"premium": first / scale}, fields, places)
        term = [term_charge(entry, YEAR.inception)]
        cost = Fraction(first, scale) * end / 365
        for day, old, new, typed in steps:
            change = mta(
                {"premium": new / scale},
                {"premium": old / scale},
                fields=fields,
                on=YEAR.inception + timedelta(days=day),
                overrides={"premium": None if typed is None else typed / scale},
                places=places,
            )
            term.append(term_charge(change, YEAR.inception + timedelta(days=day)))
            daily = (
                Fraction(new - old, scale) / 365
                if typed is None
                else Fraction(typed, scale) / (365 - day)
            )
            cost += daily * (end - day)
        refund = cancellation(term, fields=fields, on=cancelled, places=places).total
        assert refund is not None
        paid = sum((Fraction(repr(entry.amounts["premium"])) for entry in term), Fraction())
        assert abs(paid + Fraction(repr(refund)) - cost) <= Fraction(len(steps) + 1, 2 * scale)


class TestFields:
    def test_a_field_outside_the_total_is_charged_and_refunded_and_no_part_of_it(self) -> None:
        commission = amount("commission", Charge(charged="term", in_total=False))
        fields = [PREMIUM, commission]
        bound = new_quote({"premium": 100, "commission": 20}, fields)
        assert (charged(bound)["commission"], bound.total, bound.counted) == (20, 100, ("premium",))
        term = [term_charge(bound, YEAR.inception)]
        cancelled = cancellation(term, fields=fields, on=YEAR.inception)
        assert (charged(cancelled)["commission"], cancelled.total) == (-20, -100)

    def test_an_mta_fee_the_pipeline_works_out_is_what_the_new_version_came_with(self) -> None:
        fee = once("change_fee", ["mta"])
        fields = [PREMIUM, fee]
        assert charged(new_quote({"premium": 100}, fields)) == {"premium": 100, "change_fee": 0}
        same = {"premium": 100, "change_fee": 30}
        assert charged(mta(same, same, fields=fields)) == {"premium": 0, "change_fee": 30}

    def test_an_amount_added_to_the_premium_of_every_mta_is_not_charged(self) -> None:
        fields = [PREMIUM]
        assert mta({"premium": 150}, {"premium": 150}, fields=fields).total == 0

    def test_a_typed_field_left_empty_is_nothing_and_an_output_left_empty_is_unworked_out(
        self,
    ) -> None:
        priced = {"premium": 100, "levy": 5, "fee": 0}
        empty = new_quote({"premium": 100, "levy": None})
        # The fee is the pipeline's on a new quote, and typed on any other entry.
        assert [(line.name, line.why) for line in empty.lines if line.charged is None] == [
            ("fee", "the pipeline gave it no value"),
            ("levy", "the pipeline gave it no value"),
        ]
        assert empty.total is None
        untyped = {"premium": 100, "levy": 5}
        assert charged(mta(untyped, priced))["fee"] == 0
        term = [term_charge(new_quote(priced), YEAR.inception)]
        assert charged(cancellation(term))["fee"] == 0
        # An output not charged on the entry is not read, so its being empty says nothing.
        survey = [*FIELDS, once("survey", ["new"])]
        assert charged(mta(untyped, priced, fields=survey))["survey"] == 0
        assert new_quote({**priced, "premium": math.nan}).total is None

    def test_an_old_version_that_cannot_be_priced_leaves_each_field_over_the_term_to_be_typed(
        self,
    ) -> None:
        change = Change("mta", Dates(YEAR, CHANGED), old_failed="the rate table has no 2025 rates")
        amounts = {"premium": 100, "levy": 5, "fee": 25}
        worked = charges(FIELDS, 2, amounts, change=change)
        assert {line.name: line.why for line in worked.lines if line.why} == {
            "premium": "the rate table has no 2025 rates",
            "levy": "the rate table has no 2025 rates",
        }
        assert (charged(worked)["fee"], worked.total) == (25, None)
        typed = charges(FIELDS, 2, amounts, change=change, overrides={"premium": 60, "levy": 3})
        assert typed.total == 88
        # One old amount empty stops its own field alone.
        partly = mta(amounts, {"premium": 80})
        assert [line.name for line in partly.lines if line.charged is None] == ["levy"]

    def test_a_change_with_no_day_to_take_effect_leaves_what_the_days_say_to_be_typed(self) -> None:
        undated = "it has no effective date"
        change = Change("mta", undated, old={"premium": 80, "levy": 4})
        worked = charges(FIELDS, 2, {"premium": 100, "levy": 5, "fee": 25}, change=change)
        assert {line.name for line in worked.lines if line.why == undated} == {"premium", "levy"}
        assert charged(worked)["fee"] == 25
        term = [term_charge(new_quote({"premium": 100, "levy": 5, "fee": 10}), CHANGED)]
        cancelled = Change("cancellation", undated, term)
        worked = charges(FIELDS, 2, {"fee": 50}, change=cancelled)
        assert {line.name for line in worked.lines if line.why == undated} == {"premium", "levy"}
        assert charged(worked)["fee"] == 50

    def test_an_override_of_nothing_is_a_charge_of_nothing(self) -> None:
        change = mta({"premium": 200}, {"premium": 100}, fields=[PREMIUM], overrides={"premium": 0})
        assert (change.lines[0].worked_out, change.total, change.counted) == (40, 0, ())


class TestChargesThatCannotBeUsed:
    BOUND = TermCharge("ABC-1/1", YEAR.inception, ("fee", "premium"), {"premium": 100, "fee": 20})

    def why(self, fields: list[AmountField], *term: TermCharge, **given: object) -> set[str | None]:
        lines = cancellation(list(term), fields=fields, refund_fees=True).lines
        return {line.why for line in lines}

    def test_an_entry_holding_no_amounts_that_count_leaves_every_refund_to_be_typed(self) -> None:
        before = TermCharge("ABC-1/1", YEAR.inception, None)
        after = TermCharge("ABC-1/2", CHANGED, ("premium",), {"premium": 10})
        notice = once("notice", ["cancellation"], output=False)
        fields = [*FIELDS, notice]
        own = {"fee": 50, "notice": 5}
        worked = cancellation([before, after], own, fields=fields)
        assert {line.name: line.why for line in worked.lines} == {
            **dict.fromkeys(
                ("premium", "fee", "levy"), "ABC-1/1 holds no amounts, so type each refund"
            ),
            # What is charged on cancellations alone is no refund, and is what is typed.
            "notice": None,
        }
        assert worked.total is None
        typed = {"premium": -40, "fee": 0, "levy": 0}
        assert cancellation([before, after], own, fields=fields, overrides=typed).total == 15

    def test_one_charged_on_fields_that_have_changed_since_does_too(self) -> None:
        changed = "ABC-1/1 was charged on fields that have changed since, so type each refund"
        assert self.why(STANDARD, self.BOUND) == {None}
        # Added since, it counts as 0.
        assert self.why(FIELDS, self.BOUND) == {None}
        notice = once("notice", ["cancellation"], output=False)
        assert self.why([PREMIUM, notice], self.BOUND) == {changed, None}
        outside = amount("fee", Charge(charged="once", on=["new"], in_total=False))
        moved = once("fee", ["cancellation"], output=False)
        for each in (outside, moved):
            assert changed in self.why([PREMIUM, each], self.BOUND)

    def test_a_field_counted_since_it_was_charged_outside_the_total_is_never_refunded_twice(
        self,
    ) -> None:
        # 100 was paid, the commission of 20 inside it.
        bound = TermCharge(
            "ABC-1/1", YEAR.inception, ("premium",), {"premium": 100, "commission": 20}
        )
        counted = [PREMIUM, amount("commission", TERM)]
        assert cancellation([bound], fields=counted).total is None
        # A fee of 20 out of the total and a commission of 20 in leave its sum as it was.
        fee = amount("fee", Charge(charged="once", on=["new"], in_total=False))
        both = TermCharge(
            "ABC-1/1",
            YEAR.inception,
            ("fee", "premium"),
            {"premium": 100, "commission": 20, "fee": 20},
        )
        assert cancellation([both], fields=[*counted, fee]).total is None

    def test_a_typed_fee_moved_to_cancellations_is_refunded_by_typing_over_it(self) -> None:
        bound = TermCharge(
            "ABC-1/1", YEAR.inception, ("premium", "survey"), {"premium": 100, "survey": 20}
        )
        survey = once("survey", ["cancellation"], output=False)
        typed = {"survey": -20, "premium": -40}
        assert cancellation([bound], fields=[PREMIUM, survey]).total is None
        assert cancellation([bound], fields=[PREMIUM, survey], overrides=typed).total == -60
