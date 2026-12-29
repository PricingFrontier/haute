"""How an entry is priced and what it charges, with a pricer of the test's own
(``haute._workbench_change``): the requests it makes, the examples of the specification, how a
column a project adds to ``transaction_details`` is priced, and what is said where something
cannot be worked out."""

from __future__ import annotations

import copy
import errno
from collections.abc import Callable, Mapping
from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest

from haute import _workbench_change
from haute._execution_admission import ExecutionAdmissionError
from haute._execution_context import ExecutionProfile
from haute._workbench_change import (
    ChargeLine,
    EntryCharge,
    KnownPremiums,
    Priced,
    Pricer,
    Worked,
    charged_amounts,
    compare_rates,
    entry_of,
    price_entry,
    work_out,
)
from haute._workbench_charge import FullTerm
from haute._workbench_form import FormSpec, with_own_tables
from haute._workbench_input import WorkbenchInputError
from haute._workbench_tables import quote_request
from haute._workbench_transaction import WORKED_OUT
from tests._workbench_helpers import tables_form


def _with_own(tables: list[dict[str, Any]]) -> FormSpec:
    """A form of *tables* whose ``transaction_details`` holds columns of the project's own: the
    crew's surcharge, an input, and the levy inside the premium, an output."""
    spec = tables_form(tables).model_dump(mode="json", by_alias=True)
    own = next(
        table for table in spec["schema"]["tables"] if table["name"] == "transaction_details"
    )
    own["inputs"].append({"name": "surcharge", "type": "float"})
    own["outputs"].append({"name": "levy_charged", "type": "float"})
    return with_own_tables(FormSpec.model_validate(spec))


#: Marine: vessels by name, each priced on what it is worth, and the owner's covers by row.
FORM = _with_own(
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
                {"name": "flag", "type": "str"},
                {"name": "cargo", "type": "str"},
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
#: The same, its cover ending as the expiry date starts.
ENDS_AT_START = FORM.model_copy(update={"cover_ends": "start_of_day"})
FERRY, TUG = {"vessel": "Ferry", "worth": 8000.0}, {"vessel": "Tug", "worth": 4000.0}
SECOND_TUG = {"vessel": "Second tug", "worth": 3000.0}
YEAR = {"inception_date": "2026-01-01", "expiry_date": "2026-12-31"}
CHANGED = "2026-08-08"


def rated(request: Mapping[str, Any]) -> dict[str, Any]:
    """The premium by what each vessel is worth, dearer by a tenth from July, with the surcharge
    on it and a levy of a twentieth inside it, and a fee of 100 whatever is priced: only a new
    quote's is read."""
    said = request["transaction_details"]
    later = said["rating_date"] >= "2026-07-01"
    worth = sum(vessel["worth"] for vessel in request.get("vessels", []))
    premium = round(worth * (1.1 if later else 1.0), 2) + (said.get("surcharge") or 0)
    return {
        "transaction_details": {
            "full_term_premium": premium,
            "fee": 100.0,
            "levy_charged": round(premium * 0.05, 2),
        }
    }


def said(exc: Exception) -> str:
    return str(exc)


def _raised_from(outer: Exception, inner: Exception) -> Exception:
    """*outer* as raised from *inner*."""
    outer.__cause__ = inner
    return outer


def busy() -> ExecutionAdmissionError:
    return ExecutionAdmissionError(
        "quote",
        profile=ExecutionProfile.DEPLOY_LIVE,
        memory_limit_bytes=1,
        rss_at_admission_bytes=None,
        reason="in_flight_limit_reached",
    )


def version(*vessels: Mapping[str, Any], charges: list[dict[str, Any]] | None = None) -> Any:
    """The policy bound on 1 January for 12,000 with its fee, unless given *charges*."""
    return {
        "inputs": {
            "quote_details": {**YEAR},
            "transaction_details": {"transaction_type": "quote", "rating_date": "2026-01-01"},
            "vessels": [dict(vessel) for vessel in vessels],
        },
        "charges": [BOUND] if charges is None else charges,
    }


BOUND = {"option": 1, "from": "2026-01-01", "premium_charged": 12000, "fee_charged": 100}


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
    return {
        "quote_details": {"quote_reference": "ABC-1", "quote_option": 3},
        "transaction_details": {
            "transaction_type": "cancellation",
            "effective_date": on,
            "fee": 50,
            **(amounts or {}),
        },
        "haute_previous": version(FERRY, TUG, charges=charges),
    }


def worked(
    request: Mapping[str, Any],
    price: Callable[[Mapping[str, Any]], Mapping[str, Any]] = rated,
    *,
    form: FormSpec = FORM,
    compared: bool = True,
    known: KnownPremiums | None = None,
    kept: bool = False,
) -> Worked:
    """*request* worked out as it is shown, or as it is *kept* by a save."""
    entry = entry_of(form, request)
    known = KnownPremiums() if known is None else known
    pricer = Pricer(price, said, known.afresh() if kept else known)
    priced = price_entry(entry, pricer)
    if not compared or entry.compared is None:
        return work_out(entry, priced)
    other = entry_of(form, on_other_rates(request))
    return work_out(entry, priced, compare_rates(other, pricer, later=priced.later))


def on_other_rates(request: Mapping[str, Any]) -> dict[str, Any]:
    """*request*, an MTA's, as its sheets send it with the rates it is not at chosen on them."""
    own = request["transaction_details"]
    other = "Inception" if own["rates_basis"] == "Effective date" else "Effective date"
    return {**request, "transaction_details": {**own, "rates_basis": other}}


def shown(line: ChargeLine) -> tuple[float | None, ...]:
    """What *line* shows: before, after, what was worked out and what is charged."""
    return line.before, line.after, line.worked_out, line.charged


def by_date(answer: EntryCharge) -> list[tuple[Any, ...]]:
    """The term as *answer* shows it, in the order of its dates: each entry, None for the MTA, its
    day, the full-term premium before it and after it, what the MTA charges from then and what
    the term is charged in all."""
    lines = [line.model_dump(mode="json") for line in answer.by_date]
    names = ("option", "from", "before", "after", "charged", "total")
    return [tuple(line[name] for name in names) for line in lines]


#: The policy's bound quote, as every MTA of it shows it.
QUOTE = (1, "2026-01-01", None, 12000, 0, 12000)


def saved(option: int, on: str, result: Worked) -> dict[str, Any]:
    """*result*, saved and actioned, as one of its term's charges."""
    charged = charged_amounts(result.answer).model_dump()
    del charged["total_charged"]
    return {"option": option, "from": on, **charged}


class TestWhatIsAsked:
    def test_an_mta_prices_itself_then_the_details_it_changes_and_then_both_on_the_other_rates(
        self,
    ) -> None:
        asked: list[Mapping[str, Any]] = []

        def price(request: Mapping[str, Any]) -> Mapping[str, Any]:
            asked.append(request)
            return rated(request)

        worked(mta(FERRY, TUG, SECOND_TUG, amounts={"premium_override": 5}), price)

        assert [len(request["vessels"]) for request in asked] == [3, 2, 2, 3]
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

    def test_both_sides_of_a_change_are_priced_as_its_request_holds_them(self) -> None:
        """One made before a release changed the form, as a test quote is kept: with rows under
        other keys than their lines, one of a value no longer allowed, and one with nothing on it
        that the form has now. Nothing was typed on it, so it charges nothing still."""
        voyages = [{"voyage": key, "port": port} for key, port in ((-4, "Hull"), (2, "Oslo"))]
        held = {"voyages": [*voyages, {"voyage": 0}], "perils": [{"peril": "War", "excess": 1.0}]}
        previous = version(FERRY, TUG)
        previous["inputs"].update(held)
        priced: list[Mapping[str, Any]] = []

        def by_number(request: Mapping[str, Any]) -> dict[str, Any]:
            priced.append({name: request[name] for name in held})
            answered = rated(request)
            numbers = sum(voyage["voyage"] for voyage in request["voyages"])
            answered["transaction_details"]["full_term_premium"] += 100 * numbers
            return answered

        answer = worked(
            mta(FERRY, TUG, previous=previous, **held), by_number, compared=False
        ).answer

        assert shown(answer.premium) == (11800, 11800, 0, 0)
        # One request, so it is priced once.
        assert priced == [held]

    def test_a_column_the_project_adds_to_an_entry_is_that_entrys_and_charges_nothing_by_itself(
        self,
    ) -> None:
        """Both versions are priced with the MTA's, so an MTA that changes nothing of the policy
        charges no premium, whatever the version it changes held there."""
        previous = version(FERRY, TUG)
        previous["inputs"]["transaction_details"]["surcharge"] = 365
        request = mta(FERRY, TUG, amounts={"surcharge": 730}, previous=previous)
        entry = entry_of(FORM, request)
        assert entry.request["transaction_details"]["surcharge"] == 730
        assert entry.request_of_old()["transaction_details"] == entry.request["transaction_details"]
        answer = worked(request).answer
        assert shown(answer.premium) == (12730, 12730, 0, 0)
        assert (answer.total, answer.changed) == (25, [])
        # What it changes of the policy is charged at the MTA's too, on each version.
        more = worked(mta(FERRY, TUG, SECOND_TUG, amounts={"surcharge": 730}, previous=previous))
        assert shown(more.answer.premium) == (12730, 15730, 1200, 1200)
        # One it adds as an output is what the pipeline answered and is no charge, whatever its
        # name.
        assert charged_amounts(answer).model_dump().keys() == WORKED_OUT

    @pytest.mark.parametrize("on", ["2026-01-01", None])
    def test_nothing_is_compared_where_there_are_no_other_rates(self, on: str | None) -> None:
        assert entry_of(FORM, mta(FERRY, on=on)).compared is None

    def test_a_cancellation_and_a_new_quote_are_priced_never_and_once(self) -> None:
        asked: list[Mapping[str, Any]] = []

        def price(request: Mapping[str, Any]) -> Mapping[str, Any]:
            asked.append(request)
            return rated(request)

        refund = worked(cancellation([BOUND]), price).answer
        assert asked == []
        new = {"quote_details": {"quote_reference": "A", "quote_option": 1, **YEAR}}
        # Neither is set out by its dates, as an MTA is.
        assert (refund.by_date, worked(new, price).answer.by_date) == ([], [])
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
        assert shown(answer.premium) == (old, new, charge, charge)
        assert (answer.days, answer.days_left) == (365, 146)
        assert answer.other is not None
        assert (answer.total, answer.other.total) == (charge, other)
        assert answer.other.rates_basis != basis

    def test_the_term_with_its_fees_costs_what_the_specification_says(self) -> None:
        quote = {"quote_details": {"quote_reference": "ABC-1", "quote_option": 1, **YEAR}}
        new = worked({**quote, "vessels": [FERRY, TUG]})
        assert charged_amounts(new.answer).model_dump() == {
            "premium_charged": 12000,
            "fee_charged": 100,
            "total_charged": 12100,
        }
        bound = saved(1, "2026-01-01", new)
        change = worked(mta(FERRY, TUG, SECOND_TUG, previous=version(FERRY, TUG, charges=[bound])))
        # The pipeline answers its fee of 100 on an MTA too, and it is not charged again.
        assert charged_amounts(change.answer).model_dump() == {
            "premium_charged": 1200,
            "fee_charged": 25,
            "total_charged": 1225,
        }
        term = [bound, saved(2, CHANGED, change)]
        kept = worked(cancellation(term)).answer
        assert shown(kept.premium) == (13200, None, -6000, -6000)
        assert (shown(kept.fee), kept.total) == ((125, 50, 0, 50), -5950)
        refunded = worked(cancellation(term, amounts={"refund_fees": True})).answer
        assert (shown(refunded.fee), refunded.total) == ((125, 50, -125, -75), -6075)
        whole = {"refund_fees": True, "fee": None}
        never = worked(cancellation(term, on="2026-01-01", amounts=whole)).answer
        assert (shown(never.fee), never.total) == ((125, None, -125, -125), -13325)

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
        priced = price_entry(entry, Pricer(price, said))
        # Its answer is without it, so nothing it is kept or shown in holds it for the MTA's.
        assert priced.document["transaction_details"].keys() == {
            "full_term_premium",
            "levy_charged",
        }
        assert shown(work_out(entry, priced).answer.fee) == (None, 25, 25, 25)
        quote = {"quote_details": {"quote_reference": "ABC-1", "quote_option": 1, **YEAR}}
        new = worked({**quote, "vessels": [FERRY, TUG]}, price).answer
        assert (new.fee.charged, new.total) == (
            (100, 12100) if answered.get("fee") else (None, None)
        )

    def test_what_is_typed_over_is_charged_with_its_reason_and_an_mta_types_its_own_fee(
        self,
    ) -> None:
        typed = {
            "premium_override": 160.004,
            # A cancellation's to tick, so nothing is refunded on an MTA.
            "refund_fees": True,
            "override_reason": "Agreed with the broker",
        }
        answer = worked(mta(FERRY, TUG, basis="Effective date", amounts=typed)).answer
        assert (answer.premium.worked_out, answer.premium.charged) == (0, 160)
        assert (answer.premium_override, answer.fee.charged) == (160, 25)
        assert (answer.total, answer.reason) == (185, "Agreed with the broker")
        assert answer.other is not None and answer.other.total == 185

    def test_what_was_charged_is_refunded_as_it_was_whatever_the_form_rounds_to_since(self) -> None:
        """Charged to the penny by a release before, and refunded so by one that shows pounds."""
        spec = FORM.model_dump(mode="json", by_alias=True)
        own = next(t for t in spec["schema"]["tables"] if t["name"] == "transaction_details")
        own["outputs"][0]["decimal_places"] = 0
        whole = FormSpec.model_validate(spec)
        term = [
            {"option": 1, "from": "2026-01-01", "premium_charged": 100.5, "fee_charged": 1.49},
            {"option": 2, "from": "2026-01-01", "premium_charged": 0.0, "fee_charged": 1.49},
        ]
        made = cancellation(term, on="2026-01-02", amounts={"fee": 0, "refund_fees": True})
        two_days = {"inception_date": "2026-01-01", "expiry_date": "2026-01-02"}
        made["haute_previous"]["inputs"]["quote_details"].update(two_days)

        entry = entry_of(whole, made)
        answer = work_out(entry, price_entry(entry, Pricer(rated, said))).answer

        # Half of 100.50, not of 101, and every penny of the fees.
        assert (answer.premium.charged, answer.fee.charged) == (-50.25, -2.98)
        assert answer.total == -53.23
        assert (answer.premium.before, answer.fee.before) == (100.5, 2.98)

    def test_a_refund_typed_as_it_was_charged_goes_back_as_typed(self) -> None:
        """Whatever the project shows since: some of the fees go back by typing them."""
        spec = FORM.model_dump(mode="json", by_alias=True)
        own = next(t for t in spec["schema"]["tables"] if t["name"] == "transaction_details")
        own["outputs"][0]["decimal_places"] = 0
        whole = FormSpec.model_validate(spec)
        term = [
            {"option": 1, "from": "2026-01-01", "premium_charged": 1234.56, "fee_charged": 40.5}
        ]

        def refunded(premium: str, fee: str) -> tuple[float | None, ...]:
            sheets = {"transaction_type": "cancellation", "effective_date": "2026-01-01"}
            typed = {"premium_override": premium, "override_reason": "All of it", "fee": fee}
            read = quote_request(whole, {"transaction_details": [{**sheets, **typed}]})
            made = {**cancellation(term, on="2026-01-01"), **read}
            entry = entry_of(whole, made)
            answer = work_out(entry, price_entry(entry, Pricer(rated, said))).answer
            return answer.premium_override, answer.premium.charged, answer.fee.charged, answer.total

        assert refunded("-1234.56", "-40.50") == (-1234.56, -1234.56, -40.5, -1275.06)
        # To no more places than it was charged to.
        assert refunded("-1234.5678", "-40.504") == (-1234.57, -1234.57, -40.5, -1275.07)
        # An MTA's, which gives nothing back that was charged before, to the places shown.
        change = quote_request(
            whole,
            {
                "transaction_details": [
                    {"transaction_type": "mta", "premium_override": "-100.56", "fee": "10.4"}
                ]
            },
        )
        assert change["transaction_details"]["premium_override"] == -101
        assert change["transaction_details"]["fee"] == 10

    @pytest.mark.parametrize(
        ("form", "days", "left", "refund"),
        [(ENDS_AT_START, 365, 184, -6049.32), (FORM, 366, 185, -6065.57)],
        ids=["the start of the expiry date", "the end of the expiry date"],
    )
    def test_a_year_to_the_same_date_is_365_days_where_cover_ends_as_the_last_one_starts(
        self, form: FormSpec, days: int, left: int, refund: float
    ) -> None:
        made = cancellation([BOUND], on="2026-07-01", amounts={"fee": 0})
        made["haute_previous"]["inputs"]["quote_details"]["expiry_date"] = "2027-01-01"

        answer = worked(made, form=form).answer

        assert (answer.days, answer.days_left) == (days, left)
        assert answer.premium.charged == refund

    def test_cancelled_from_inception_the_policy_costs_the_fees_or_nothing(self) -> None:
        """Dated by the tick, whatever date came with it."""
        change = worked(mta(FERRY, TUG, SECOND_TUG))
        made = cancellation([BOUND, saved(2, CHANGED, change)], amounts={"fee": 0})
        made["transaction_details"].update(
            cancelled_from_inception=True, effective_date="2026-11-01"
        )
        charged = 12100 + (change.charges.total or 0)

        def refunded() -> float | None:
            return worked(made).charges.total

        assert entry_of(FORM, made).details["effective_date"] == "2026-01-01"
        assert refunded() == pytest.approx(-charged + 100 + 25)
        made["transaction_details"]["refund_fees"] = True
        assert refunded() == pytest.approx(-charged)
        assert worked(made).answer.days_left == 365

        # The same day typed gives back the same.
        made["transaction_details"].update(
            cancelled_from_inception=False, effective_date="2026-01-01"
        )
        assert refunded() == pytest.approx(-charged)


#: A day before the MTA from 8 August, and the 183 days of the 365 left of the policy then.
EARLIER = "2026-07-02"
SEPTEMBER = "2026-09-01"
OSLO = [{"voyage": 1, "port": "Oslo", "days": 9}]


def dearer(request: Mapping[str, Any]) -> dict[str, Any]:
    """:func:`rated`, a tenth dearer with a voyage to Oslo."""
    answered = rated(request)
    if any(voyage["port"] == "Oslo" for voyage in request.get("voyages", [])):
        amounts = answered["transaction_details"]
        amounts["full_term_premium"] = round(amounts["full_term_premium"] * 1.1, 2)
    return answered


FIRE = [{"peril": "Fire", "excess": 5.0}]


def burning(request: Mapping[str, Any]) -> dict[str, Any]:
    """:func:`dearer`, and by 100 for each of the excess of a peril."""
    answered = dearer(request)
    excess = sum(peril.get("excess") or 0 for peril in request.get("perils", []))
    answered["transaction_details"]["full_term_premium"] += 100 * excess
    return answered


def before_another(*, overridden: bool = False, **typed: Any) -> dict[str, Any]:
    """An MTA from 2 July of the policy as one from 8 August, at that day's rates, left it with a
    second tug: it adds the voyage to Oslo, so from August the tug is dearer too."""
    bound = version(FERRY, TUG)["inputs"]
    second = version(FERRY, TUG, SECOND_TUG)["inputs"]
    second["quote_details"]["quote_option"] = 2
    second["transaction_details"] = {
        "transaction_type": "mta",
        "effective_date": CHANGED,
        "rates_basis": "Effective date",
        "rating_date": CHANGED,
    }
    previous = {
        "inputs": second,
        "charges": [
            BOUND,
            {
                "option": 2,
                "from": CHANGED,
                "full_term_before": 13200,
                "full_term_after": 16500,
                "premium_charged": 1320,
                "fee_charged": 25,
            },
        ],
        "versions": [
            {"option": 1, "from": "2026-01-01", "overridden": False, "inputs": bound},
            {"option": 2, "from": CHANGED, "overridden": overridden, "inputs": second},
        ],
    }
    made = mta(FERRY, TUG, SECOND_TUG, on=EARLIER, previous=previous, voyages=OSLO, **typed)
    made["quote_details"]["quote_option"] = 3
    return made


class TestAnMtaDatedBeforeAnother:
    """The sums in whatever order several are made are the store's (tests/test_quote_book_order.py),
    and the policy on each of their days ``tests/test_workbench_versions.py``'s."""

    def test_it_is_priced_on_its_own_day_and_the_later_one_without_it_and_beside_it(self) -> None:
        asked: list[tuple[int, int, int, str]] = []

        def price(request: Mapping[str, Any]) -> Mapping[str, Any]:
            assert "haute_previous" not in request
            option = request["quote_details"]["quote_option"]
            day = request["transaction_details"]["rating_date"]
            asked.append((option, len(request["vessels"]), len(request.get("voyages", [])), day))
            return dearer(request)

        answer = worked(before_another(), price).answer

        inception = "2026-01-01"
        assert asked == [
            # The policy as it now stands.
            (3, 3, 1, inception),
            # What it changes on its own day, before there was a second tug.
            (3, 2, 0, inception),
            (3, 2, 1, inception),
            # The later one as it was made, then with this one made first, on its own rates.
            (2, 2, 0, CHANGED),
            (2, 3, 0, CHANGED),
            (2, 2, 1, CHANGED),
            (2, 3, 1, CHANGED),
            # And at the rates it is not at, only its own.
            (3, 2, 0, EARLIER),
            (3, 2, 1, EARLIER),
        ]
        own, moved = round(1200 * 183 / 365, 2), round(330 * 146 / 365, 2)
        assert shown(answer.premium) == (12000, 16500, own + moved, own + moved)
        # The later one is on its own rates, so it does not start from what this one leaves.
        assert by_date(answer) == [
            QUOTE,
            (None, EARLIER, 12000, 13200, own, own),
            (2, CHANGED, 14520, 18150, moved, 1320 + moved),
        ]
        assert answer.total == own + moved + 25
        assert answer.other is not None
        assert answer.other.total == round(1320 * 183 / 365, 2) + moved + 25

    def test_one_dated_the_day_the_other_is_was_made_after_it_and_moves_nothing(self) -> None:
        asked: list[int] = []

        def price(request: Mapping[str, Any]) -> Mapping[str, Any]:
            asked.append(request["quote_details"]["quote_option"])
            return dearer(request)

        request = before_another()
        request["transaction_details"]["effective_date"] = CHANGED
        answer = worked(request, price).answer

        # As the policy now stands and as it stood, on the rates of each day.
        assert asked == [3] * 4
        assert shown(answer.premium) == (15000, 16500, 600, 600)
        assert by_date(answer) == [
            QUOTE,
            (2, CHANGED, 13200, 16500, 0, 1320),
            (None, CHANGED, 15000, 16500, 600, 600),
        ]

    def test_one_kept_before_an_index_was_numbered_is_priced_on_each_day_as_it_was_kept(
        self,
    ) -> None:
        """Every policy it is worked out on holds the vessels by the names it was kept with, so a
        pipeline that prices a line by its number charges for it what it did, a vessel holding its
        name alone among them."""
        spec = FORM.model_dump(mode="json", by_alias=True)
        [vessel] = [
            column
            for table in spec["schema"]["tables"]
            for column in table["inputs"]
            if column["name"] == "vessel"
        ]
        vessel["index"] = "numbered"
        since = FormSpec.model_validate(spec)
        named: list[str] = []

        def price(request: Mapping[str, Any]) -> Mapping[str, Any]:
            rows = request["vessels"]
            named.extend(row["vessel"] for row in rows)
            each = {"Ferry": 2, "Skiff": 7}
            worth = [row.get("worth", 10) * each.get(row["vessel"], 40) for row in rows]
            return dearer({**request, "vessels": [{"worth": each} for each in worth]})

        kept = before_another()
        bound, second = (each["inputs"] for each in kept["haute_previous"]["versions"])
        for inputs in (bound, second, kept):
            inputs["vessels"].append({"vessel": "Skiff"})

        answer = worked(kept, price, form=since).answer
        assert answer.premium.charged is not None
        assert answer == worked(kept, price).answer
        assert {*named} == {"Ferry", "Tug", "Second tug", "Skiff"}

    def test_the_later_ones_premium_typed_over_stays_as_it_was_agreed(self) -> None:
        asked: list[Mapping[str, Any]] = []

        def price(request: Mapping[str, Any]) -> Mapping[str, Any]:
            asked.append(request)
            return dearer(request)

        answer = worked(before_another(overridden=True), price).answer

        assert {request["quote_details"]["quote_option"] for request in asked} == {3}
        own = round(1200 * 183 / 365, 2)
        assert answer.premium.charged == own
        assert by_date(answer) == [
            QUOTE,
            (None, EARLIER, 12000, 13200, own, own),
            (2, CHANGED, None, None, 0, 1320),
        ]

    def test_one_typed_over_it_is_charged_in_place_of_all_of_it(self) -> None:
        amounts = {"premium_override": 50, "override_reason": "Agreed"}
        answer = worked(before_another(amounts=amounts), dearer).answer
        assert (answer.premium.worked_out, answer.premium.charged) == (733.64, 50)
        assert by_date(answer) == [
            QUOTE,
            (None, EARLIER, 12000, 13200, 50, 50),
            (2, CHANGED, 14520, 18150, 0, 1320),
        ]

    def test_a_later_one_that_cannot_be_priced_again_is_named_and_the_premium_typed(self) -> None:
        def price(request: Mapping[str, Any]) -> Mapping[str, Any]:
            if request["transaction_details"]["rating_date"] == CHANGED and "voyages" in request:
                raise ValueError("Oslo has no rate in August")
            return dearer(request)

        answer = worked(before_another(), price).answer

        assert shown(answer.premium) == (12000, 16500, None, None)
        assert answer.premium.why == "ABC-1/2: Oslo has no rate in August"
        assert answer.total is None
        assert by_date(answer) == [
            QUOTE,
            (None, EARLIER, 12000, 13200, None, None),
            (2, CHANGED, None, None, None, None),
        ]
        assert answer.other is not None
        assert (answer.other.total, answer.other.why) == (None, answer.premium.why)
        amounts = {"premium_override": 50, "override_reason": "Agreed"}
        typed = worked(before_another(amounts=amounts), price).answer
        assert typed.total == 75
        assert by_date(typed) == [
            QUOTE,
            (None, EARLIER, 12000, 13200, 50, 50),
            (2, CHANGED, None, None, 0, 1320),
        ]

    def test_the_other_rates_count_the_later_one_where_its_own_cannot_be_priced(self) -> None:
        """It is not priced for the MTA, whose charge there is no working out, and the charge on
        the other rates is not all there is without it."""

        def price(request: Mapping[str, Any]) -> Mapping[str, Any]:
            details = request["transaction_details"]
            on_inception = (details["effective_date"], details["rating_date"]) == (
                EARLIER,
                "2026-01-01",
            )
            if on_inception and not request.get("voyages"):
                raise ValueError("no rate of last year")
            return dearer(request)

        answer = worked(before_another(), price).answer

        assert (answer.total, answer.premium.why) == (None, "no rate of last year")
        assert answer.other is not None
        own, moved = round(1320 * 183 / 365, 2), round(330 * 146 / 365, 2)
        assert answer.other.total == pytest.approx(own + moved + 25)

    @pytest.mark.parametrize(
        ("later", "typed"),
        [
            # Hull, then three days to Oslo: the voyage to Leith gone elsewhere, or that one taken
            # off and another put on.
            ([("Hull", 5), ("Oslo", 3)], [("Hull", 5), ("Oslo", 6)]),
            # The two in each other's place, a day longer and two: in their order, as voyages of
            # one flag and cargo, each could as well be the other changed. Leith is taken off.
            ([("Hull", 6), ("Leith", 5)], [("Hull", 6)]),
        ],
        ids=["one", "both"],
    )
    def test_a_row_the_later_one_may_have_moved_and_changed_leaves_the_premium_typed(
        self, later: list[tuple[str, int]], typed: list[tuple[str, int]]
    ) -> None:
        def voyages(*rows: tuple[str, int]) -> list[dict[str, Any]]:
            alike = {"flag": "UK", "cargo": "Grain"}
            return [
                {"voyage": place, "port": port, "days": days, **alike}
                for place, (port, days) in enumerate(rows, 1)
            ]

        request = before_another()
        bound, second = (each["inputs"] for each in request["haute_previous"]["versions"])
        bound["voyages"] = voyages(("Leith", 3), ("Hull", 5))
        second["voyages"] = voyages(*later)
        request["voyages"] = voyages(*typed)

        answer = worked(request, dearer).answer

        why = "which rows of voyages an MTA changed cannot be told apart"
        assert (answer.premium.charged, answer.premium.why) == (None, why)
        assert answer.total is None

    def test_a_row_put_on_where_the_later_one_took_one_off_is_priced_above_it_and_below(
        self,
    ) -> None:
        """Nothing says which it was, so its premium is known only where both come to one."""

        def voyages(*rows: tuple[str, int]) -> list[dict[str, Any]]:
            return [{"voyage": n, "port": p, "days": d} for n, (p, d) in enumerate(rows, 1)]

        request = before_another()
        bound, second = (each["inputs"] for each in request["haute_previous"]["versions"])
        bound["voyages"] = voyages(("Leith", 3), ("Hull", 5), ("Kiel", 7))
        second["voyages"] = voyages(("Leith", 3), ("Kiel", 7))
        request["voyages"] = voyages(("Leith", 3), ("Oslo", 4), ("Kiel", 7))
        orders: list[list[str]] = []

        def priced(request: Mapping[str, Any]) -> dict[str, Any]:
            orders.append([voyage["port"] for voyage in request["voyages"]])
            return dearer(request)

        def by_number(request: Mapping[str, Any]) -> dict[str, Any]:
            answered = dearer(request)
            days = sum(voyage["voyage"] * voyage["days"] for voyage in request["voyages"])
            answered["transaction_details"]["full_term_premium"] += days
            return answered

        answer = worked(request, priced, compared=False).answer
        assert (answer.premium.why, answer.total is None) == (None, False)
        # Each at the rates of either MTA: from the day of the first it is the policy both change.
        above, below = ["Leith", "Oslo", "Hull", "Kiel"], ["Leith", "Hull", "Oslo", "Kiel"]
        assert (orders.count(above), orders.count(below)) == (2, 2)

        answer = worked(request, by_number, compared=False).answer
        why = "the order of the rows of voyages is not known"
        assert (answer.premium.charged, answer.premium.why) == (None, why)

    def test_rows_further_apart_than_a_sheet_takes_leave_the_premium_typed(self) -> None:
        request = before_another()
        for held in request["haute_previous"]["versions"]:
            held["inputs"]["voyages"] = [{"voyage": 10_002, "port": "Hull", "days": 3}]

        answer = worked(request, dearer).answer

        why = "voyages.voyage would create 10,001 empty rows in its numbered grid (limit 10,000)"
        assert (answer.premium.charged, answer.premium.why) == (None, why)
        assert answer.total is None

    @pytest.mark.parametrize(
        ("missing", "priced"),
        [
            # What it changes on its own day: neither of the two after it is priced.
            (EARLIER, [4] * 3),
            # The first of those: not the other.
            (CHANGED, [4] * 3 + [2] * 4),
            (SEPTEMBER, [4] * 3 + [2] * 4 + [3] * 4),
        ],
    )
    def test_no_more_are_priced_after_one_that_cannot_be(
        self, missing: str, priced: list[int]
    ) -> None:
        asked: list[int] = []

        def price(request: Mapping[str, Any]) -> Mapping[str, Any]:
            asked.append(request["quote_details"]["quote_option"])
            details = request["transaction_details"]
            if details["effective_date"] == missing and len(asked) > 1:
                raise ValueError("no rate that day")
            return dearer(request)

        request = before_another()
        request["quote_details"]["quote_option"] = 4
        held = request["haute_previous"]
        third = copy.deepcopy(held["inputs"])
        third["quote_details"]["quote_option"] = 3
        third["transaction_details"].update(effective_date=SEPTEMBER, rating_date=SEPTEMBER)
        held["versions"].append(
            {"option": 3, "from": SEPTEMBER, "overridden": False, "inputs": third}
        )
        held["charges"].append(
            {"option": 3, "from": SEPTEMBER, "premium_charged": 0, "fee_charged": 0}
        )
        held["inputs"] = third
        answer = worked(request, price, compared=False).answer

        assert asked == priced
        named = {EARLIER: "", CHANGED: "ABC-1/2: ", SEPTEMBER: "ABC-1/3: "}[missing]
        assert answer.premium.why == f"{named}no rate that day"
        # So what the term is charged is known of its quote alone, not of one it never got to.
        assert [line.total for line in answer.by_date] == [12000, None, None, None]

    def test_a_machine_too_busy_for_any_of_it_refuses_the_whole(self) -> None:
        def price(request: Mapping[str, Any]) -> Mapping[str, Any]:
            if request["transaction_details"]["rating_date"] == CHANGED:
                raise busy()
            return dearer(request)

        with pytest.raises(ExecutionAdmissionError):
            worked(before_another(), price)

    def test_it_is_never_charged_as_though_no_other_were_dated_after_it(self) -> None:
        """Neither by a request without the versions it is priced on, nor from a pricing that
        left the later one out."""
        request = before_another()
        entry = entry_of(FORM, request)
        with pytest.raises(ValueError, match="priced without them"):
            work_out(entry, Priced(dearer(entry.request), FullTerm(15000)))

        del request["haute_previous"]["versions"]
        with pytest.raises(WorkbenchInputError, match="haute_previous.versions is not given"):
            entry_of(FORM, request)
        # From the day the other does or after, it is made in order and needs none.
        request["transaction_details"]["effective_date"] = CHANGED
        assert shown(worked(request, dearer).answer.premium) == (15000, 16500, 600, 600)


def asking(
    price: Callable[[Mapping[str, Any]], Mapping[str, Any]],
) -> tuple[list[Mapping[str, Any]], Callable[[Mapping[str, Any]], Mapping[str, Any]]]:
    """*price*, and each request it is asked for."""
    asked: list[Mapping[str, Any]] = []

    def priced(request: Mapping[str, Any]) -> Mapping[str, Any]:
        asked.append(request)
        return price(request)

    return asked, priced


class TestWhatIsKnown:
    """What is priced, and not priced again, while an MTA is typed (:class:`KnownPremiums`)."""

    @pytest.mark.parametrize(
        ("typed", "price", "pricings"),
        [
            # Itself, what it changes, and both on the other rates; then itself on each. A save
            # compares no rates.
            ([mta(FERRY, TUG, SECOND_TUG), mta(FERRY, SECOND_TUG)], rated, (4, 2, 2)),
            # Itself, the policy before and after it on its day, the one after it without it and
            # with it made, and its own two on the other rates; then those it is made in.
            ([before_another(), before_another(perils=FIRE)], burning, (9, 5, 7)),
        ],
        ids=["last", "before another"],
    )
    def test_an_edit_prices_what_it_edits_and_a_save_all_it_is_worked_out_from(
        self,
        typed: list[dict[str, Any]],
        price: Callable[[Mapping[str, Any]], Mapping[str, Any]],
        pricings: tuple[int, int, int],
    ) -> None:
        asked, priced = asking(price)
        known = KnownPremiums()
        first, edited = typed

        for request, kept, times in zip(
            (first, edited, edited), (False, False, True), pricings, strict=True
        ):
            asked.clear()
            compared = not kept
            answer = worked(request, priced, known=known, compared=compared, kept=kept).answer
            assert len(asked) == times
            # What a pricing that knew nothing answers.
            assert answer == worked(request, price, compared=compared).answer
        assert worked(first, price).answer.total != worked(edited, price).answer.total

    @pytest.mark.parametrize("shown_first", [True, False])
    def test_a_save_charges_by_its_own_premiums_whatever_another_pricing_showed_before_a_rate_moved(
        self, shown_first: bool
    ) -> None:
        """A pipeline may read a rate from outside its request. Of the policy at 12,000 and at
        15,000 with the MTA, all a tenth dearer since, 3,300 is charged and never 4,500: by a
        save begun since they were shown, and by one begun before and priced after."""
        dear = 1.0

        def price(request: Mapping[str, Any]) -> Mapping[str, Any]:
            answered = rated(request)
            amounts = answered["transaction_details"]
            amounts["full_term_premium"] = round(amounts["full_term_premium"] * dear, 2)
            return answered

        known, request = KnownPremiums(), mta(FERRY, TUG, SECOND_TUG, on="2026-01-01")
        begun = None if shown_first else Pricer(price, said, known.afresh())
        assert worked(request, price, known=known).answer.premium.charged == 3000
        dear = 1.1
        entry, pricer = entry_of(FORM, request), begun or Pricer(price, said, known.afresh())
        saved = work_out(entry, price_entry(entry, pricer)).answer
        assert shown(saved.premium) == (13200, 16500, 3300, 3300)
        # What is shown next is of the same moment as what was saved.
        assert worked(request, price, known=known).answer.premium.charged == 3300

    def test_what_the_pipeline_does_not_take_makes_no_other_policy_of_it(self) -> None:
        """This one reads neither the day whose rates price it nor the voyages, so the MTA is
        priced as often as it is asked for and what it changes once."""

        def by_worth(request: Mapping[str, Any]) -> dict[str, Any]:
            worth = sum(vessel["worth"] for vessel in request["vessels"])
            return {"transaction_details": {"full_term_premium": worth}}

        asked, priced = asking(by_worth)
        known = KnownPremiums({"vessels"})
        for request, times in (
            (mta(FERRY, TUG, SECOND_TUG), 2),
            (mta(FERRY, TUG, SECOND_TUG, basis="Effective date", voyages=OSLO), 1),
            (mta(FERRY, SECOND_TUG), 1),
        ):
            asked.clear()
            answer = worked(request, priced, known=known).answer
            assert (len(asked), asked[0]["vessels"]) == (times, request["vessels"])
            assert answer == worked(request, by_worth).answer
            # On either day's rates it comes to the same.
            assert answer.other is not None and answer.other.total == answer.total

    def test_requests_are_one_that_hold_the_same_in_what_the_pipeline_takes(self) -> None:
        request = {
            "quote_details": {"quote_reference": "ABC-1", "quote_option": 2, **YEAR},
            "transaction_details": {"transaction_type": "mta", "rating_date": CHANGED},
            "vessels": [FERRY],
            "voyages": OSLO,
        }
        elsewhere = {**request, "voyages": [], "transaction_details": {"transaction_type": "mta"}}
        asked, priced = asking(lambda _: {"transaction_details": {"full_term_premium": len(asked)}})
        known, every = KnownPremiums({"vessels"}), KnownPremiums()

        # The pipeline is given the same of a column named without a value, and of no rows.
        named = {**request, "vessels": [{**FERRY, "laid_up": None}], "perils": []}
        for held in (known, every):
            held.keep(request, {"transaction_details": {"full_term_premium": 8000.0}})
            assert held.full_term(copy.deepcopy(request), priced) == FullTerm(8000.0)
            assert held.full_term(named, priced) == FullTerm(8000.0)
        assert known.full_term(elsewhere, priced) == FullTerm(8000.0)
        assert asked == []
        for times, other in enumerate(
            (
                {**request, "vessels": [{**FERRY, "worth": 8001.0}]},
                {**request, "vessels": [{**FERRY, "laid_up": False}]},
                {**request, "vessels": [FERRY, TUG]},
                {name: part for name, part in request.items() if name != "vessels"},
                # Another entry's, whose answer would be its own.
                {**request, "quote_details": {**request["quote_details"], "quote_option": 3}},
            ),
            1,
        ):
            assert known.full_term(other, priced) == FullTerm(times)
        # Where what is taken cannot be told, any of it may count.
        assert every.full_term(elsewhere, priced) == FullTerm(6)

    def test_what_could_not_be_priced_is_tried_again_and_the_rest_is_not(self) -> None:
        failures: list[Exception] = [ValueError("it took too long"), busy()]

        def price(request: Mapping[str, Any]) -> Mapping[str, Any]:
            if len(request["vessels"]) == 2 and failures:
                raise failures.pop(0)
            return rated(request)

        asked, priced = asking(price)
        known, request = KnownPremiums(), mta(FERRY, TUG, SECOND_TUG)

        def answer() -> EntryCharge:
            asked.clear()
            return worked(request, priced, known=known, compared=False).answer

        assert answer().premium.why == "it took too long"
        with pytest.raises(ExecutionAdmissionError):
            answer()
        assert (answer().total, len(asked)) == (1225, 2)
        assert (answer().total, len(asked)) == (1225, 1)

    def test_a_premium_is_shown_again_for_some_minutes(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A pipeline may read what day it is."""
        now = 0.0
        monkeypatch.setattr(_workbench_change, "time", SimpleNamespace(monotonic=lambda: now))
        asked, priced = asking(rated)
        known, request = KnownPremiums(), mta(FERRY, TUG, SECOND_TUG)

        for passed, times in ((0.0, 2), (599.0, 1), (601.0, 2)):
            now = passed
            asked.clear()
            worked(request, priced, known=known, compared=False)
            assert len(asked) == times


class TestWhatCannotBeWorkedOut:
    def test_old_details_that_cannot_be_priced_say_why_and_the_mta_is_priced(self) -> None:
        def price(request: Mapping[str, Any]) -> Mapping[str, Any]:
            if len(request["vessels"]) == 2:
                raise ValueError("no rate for a tug")
            return rated(request)

        answer = worked(mta(FERRY), price).answer
        assert shown(answer.premium) == (None, 8000, None, None)
        assert answer.premium.why == "no rate for a tug"
        assert answer.total is None
        assert answer.other is not None and answer.other.why == "no rate for a tug"

    def test_the_other_rates_failing_leaves_the_answer_as_it_is(self) -> None:
        def price(request: Mapping[str, Any]) -> Mapping[str, Any]:
            if request["transaction_details"]["rating_date"] == CHANGED:
                raise ValueError("no rates from July")
            return rated(request)

        answer = worked(mta(FERRY, TUG, SECOND_TUG), price).answer
        assert answer.total == 1225
        assert answer.other is not None
        assert (answer.other.total, answer.other.why) == (None, "no rates from July")

    def test_an_mta_that_cannot_be_priced_refuses_the_whole(self) -> None:
        def failing(request: Mapping[str, Any]) -> Mapping[str, Any]:
            raise ValueError("the pipeline failed")

        with pytest.raises(ValueError, match="the pipeline failed"):
            worked(mta(FERRY), failing)

    @pytest.mark.parametrize(
        "refused",
        [
            busy(),
            MemoryError("bad allocation"),
            OSError(errno.ENOMEM, "Cannot allocate memory"),
            _raised_from(ValueError("The table could not be read"), MemoryError("bad allocation")),
        ],
        ids=["busy", "native", "the-machine's", "wrapped"],
    )
    def test_memory_refused_is_never_said_to_be_the_premiums_and_prices_nothing_more(
        self, refused: Exception
    ) -> None:
        """Of what the MTA changes it refuses the whole, which can be asked for again, and of the
        other rates the comparison, for whoever asked for it to say beside the price."""
        request = mta(FERRY, TUG, SECOND_TUG)
        entry = entry_of(FORM, request)

        def pricing(day: str) -> tuple[list[Mapping[str, Any]], Pricer]:
            def price(request: Mapping[str, Any]) -> Mapping[str, Any]:
                if (len(request["vessels"]), request["transaction_details"]["rating_date"]) == (
                    2,
                    day,
                ):
                    raise refused
                return rated(request)

            asked, priced = asking(price)
            return asked, Pricer(priced, said)

        asked, pricer = pricing("2026-01-01")
        with pytest.raises(type(refused)):
            price_entry(entry, pricer)
        assert len(asked) == 2

        asked, pricer = pricing(CHANGED)
        assert work_out(entry, price_entry(entry, pricer)).answer.total == 1225
        with pytest.raises(type(refused)):
            compare_rates(entry_of(FORM, on_other_rates(request)), pricer, later=())
        assert len(asked) == 3

    @pytest.mark.parametrize(
        ("vessels", "why"),
        [
            (3, "the pipeline gave it no value"),
            (2, "the pipeline gave the old details no value for it"),
        ],
    )
    def test_a_premium_left_empty_works_out_nothing(self, vessels: int, why: str) -> None:
        def price(request: Mapping[str, Any]) -> Mapping[str, Any]:
            answered = rated(request)
            if len(request["vessels"]) == vessels:
                answered["transaction_details"]["full_term_premium"] = float("nan")
            return answered

        answer = worked(mta(FERRY, TUG, SECOND_TUG), price).answer
        assert (answer.premium.charged, answer.premium.why) == (None, why)
        assert (answer.fee.charged, answer.total) == (25, None)

    @pytest.mark.parametrize(
        ("on", "why"),
        [
            (None, "it has no effective date"),
            ("2025-12-31", "its effective date must be from 1 January 2026 to 31 December 2026"),
            ("2027-01-01", "its effective date must be from 1 January 2026 to 31 December 2026"),
        ],
    )
    def test_a_day_it_cannot_take_effect_on_is_said_and_the_details_are_still_priced(
        self, on: str | None, why: str
    ) -> None:
        answer = worked(mta(FERRY, on=on)).answer
        premium = answer.premium
        assert (premium.after is not None, premium.charged, premium.why) == (True, None, why)
        assert (answer.days, answer.other) == (None, None)
        assert by_date(answer) == [QUOTE, (None, None, None, premium.after, None, None)]

    def test_a_change_is_dated_to_the_last_day_covered(self) -> None:
        def why(form: FormSpec, on: str, **dates: str) -> str | None:
            request = mta(FERRY, on=on)
            request["haute_previous"]["inputs"]["quote_details"].update(dates)
            return worked(request, form=form).answer.premium.why

        held = "its effective date must be from 1 January 2026 to 30 December 2026"
        assert why(FORM, "2026-12-31") is None
        assert why(ENDS_AT_START, "2026-12-31") == held
        assert why(ENDS_AT_START, "2026-12-30") is None

        # A policy covering no day at all takes no change on any.
        assert why(FORM, "2026-01-01", expiry_date="2026-01-01") is None
        none = "the policy covers no days"
        assert why(ENDS_AT_START, "2026-01-01", expiry_date="2026-01-01") == none
        assert why(FORM, "2026-01-01", expiry_date="2025-12-31") == none

    def test_a_policy_covering_no_day_is_cancelled_from_inception_and_from_no_date(self) -> None:
        """As one bound for a day before its cover was said to end as that day starts."""
        made = cancellation([BOUND], on="2026-01-01", amounts={"fee": 0})
        made["haute_previous"]["inputs"]["quote_details"]["expiry_date"] = "2026-01-01"
        assert worked(made, form=ENDS_AT_START).answer.premium.why == "the policy covers no days"

        made["transaction_details"].update(cancelled_from_inception=True, refund_fees=True)
        answer = worked(made, form=ENDS_AT_START).answer
        assert (answer.premium.charged, answer.total) == (-12000, -12100)

    def test_an_entry_whose_amounts_do_not_count_leaves_each_refund_to_be_typed(self) -> None:
        answer = worked(cancellation([{"option": 1, "from": "2026-01-01"}])).answer
        assert answer.premium.why == "ABC-1/1 holds no amounts"
        assert (answer.premium.before, answer.fee.before) == (None, None)
        # The fees are kept until the box is ticked, so the cancellation's own is all there is.
        assert answer.fee.charged == 50

    def test_an_entry_whose_amounts_do_not_count_has_no_total_beside_an_mta(self) -> None:
        """What the MTA charges is known all the same, dated before the entry or after it."""
        unknown = {"option": 2, "from": CHANGED}
        after = mta(FERRY, TUG, SECOND_TUG, on=SEPTEMBER)
        after["haute_previous"]["charges"] = [BOUND, unknown]
        before = before_another()
        before["haute_previous"]["charges"][1] = unknown

        for request, place in ((after, 1), (before, 2)):
            answer = worked(request, dearer).answer
            totals = [line.total for line in answer.by_date]
            assert [at for at, total in enumerate(totals) if total is None] == [place]
            assert answer.premium.charged is not None


class TestWhatIsRefused:
    @pytest.mark.parametrize(
        ("change", "refusal"),
        [
            ({"transaction_details": {"transaction_type": "quote"}}, "is given and .* is 'quote'"),
            ({"haute_previous": None}, "'mta' and haute_previous is not given"),
            ({"haute_previous": 5}, "haute_previous: "),
            ({"haute_previous": {"inputs": {}}}, "haute_previous.charges: Field required"),
            (
                {"haute_previous": {"inputs": {}, "charges": [{"option": 1, "from": 5}]}},
                r"haute_previous.charges\[0\].from: ",
            ),
            (
                {
                    "haute_previous": {
                        "inputs": {},
                        "charges": [{"option": 1, "from": "2026-01-01", "premium_charged": 5}],
                    }
                },
                r"haute_previous.charges\[0\]: .*premium_charged and fee_charged together",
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

    @pytest.mark.parametrize("part", [5, "Ferry", [5], [FERRY, None], {}, None])
    def test_a_part_of_another_shape_is_left_as_it_came(self, part: Any) -> None:
        request = {**mta(previous=version(FERRY)), "vessels": part}
        assert entry_of(FORM, request).request["vessels"] == part
        previous = version(FERRY)
        previous["inputs"]["vessels"] = part
        assert entry_of(FORM, mta(FERRY, previous=previous)).request["vessels"] == [FERRY]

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
        assert self.sailed(["Leith", "Hull", "Oslo"], ports) == changed

    def sailed(
        self, before: list[str | None], after: list[str | None], days: int = 3
    ) -> list[tuple[str | None, str, Any]]:
        """What changed where the voyages to the ports *before*, all of as many *days*, are to
        those *after*: of each, its row, how, and what it holds now."""

        def voyages(ports: list[str | None]) -> list[dict[str, Any]]:
            return [
                {"voyage": number, "port": port, "days": days}
                for number, port in enumerate(ports, 1)
            ]

        previous = version(FERRY, TUG)
        previous["inputs"]["voyages"] = voyages(before)
        request = mta(FERRY, TUG, previous=previous, voyages=voyages(after))
        return [(row, how, now) for _, row, how, _, _, now in self.changed(request)]

    def test_a_row_made_like_those_below_it_is_the_one_changed(self) -> None:
        assert self.sailed(["Leith", "Hull", "Hull"], ["Hull"] * 3) == [("1", "changed", "Hull")]

    def test_a_row_that_fills_nothing_is_the_next_in_its_place(self) -> None:
        """It has nothing to share with what it became, 0 days being nothing two rows share."""
        ports = ["Leith", None, "Oslo"]
        assert self.sailed(ports, ["Leith", "Hull", "Oslo"], days=0) == [("2", "changed", "Hull")]


class TestNotices:
    @pytest.mark.parametrize("basis", ["Inception", "Effective date"])
    def test_an_mta_refunding_no_more_than_was_charged_says_nothing(self, basis: str) -> None:
        refund = worked(mta(FERRY, basis=basis)).answer
        assert (refund.premium.charged or 0) < 0
        assert refund.notices == []

    def test_a_refund_of_more_than_was_charged_and_a_cancellation_that_charges_are_said(
        self,
    ) -> None:
        typed = {"premium_override": -12000.01, "fee": -100}
        assert worked(mta(FERRY, TUG, amounts=typed)).answer.notices == [
            "This refunds more premium than was charged."
        ]
        # What goes back of the fees below nothing in the cancellation's own is told too.
        more = {"refund_fees": True, "fee": -0.01}
        assert worked(cancellation([BOUND], amounts=more)).answer.notices == [
            "This refunds more in fees than was charged."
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
    answer = work_out(entry, price_entry(entry, Pricer(rated, said))).answer
    assert (answer.total, answer.changed) == (0, [])
    assert date.fromisoformat(answer.rating_date or "") == date(2026, 1, 1)
