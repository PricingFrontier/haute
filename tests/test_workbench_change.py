"""How an entry is priced and what it charges, with a pricer of the test's own
(``haute._workbench_change``): the requests it makes, the examples of the specification from
one form with a levy added, and what is said where something cannot be worked out."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date
from typing import Any

import pytest

from haute._execution_admission import ExecutionAdmissionError
from haute._execution_context import ExecutionProfile
from haute._workbench_change import (
    EarlierVersionError,
    EntryCharge,
    Worked,
    charged_amounts,
    compare_rates,
    entry_of,
    price_entry,
    work_out,
)
from haute._workbench_form import FormSpec, with_own_tables
from haute._workbench_input import WorkbenchInputError
from haute._workbench_tables import quote_request
from tests._workbench_helpers import tables_form


def _with_levy(tables: list[dict[str, Any]]) -> FormSpec:
    """A form of *tables* whose quotes also charge a levy over the term."""
    spec = tables_form(tables).model_dump(mode="json", by_alias=True)
    amounts = next(
        table for table in spec["schema"]["tables"] if table["name"] == "transaction_details"
    )
    amounts["outputs"].append({"name": "levy", "type": "float", "charge": {"charged": "term"}})
    return with_own_tables(FormSpec.model_validate(spec))


#: Marine: vessels by name, each priced on what it is worth, and the owner's covers by row.
FORM = _with_levy(
    [
        {
            "name": "vessels",
            "rows": "many",
            "inputs": [
                {"name": "vessel", "type": "str", "index": "typed"},
                {"name": "worth", "type": "float"},
                {"name": "laid_up", "type": "bool"},
            ],
        },
        {
            "name": "voyages",
            "rows": "many",
            "inputs": [
                {"name": "voyage", "type": "int", "index": "numbered"},
                {"name": "port", "type": "str"},
                {"name": "days", "type": "int"},
            ],
        },
        {
            "name": "perils",
            "rows": "many",
            "inputs": [
                {
                    "name": "peril",
                    "type": "str",
                    "index": "values",
                    "options": ["Fire", "Storm"],
                    "options_source": {"file": "params/perils.csv", "column": "peril"},
                },
                {"name": "excess", "type": "float"},
            ],
        },
    ]
)
FERRY, TUG = {"vessel": "Ferry", "worth": 8000.0}, {"vessel": "Tug", "worth": 4000.0}
SECOND_TUG = {"vessel": "Second tug", "worth": 3000.0}
YEAR = {"inception_date": "2026-01-01", "expiry_date": "2026-12-31"}
CHANGED = "2026-08-08"


def rated(request: Mapping[str, Any]) -> dict[str, Any]:
    """The premium by what each vessel is worth, dearer by a tenth from July, a levy of 5% of
    it, and a fee of 100 whatever is priced: only a new quote's is read."""
    later = request["transaction_details"]["rating_date"] >= "2026-07-01"
    worth = sum(vessel["worth"] for vessel in request.get("vessels", []))
    premium = round(worth * (1.1 if later else 1.0), 2)
    return {
        "transaction_details": {
            "full_term_premium": premium,
            "fee": 100.0,
            "levy": round(premium * 0.05, 2),
        }
    }


def said(exc: Exception) -> str:
    return str(exc)


def busy() -> ExecutionAdmissionError:
    return ExecutionAdmissionError(
        "quote",
        profile=ExecutionProfile.DEPLOY_LIVE,
        memory_limit_bytes=1,
        rss_at_admission_bytes=None,
        reason="in_flight_limit_reached",
    )


def version(*vessels: Mapping[str, Any], charges: list[dict[str, Any]] | None = None) -> Any:
    """The policy bound on 1 January for 12,000 with its fee and levy, unless given *charges*."""
    return {
        "inputs": {
            "quote_details": {**YEAR},
            "transaction_details": {"transaction_type": "new", "rating_date": "2026-01-01"},
            "vessels": [dict(vessel) for vessel in vessels],
        },
        "earliest": "2026-01-01",
        "priced": {"full_term_premium": 12000, "levy": 600},
        "charges": [BOUND] if charges is None else charges,
    }


BOUND = {
    "option": 1,
    "from": "2026-01-01",
    "counted": ["fee", "levy", "full_term_premium"],
    "amounts": {"full_term_premium": 12000, "fee": 100, "levy": 600},
}


def mta(
    *vessels: Mapping[str, Any],
    basis: str = "Inception",
    on: str | None = CHANGED,
    amounts: Mapping[str, Any] | None = None,
    previous: Any = None,
    **parts: Any,
) -> dict[str, Any]:
    return {
        "quote_details": {"quote_reference": "ABC-1", "quote_option": 2},
        "transaction_details": {
            "transaction_type": "mta",
            "rates_basis": basis,
            **({} if on is None else {"effective_date": on}),
            "fee": 25,
            **(amounts or {}),
        },
        "vessels": [dict(vessel) for vessel in vessels],
        **parts,
        "haute_previous": version(FERRY, TUG) if previous is None else previous,
    }


def cancellation(
    charges: list[dict[str, Any]], *, on: str = CHANGED, amounts: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    given = version(FERRY, TUG, charges=charges)
    del given["priced"]
    return {
        "quote_details": {"quote_reference": "ABC-1", "quote_option": 3},
        "transaction_details": {
            "transaction_type": "cancellation",
            "effective_date": on,
            "fee": 50,
            **(amounts or {}),
        },
        "haute_previous": given,
    }


def worked(
    request: Mapping[str, Any],
    price: Callable[[Mapping[str, Any]], Mapping[str, Any]] = rated,
    *,
    compared: bool = True,
) -> Worked:
    entry = entry_of(FORM, request)
    priced = price_entry(entry, price, said)
    return work_out(entry, priced, compare_rates(entry, price, said) if compared else None)


def fee_of(answer: EntryCharge) -> dict[str, float | None]:
    """The line of *answer* for the fee: what each of its columns shows."""
    [line] = [line for line in answer.lines if line.field == "fee"]
    return {name: getattr(line, name) for name in ("before", "after", "worked_out", "charged")}


def saved(option: int, on: str, result: Worked) -> dict[str, Any]:
    """*result*, saved and actioned, as one of its term's charges."""
    return {
        "option": option,
        "from": on,
        "counted": list(result.charges.counted),
        "amounts": {line.name: line.charged for line in result.charges.lines},
    }


class TestWhatIsAsked:
    def test_an_mta_prices_itself_then_the_details_it_changes_and_then_both_on_the_other_rates(
        self,
    ) -> None:
        asked: list[Mapping[str, Any]] = []

        def price(request: Mapping[str, Any]) -> Mapping[str, Any]:
            asked.append(request)
            return rated(request)

        worked(mta(FERRY, TUG, SECOND_TUG, amounts={"premium_override": 5}), price)

        assert [len(request["vessels"]) for request in asked] == [3, 2, 3, 2]
        said_of_it = {"transaction_type": "mta", "effective_date": CHANGED}
        inception = {**said_of_it, "rates_basis": "Inception", "rating_date": "2026-01-01"}
        effective = {**said_of_it, "rates_basis": "Effective date", "rating_date": CHANGED}
        # What the entry is, and nothing typed of what it charges, which no node sees.
        assert [request["transaction_details"] for request in asked] == [
            inception,
            inception,
            effective,
            effective,
        ]
        for request in asked:
            assert "haute_previous" not in request
            assert request["quote_details"].items() >= YEAR.items()
            assert request["quote_details"]["quote_option"] == 2

    def test_the_old_details_are_the_mtas_request_with_the_versions_inputs(self) -> None:
        previous = version(FERRY)
        previous["inputs"]["quote_details"] |= {"insured": "Acme", "quote_option": 1}
        previous["inputs"]["voyages"] = [{"voyage": 1, "port": "Leith", "days": 3}]
        request = mta(FERRY, previous=previous, perils=[{"peril": "Fire", "excess": 5}])
        request["quote_details"]["insured"] = "Beta"
        old = entry_of(FORM, request).request_of_old()
        assert old["quote_details"] == {
            "quote_reference": "ABC-1",
            "quote_option": 2,
            "insured": "Acme",
            **YEAR,
        }
        assert old["transaction_details"] == {
            "transaction_type": "mta",
            "effective_date": CHANGED,
            "rates_basis": "Inception",
            "rating_date": "2026-01-01",
        }
        assert old["voyages"] == previous["inputs"]["voyages"]
        assert "perils" not in old

    @pytest.mark.parametrize("on", ["2026-01-01", None])
    def test_nothing_is_compared_where_there_are_no_other_rates(self, on: str | None) -> None:
        entry = entry_of(FORM, mta(FERRY, on=on))
        assert entry.compared is None
        assert compare_rates(entry, rated, said) is None

    def test_a_cancellation_and_a_new_quote_are_priced_never_and_once(self) -> None:
        asked: list[Mapping[str, Any]] = []

        def price(request: Mapping[str, Any]) -> Mapping[str, Any]:
            asked.append(request)
            return rated(request)

        worked(cancellation([BOUND]), price)
        assert asked == []
        worked({"quote_details": {"quote_reference": "A", "quote_option": 1, **YEAR}}, price)
        assert [request["transaction_details"] for request in asked] == [
            {"rating_date": "2026-01-01"}
        ]


class TestTheExamples:
    @pytest.mark.parametrize(
        ("vessels", "basis", "old", "new", "charge", "other"),
        [
            ((FERRY, TUG, SECOND_TUG), "Inception", 12000, 15000, 1200, 1320),
            ((FERRY, TUG, SECOND_TUG), "Effective date", 13200, 16500, 1320, 1200),
            ((TUG,), "Inception", 12000, 4000, -3200, -3520),
            ((FERRY,), "Inception", 12000, 8000, -1600, -1760),
            ((FERRY,), "Effective date", 13200, 8800, -1760, -1600),
            ((FERRY, TUG), "Inception", 12000, 12000, 0, 0),
            ((FERRY, TUG), "Effective date", 13200, 13200, 0, 0),
        ],
    )
    def test_an_mta_charges_the_difference_for_the_days_left_on_either_rates(
        self, vessels: Any, basis: str, old: float, new: float, charge: float, other: float
    ) -> None:
        answer = worked(mta(*vessels, basis=basis, amounts={"fee": 0})).answer
        premium = answer.lines[0]
        assert (premium.field, premium.before, premium.after) == ("full_term_premium", old, new)
        assert premium.charged == premium.worked_out == charge
        assert (answer.days, answer.days_left) == (365, 146)
        assert answer.other is not None
        # Each total is the premium's charge and the levy's twentieth of it.
        assert (answer.total, answer.other.total) == (charge * 1.05, other * 1.05)
        assert answer.other.rates_basis != basis

    def test_the_term_with_its_fees_and_levy_costs_what_the_specification_says(self) -> None:
        quote = {"quote_details": {"quote_reference": "ABC-1", "quote_option": 1, **YEAR}}
        new = worked({**quote, "vessels": [FERRY, TUG]})
        assert charged_amounts(new.answer) == {
            "premium_charged": 12000,
            "fee_charged": 100,
            "levy_charged": 600,
            "total_charged": 12700,
        }
        bound = saved(1, "2026-01-01", new)
        change = worked(mta(FERRY, TUG, SECOND_TUG, previous=version(FERRY, TUG, charges=[bound])))
        # The pipeline answers its fee of 100 on an MTA too, and it is not charged again.
        assert charged_amounts(change.answer) == {
            "premium_charged": 1200,
            "fee_charged": 25,
            "levy_charged": 60,
            "total_charged": 1285,
        }
        term = [bound, saved(2, CHANGED, change)]
        kept = worked(cancellation(term)).answer
        assert (kept.lines[0].before, kept.lines[0].charged, kept.total) == (13200, -6000, -6250)
        assert fee_of(kept) == {"before": 125, "after": 50, "worked_out": 0, "charged": 50}
        refunded = worked(cancellation(term, amounts={"refund_fees": True})).answer
        assert fee_of(refunded) == {"before": 125, "after": 50, "worked_out": -125, "charged": -75}
        assert refunded.total == -6375
        whole = {"refund_fees": True, "fee": None}
        never = worked(cancellation(term, on="2026-01-01", amounts=whole)).answer
        assert fee_of(never) == {"before": 125, "after": None, "worked_out": -125, "charged": -125}
        assert never.total == -13985

    @pytest.mark.parametrize("answered", [{"fee": 100.0}, {"fee": None}, {}])
    def test_the_pipelines_fee_is_read_on_a_new_quote_alone(self, answered: Any) -> None:
        def price(request: Mapping[str, Any]) -> dict[str, Any]:
            amounts = {**rated(request)["transaction_details"], **answered}
            return {
                "transaction_details": {
                    name: held
                    for name, held in amounts.items()
                    if name in answered or name != "fee"
                }
            }

        request = mta(FERRY, TUG, SECOND_TUG)
        entry = entry_of(FORM, request)
        priced = price_entry(entry, price, said)
        # Its answer is without it, so nothing it is kept or shown in holds it for the MTA's.
        assert priced.document["transaction_details"].keys() == {"full_term_premium", "levy"}
        assert fee_of(work_out(entry, priced).answer) == {
            "before": None,
            "after": 25,
            "worked_out": 25,
            "charged": 25,
        }
        quote = {"quote_details": {"quote_reference": "ABC-1", "quote_option": 1, **YEAR}}
        new = worked({**quote, "vessels": [FERRY, TUG]}, price).answer
        assert (fee_of(new)["charged"], new.total) == (
            (100, 12700) if answered.get("fee") else (None, None)
        )

    def test_what_is_typed_over_is_charged_with_its_reason_and_an_mta_types_its_own_fee(
        self,
    ) -> None:
        typed = {
            "premium_override": 160.004,
            # Typed in its own box on an MTA, so nothing is typed over it.
            "fee_override": 999,
            "refund_fees": True,
            "override_reason": "Agreed with the broker",
        }
        answer = worked(mta(FERRY, TUG, basis="Effective date", amounts=typed)).answer
        lines = {line.field: line for line in answer.lines}
        assert (lines["full_term_premium"].worked_out, lines["full_term_premium"].charged) == (
            0,
            160,
        )
        assert (lines["fee"].override, lines["fee"].charged) == (None, 25)
        assert (answer.total, answer.reason) == (185, "Agreed with the broker")
        assert answer.other is not None and answer.other.total == 185

    def test_cancelled_from_inception_the_policy_costs_the_fees_or_nothing(self) -> None:
        """Dated by the tick, whatever date came with it, and before the MTA it cancels."""
        change = worked(mta(FERRY, TUG, SECOND_TUG))
        made = cancellation([BOUND, saved(2, CHANGED, change)], amounts={"fee": 0})
        made["haute_previous"]["earliest"] = CHANGED
        made["transaction_details"].update(
            cancelled_from_inception=True, effective_date="2026-11-01"
        )
        charged = 12700 + (change.charges.total or 0)

        def refunded() -> float | None:
            return worked(made).charges.total

        assert entry_of(FORM, made).details["effective_date"] == "2026-01-01"
        assert refunded() == pytest.approx(-charged + 100 + 25)
        made["transaction_details"]["refund_fees"] = True
        assert refunded() == pytest.approx(-charged)
        assert worked(made).answer.days_left == 365

        # The same day typed is as any other before the MTA.
        made["transaction_details"].update(
            cancelled_from_inception=False, effective_date="2026-01-01"
        )
        assert refunded() is None
        [premium, *_] = worked(made).answer.lines
        assert "must be from 8 August 2026" in (premium.why or "")


class TestWhatCannotBeWorkedOut:
    def test_old_details_that_cannot_be_priced_say_why_and_the_mta_is_priced(self) -> None:
        def price(request: Mapping[str, Any]) -> Mapping[str, Any]:
            if len(request["vessels"]) == 2:
                raise ValueError("no rate for a tug")
            return rated(request)

        answer = worked(mta(FERRY), price).answer
        assert [(line.after, line.charged, line.why) for line in answer.lines[:1]] == [
            (8000, None, "no rate for a tug")
        ]
        assert answer.total is None
        assert answer.other is not None and answer.other.why == "no rate for a tug"

    def test_the_other_rates_failing_leaves_the_answer_as_it_is(self) -> None:
        for failure in (ValueError("no rates from July"), busy()):

            def price(
                request: Mapping[str, Any], failure: Exception = failure
            ) -> Mapping[str, Any]:
                if request["transaction_details"]["rating_date"] == CHANGED:
                    raise failure
                return rated(request)

            answer = worked(mta(FERRY, TUG, SECOND_TUG), price).answer
            assert answer.total == 1285
            assert answer.other is not None
            assert (answer.other.total, answer.other.why) == (None, str(failure))

    def test_an_mta_that_cannot_be_priced_or_a_machine_too_busy_refuses_the_whole(self) -> None:
        def busy_on_old(request: Mapping[str, Any]) -> Mapping[str, Any]:
            if len(request["vessels"]) == 2:
                raise busy()
            return rated(request)

        def failing(request: Mapping[str, Any]) -> Mapping[str, Any]:
            raise ValueError("the pipeline failed")

        with pytest.raises(ExecutionAdmissionError):
            worked(mta(FERRY), busy_on_old)
        with pytest.raises(ValueError, match="the pipeline failed"):
            worked(mta(FERRY), failing)

    def test_an_output_left_empty_works_out_nothing_for_its_field(self) -> None:
        def price(request: Mapping[str, Any]) -> Mapping[str, Any]:
            answered = rated(request)
            if len(request["vessels"]) == 3:
                del answered["transaction_details"]["levy"]
            return answered

        answer = worked(mta(FERRY, TUG, SECOND_TUG), price).answer
        levy = next(line for line in answer.lines if line.field == "levy")
        assert (levy.charged, levy.why) == (None, "the pipeline gave it no value")
        assert (answer.lines[0].charged, answer.total) == (1200, None)

    @pytest.mark.parametrize(
        ("on", "why"),
        [
            (None, "it has no effective date"),
            ("2025-12-31", "its effective date must be from 1 March 2026 to 31 December 2026"),
            ("2026-02-28", "its effective date must be from 1 March 2026 to 31 December 2026"),
            ("2027-01-01", "its effective date must be from 1 March 2026 to 31 December 2026"),
        ],
    )
    def test_a_day_it_cannot_take_effect_on_is_said_and_the_details_are_still_priced(
        self, on: str | None, why: str
    ) -> None:
        # Amended from 1 March, the version takes no change from before then.
        previous = {**version(FERRY, TUG), "earliest": "2026-03-01"}
        answer = worked(mta(FERRY, on=on, previous=previous)).answer
        premium = answer.lines[0]
        assert (premium.after is not None, premium.charged, premium.why) == (True, None, why)
        assert (answer.days, answer.other) == (None, None)

    def test_an_entry_whose_amounts_do_not_count_leaves_each_refund_to_be_typed(self) -> None:
        answer = worked(cancellation([{"option": 1, "from": "2026-01-01"}])).answer
        assert answer.lines[0].why == "ABC-1/1 holds no amounts, so type each refund"
        assert answer.lines[0].before is None


class TestWhatIsRefused:
    @pytest.mark.parametrize(
        ("change", "refusal"),
        [
            ({"transaction_details": {"transaction_type": "new"}}, "is given and .* is 'new'"),
            ({"haute_previous": None}, "'mta' and haute_previous is not given"),
            ({"haute_previous": 5}, "haute_previous: "),
            ({"haute_previous": {"inputs": {}}}, "haute_previous.charges: Field required"),
            (
                {"haute_previous": {"inputs": {}, "charges": [{"option": 1, "from": 5}]}},
                r"haute_previous.charges\[0\].from: ",
            ),
            (
                {"transaction_details": {"transaction_type": "mta", "fee": "x"}},
                "transaction_details.fee is 'x', not",
            ),
            (
                {"transaction_details": [], "haute_previous": None},
                "transaction_details is a list, not an object",
            ),
        ],
    )
    def test_a_request_that_does_not_fit_names_the_spot(
        self, change: dict[str, Any], refusal: str
    ) -> None:
        with pytest.raises(WorkbenchInputError, match=refusal):
            entry_of(FORM, {**mta(FERRY), **change})

    def test_a_version_an_earlier_haute_kept_says_it_is_one(self) -> None:
        earlier = {"inputs": version(FERRY)["inputs"], "outputs": {"pricing": {"premium": 1}}}
        with pytest.raises(EarlierVersionError) as refused:
            entry_of(FORM, mta(FERRY, previous=earlier))
        assert refused.value.kind == "mta"

    def test_a_version_holding_a_row_the_form_no_longer_allows_is_refused(self) -> None:
        previous = version(FERRY)
        previous["inputs"]["perils"] = [{"peril": "War", "excess": 1}]
        with pytest.raises(WorkbenchInputError, match=r"perils row 1 \(War\)"):
            entry_of(FORM, mta(FERRY, previous=previous))

    def test_another_days_rates_than_it_is_priced_at_are_refused_naming_both(self) -> None:
        request = mta(FERRY)
        request["transaction_details"]["rating_date"] = CHANGED
        with pytest.raises(WorkbenchInputError, match=f"{CHANGED}, and Haute .* 2026-01-01"):
            entry_of(FORM, request)


class TestWhatChanged:
    def changed(self, request: Mapping[str, Any]) -> list[tuple[Any, ...]]:
        answer = worked(request, compared=False).answer
        return [
            (each.table, each.row, each.change, each.column, each.before, each.after)
            for each in answer.changed
        ]

    def test_an_input_that_differs_a_row_added_and_one_taken_off_are_listed(self) -> None:
        request = mta({**FERRY, "worth": 9000.0}, SECOND_TUG)
        request["quote_details"]["insured"] = "Beta"
        request["haute_previous"]["inputs"]["quote_details"]["insured"] = "Acme"
        assert self.changed(request) == [
            ("quote_details", None, "changed", "insured", "Acme", "Beta"),
            ("vessels", "Ferry", "changed", "worth", 8000, 9000),
            ("vessels", "Second tug", "added", None, None, None),
            ("vessels", "Tug", "removed", None, None, None),
        ]

    def test_a_field_the_version_was_bound_before_is_empty_on_it(self) -> None:
        request = mta({**FERRY, "laid_up": False}, TUG)
        assert self.changed(request) == [("vessels", "Ferry", "changed", "laid_up", None, False)]

    @pytest.mark.parametrize(
        ("ports", "changed"),
        [
            # The first taken off: the rows after it are the rows they were.
            (["Hull", "Oslo"], [("1", "removed", None)]),
            (["Leith", "Hull", "Oslo"], []),
            (["Oslo", "Leith", "Hull"], []),
            (["Leith", "Bergen", "Oslo"], [("2", "changed", "Bergen")]),
            (["Leith", "Hull", "Oslo", "Bergen"], [("4", "added", None)]),
            (["Hull", "Bergen"], [("1", "removed", None), ("2", "changed", "Bergen")]),
        ],
    )
    def test_a_numbered_tables_rows_match_by_what_they_hold(
        self, ports: list[str], changed: list[tuple[str, str, Any]]
    ) -> None:
        def voyages(names: list[str]) -> list[dict[str, Any]]:
            return [
                {"voyage": number, "port": port, "days": 3} for number, port in enumerate(names, 1)
            ]

        previous = version(FERRY, TUG)
        previous["inputs"]["voyages"] = voyages(["Leith", "Hull", "Oslo"])
        request = mta(FERRY, TUG, previous=previous, voyages=voyages(ports))
        assert [(row, how, after) for _, row, how, _, _, after in self.changed(request)] == changed


class TestNotices:
    def test_old_details_that_now_price_otherwise_on_the_same_day_are_said(self) -> None:
        def dearer(request: Mapping[str, Any]) -> Mapping[str, Any]:
            answered = rated(request)["transaction_details"]
            return {
                "transaction_details": {
                    **answered,
                    "full_term_premium": answered["full_term_premium"] + 150.5,
                }
            }

        said_of_old = (
            "The old details now price at 12,150.50, and were priced at 12,000. The charge may "
            "not be what was paid."
        )
        assert worked(mta(FERRY, TUG, SECOND_TUG), dearer).answer.notices == [said_of_old]
        # On another day's rates another price is what is expected.
        later = mta(FERRY, TUG, SECOND_TUG, basis="Effective date")
        assert worked(later, dearer).answer.notices == []
        assert worked(mta(FERRY, TUG, SECOND_TUG)).answer.notices == []

    def test_what_is_taken_off_at_the_effective_dates_rates_is_said(self) -> None:
        off = "What is taken off is refunded at 8 August 2026's rates, not at what was paid."
        assert worked(mta(FERRY, basis="Effective date")).answer.notices == [off]
        swapped = mta(FERRY, {**TUG, "vessel": "New tug"}, basis="Effective date")
        assert worked(swapped).answer.notices == [off]
        assert worked(mta(FERRY)).answer.notices == []

    def test_a_refund_of_more_than_was_charged_and_a_cancellation_that_charges_are_said(
        self,
    ) -> None:
        typed = {"premium_override": -12000.01, "fee": -100}
        assert worked(mta(FERRY, TUG, amounts=typed)).answer.notices == [
            "This refunds more premium than was charged."
        ]
        # What a cancellation gives back of the fees, whatever it charges of its own.
        more = {"fee_override": -100.01, "fee": 50}
        assert worked(cancellation([BOUND], amounts=more)).answer.notices == [
            "This refunds more fee than was charged."
        ]
        costly = cancellation([BOUND], amounts={"fee": 9000})
        assert worked(costly).answer.notices == ["This cancellation charges the customer."]


def test_an_mta_with_nothing_changed_prices_the_details_it_changes_as_themselves() -> None:
    """The version's rows as the store holds them, every column of each, and the same typed
    again on the sheets: a numbered table, an index of values, a hidden cell left out and a box
    left unticked. Whatever the two are read by, they are one request."""
    values = {
        "quote_details": [
            {"quote_reference": "ABC-1", "quote_option": "2", "insured": "Acme", **YEAR}
        ],
        "transaction_details": [
            {"transaction_type": "mta", "rates_basis": "Inception", "effective_date": CHANGED}
        ],
        "vessels": [{"vessel": "Ferry", "worth": "8,000"}],
        "voyages": [{"port": "Leith", "days": "3"}, {"port": "Hull"}],
        "perils": [{}, {"excess": "250"}],
    }
    stored = {
        "quote_details": {**YEAR, "insured": "Acme", "broker": None, "is_renewal": False},
        "vessels": [{"vessel": "Ferry", "worth": 8000.0, "laid_up": False}],
        "voyages": [
            {"voyage": 1, "port": "Leith", "days": 3},
            {"voyage": 2, "port": "Hull", "days": None},
        ],
        "perils": [{"peril": "Fire", "excess": None}, {"peril": "Storm", "excess": 250.0}],
    }
    previous = {**version(), "inputs": stored}
    request = {**quote_request(FORM, values), "haute_previous": previous}
    entry = entry_of(FORM, request)

    def held(part: Any) -> Any:
        if isinstance(part, list):
            return [held(each) for each in part]
        if isinstance(part, dict):
            return {name: held(each) for name, each in part.items() if each is not None}
        return part

    assert held(entry.request) == held(entry.request_of_old())
    answer = work_out(entry, price_entry(entry, rated, said)).answer
    assert (answer.total, answer.changed) == (0, [])
    assert date.fromisoformat(answer.rating_date or "") == date(2026, 1, 1)
