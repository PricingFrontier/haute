"""What an entry of the quotes charges (specs/workbench): every figure of the specification's
examples, the rounding, the fees, and the charges a refund cannot be worked out from."""

from __future__ import annotations

import math
from datetime import date, timedelta
from fractions import Fraction

import pytest
from hypothesis import given
from hypothesis import strategies as st

from haute._workbench_charge import (
    Amounts,
    Change,
    Charges,
    Dates,
    FullTerm,
    Period,
    TermCharge,
    cancellation_charges,
    mta_charges,
    quote_charges,
    rounded_amount,
)
from tests._property_budget import pr_budget

YEAR = Period(date(2026, 1, 1), date(2026, 12, 31))
CHANGED = date(2026, 8, 8)


def charged(result: Charges) -> tuple[float | None, float | None]:
    return result.premium.charged, result.fee.charged


def term_charge(result: Charges, effective: date, label: str = "ABC-1/1") -> TermCharge:
    """*result*, saved and read back as one of its term's charges."""
    return TermCharge(label, effective, Amounts(*charged(result)))


def new_quote(premium: float | None, fee: float | None = 0, places: int = 2) -> Charges:
    return quote_charges(Amounts(premium, fee), places)


def mta(
    new: float | None,
    old: float | None,
    *,
    on: date = CHANGED,
    period: Period = YEAR,
    fee: float | None = None,
    override: float | None = None,
    places: int = 2,
) -> Charges:
    change = Change(FullTerm(old), FullTerm(new))
    return mta_charges(change, Dates(period, on), places, fee=fee, override=override)


def cancellation(
    *term: TermCharge,
    on: date = CHANGED,
    period: Period = YEAR,
    fee: float | None = None,
    refund_fees: bool = False,
    override: float | None = None,
    places: int = 2,
) -> Charges:
    return cancellation_charges(
        term,
        Dates(period, on),
        places,
        fee=fee,
        refund_fees=refund_fees,
        override=override,
    )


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
    bound = new_quote(12000)
    change = mta(new, old, override=override)
    assert change.total == charge

    first = term_charge(bound, YEAR.inception)
    assert cancellation(first, term_charge(change, CHANGED, "ABC-1/2")).total == -refund
    assert cancellation(first).total == -4800


def test_a_policy_with_fees_charges_what_the_specification_says() -> None:
    bound = new_quote(12000, 100)
    assert bound.total == 12100
    change = mta(15000, 12000, fee=25)
    assert (charged(change), change.total) == ((1200, 25), 1225)

    term = [term_charge(bound, YEAR.inception), term_charge(change, CHANGED, "ABC-1/2")]
    kept = cancellation(*term, fee=50)
    assert (charged(kept), kept.total) == ((-6000, 50), -5950)
    # Its own fee charged, and the policy's and the MTA's given back.
    refunded = cancellation(*term, fee=50, refund_fees=True)
    assert (charged(refunded), refunded.total) == ((-6000, -75), -6075)
    inception = cancellation(*term, on=YEAR.inception, refund_fees=True)
    assert (charged(inception), inception.total) == ((-13200, -125), -13325)


def test_what_a_cancellation_gives_back_of_the_fees_is_told_from_its_own() -> None:
    term = term_charge(new_quote(12000, 100), YEAR.inception)
    assert cancellation(term, fee=50, refund_fees=True).fee.worked_out == -100
    assert cancellation(term, fee=50).fee.worked_out == 0
    # Part of them is given back by a fee below nothing, the rest kept.
    part = cancellation(term, fee=-30)
    assert (part.fee.worked_out, part.fee.charged) == (0, -30)
    # A cancellation's own fee is charged to the penny, like any sum.
    odd = term_charge(new_quote(0, 0.1), YEAR.inception)
    assert cancellation(odd, fee=0.3, refund_fees=True).fee.charged == 0.2


def test_what_was_charged_is_given_back_whole_however_few_places_the_project_shows_since() -> None:
    term = term_charge(new_quote(1234.56, 40.5), YEAR.inception)

    whole = cancellation(term, on=YEAR.inception, refund_fees=True, places=0)
    assert (charged(whole), whole.total) == ((-1234.56, -40.5), -1275.06)
    assert cancellation(term, fee=10, places=0).total == -483.82

    # What was charged in whole amounts is refunded to the places shown, as anything is.
    pounds = term_charge(new_quote(12000, 100), YEAR.inception)
    assert cancellation(pounds, on=date(2026, 7, 1), places=0).total == -6049
    assert cancellation(pounds, on=date(2026, 7, 1)).total == -6049.32


def test_a_fee_below_nothing_on_an_mta_gives_money_back_and_a_refund_takes_that_off() -> None:
    change = mta(12000, 12000, fee=-30)
    assert (change.fee.charged, change.total) == (-30, -30)
    term = [
        term_charge(new_quote(12000, 100), YEAR.inception),
        term_charge(change, CHANGED, "ABC-1/2"),
    ]
    assert cancellation(*term, refund_fees=True).fee.charged == -70


def test_each_charge_is_refunded_by_its_own_days_left() -> None:
    last, before = YEAR.last, YEAR.last - timedelta(days=1)
    typed = mta(365, 365, on=before, override=10)
    small = mta(730, 365, on=last)
    assert small.total == 1
    term = [
        term_charge(new_quote(365), YEAR.inception),
        term_charge(typed, before, "ABC-1/2"),
        term_charge(small, last, "ABC-1/3"),
    ]
    assert cancellation(*term, on=last).total == -7

    half = Period(date(2026, 1, 1), date(2026, 6, 30))
    entry = term_charge(new_quote(6000), half.inception)
    assert cancellation(entry, on=date(2026, 4, 2), period=half).total == -2983.43

    six, three = (YEAR.last - timedelta(days=left - 1) for left in (6, 3))
    typed = mta(3650, 3650, on=six, override=1.01)
    term = [term_charge(new_quote(3650), YEAR.inception), term_charge(typed, six)]
    assert cancellation(*term, on=three).total == -30.51


def test_a_charge_dated_the_expiry_date_goes_back_whole_once_that_day_is_no_longer_covered() -> (
    None
):
    """Charged while cover ran to the end of the expiry date, and cancelled from inception by a
    release where it ends as that day starts."""
    term = term_charge(new_quote(365), YEAR.inception)
    late = TermCharge("ABC-1/2", YEAR.last + timedelta(days=1), Amounts(10, 0))
    assert cancellation(term, late, on=YEAR.inception).total == -375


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

        def last(new: float, old: float, places: int = 2) -> float | None:
            return mta(new, old, period=period, on=period.last, places=places).total

        assert last(10.01, 10) == 0.01
        assert last(10, 10.01) == -0.01
        assert last(11, 10, places=0) == 1
        assert last(10, 11, places=0) == -1

    def test_a_leap_day_is_a_day_of_the_policy_as_any_other(self) -> None:
        leap = Period(date(2028, 1, 1), date(2028, 12, 31))
        assert leap.days == 366
        # From the leap day itself, and from the day after it.
        assert mta(1366, 1000, period=leap, on=date(2028, 2, 29)).total == 307
        assert mta(1366, 1000, period=leap, on=date(2028, 3, 1)).total == 306
        term = term_charge(new_quote(366), leap.inception)
        assert cancellation(term, period=leap, on=date(2028, 2, 29)).total == -307

    def test_a_policy_of_one_day_is_changed_and_cancelled_whole(self) -> None:
        day = Period(date(2026, 6, 1), date(2026, 6, 1))
        assert mta(150, 100, period=day, on=day.inception).total == 50
        term = term_charge(new_quote(100, 5), day.inception)
        assert charged(cancellation(term, period=day, on=day.inception)) == (-100, 0)

    def test_a_sum_a_binary_float_gets_wrong_is_right(self) -> None:
        assert 0.1 + 0.2 != 0.3
        assert new_quote(0.1, 0.2).total == 0.3
        assert mta(100.01, 100.0, on=YEAR.inception).total == 0.01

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
        scale = 10**places
        steps = sorted((step for step in steps if step[0] <= end), key=lambda step: step[0])
        cancelled = YEAR.inception + timedelta(days=end)
        term = [term_charge(new_quote(first / scale, places=places), YEAR.inception)]
        cost = Fraction(first, scale) * end / 365
        for day, old, new, typed in steps:
            effective = YEAR.inception + timedelta(days=day)
            change = mta(
                new / scale,
                old / scale,
                on=effective,
                override=None if typed is None else typed / scale,
                places=places,
            )
            term.append(term_charge(change, effective))
            daily = (
                Fraction(new - old, scale) / 365
                if typed is None
                else Fraction(typed, scale) / (365 - day)
            )
            cost += daily * (end - day)
        refund = cancellation(*term, on=cancelled, places=places).total
        assert refund is not None
        charges = [entry.charged for entry in term]
        paid = sum((Fraction(repr(each.premium)) for each in charges if each), Fraction())
        assert abs(paid + Fraction(repr(refund)) - cost) <= Fraction(len(steps) + 1, 2 * scale)


class TestWhatIsNotKnown:
    def test_an_amount_the_pipeline_leaves_empty_is_not_worked_out_and_a_fee_not_typed_is_none(
        self,
    ) -> None:
        unpriced = "the pipeline gave it no value"
        for quote in (new_quote(100, None), new_quote(None, 5), new_quote(math.nan, 5)):
            assert quote.total is None
        quote = new_quote(100, None)
        assert (quote.premium.why, quote.fee.why, charged(quote)) == (None, unpriced, (100, None))
        assert mta(100, 100).fee.charged == 0
        assert mta(None, 100).premium.why == unpriced
        term = term_charge(new_quote(100, 5), YEAR.inception)
        assert cancellation(term).fee.charged == 0

    def test_an_old_version_that_cannot_be_priced_leaves_the_premium_to_be_typed(self) -> None:
        change = Change(FullTerm(failed="the rate table has no 2025 rates"), FullTerm(100))
        dates = Dates(YEAR, CHANGED)
        worked = mta_charges(change, dates, 2, fee=25)
        assert (worked.premium.why, worked.fee.charged) == (change.before.failed, 25)
        assert worked.total is None
        assert mta_charges(change, dates, 2, fee=25, override=60).total == 85
        assert mta(100, None).premium.why == "the pipeline gave the old details no value for it"

    def test_a_change_with_no_day_to_take_effect_leaves_the_premium_to_be_typed(self) -> None:
        undated = "it has no effective date"
        worked = mta_charges(Change(FullTerm(80), FullTerm(100)), undated, 2, fee=25)
        assert (worked.premium.why, charged(worked)) == (undated, (None, 25))
        term = [term_charge(new_quote(100, 10), CHANGED)]
        worked = cancellation_charges(term, undated, 2, fee=50, refund_fees=True)
        # The fees go back whole whatever the day.
        assert (worked.premium.why, charged(worked)) == (undated, (None, 40))

    def test_an_override_of_nothing_is_a_charge_of_nothing(self) -> None:
        change = mta(200, 100, override=0)
        assert (change.premium.worked_out, change.total) == (40, 0)

    def test_an_entry_holding_no_amounts_that_count_leaves_the_refunds_to_be_typed(self) -> None:
        term = [
            TermCharge("ABC-1/1", YEAR.inception, None),
            TermCharge("ABC-1/2", CHANGED, Amounts(10, 5)),
        ]
        why = "ABC-1/1 holds no amounts"
        refunded = cancellation(*term, fee=50, refund_fees=True)
        assert (refunded.premium.why, refunded.fee.why, refunded.total) == (why, why, None)
        assert charged(refunded) == (None, None)
        # Unticked, no fee goes back but what is typed below nothing.
        typed = cancellation(*term, fee=-15, override=-40)
        assert (typed.fee.worked_out, typed.total) == (0, -55)
        assert cancellation(*term, fee=50, refund_fees=True, override=-40).total is None
