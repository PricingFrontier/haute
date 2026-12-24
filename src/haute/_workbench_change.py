"""How an entry of the quotes is priced and what it charges: the one module that makes the
requests and the sums (specs/workbench).

Everything that prices an entry goes through here, given a way to price one request: the
underwriter app, Preview, the test quotes and the quote store. So all of them charge alike. A
request holds what is typed of its charges under ``transaction_details`` and the version of the
policy an MTA or a cancellation changes under ``haute_previous``; both are read here and neither
is sent to the pipeline, which prices one quote's details for the full term.

An MTA is priced twice on the rates it is at: itself, and the details it changes, which are its
own request with every input that version holds in place of the MTA's. The two then differ by
what the underwriter changed and by nothing else (:meth:`Entry.request_of_old`). It is priced
twice more on the other rates only to compare them (:func:`compare_rates`), and whatever happens
there is said beside them. A cancellation is not priced. The sums are ``haute._workbench_charge``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from fractions import Fraction
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from haute._execution_admission import ExecutionAdmissionError
from haute._workbench_amounts import (
    EFFECTIVE_RATES,
    ENTRY_NAMES,
    INCEPTION_RATES,
    OVERRIDE_REASON,
    PREMIUM,
    REFUND_FEES,
    TOTAL_CHARGED,
    TRANSACTION_NAME,
    RatesBasis,
    TransactionType,
    charged_of,
    override_of,
    stem_of,
    unread_on,
)
from haute._workbench_charge import (
    Amounts,
    Change,
    Charges,
    Dates,
    Period,
    TermCharge,
    amount_fields,
    charges,
    rounded_amount,
)
from haute._workbench_checks import day_text, in_period, period_text
from haute._workbench_differences import ChangedInput, changed_inputs
from haute._workbench_form import (
    CHANGE_NAMES,
    PREVIOUS_KEY,
    QUOTE_DETAILS_NAME,
    TRANSACTION_TYPE,
    VERSION_DETAILS,
    FormSpec,
    PreviousVersion,
    TermEntry,
    as_dated,
    entry_details,
    entry_type,
    from_inception,
    managed_details,
    rating_date,
    typed_on,
)
from haute._workbench_input import WorkbenchInputError, rating_date_problem, read_values
from haute._workbench_tables import holds_output, input_tables, unplaced_problem

#: Prices one request, as a deployed one is priced, and answers its typed document.
Price = Callable[[Mapping[str, Any]], Mapping[str, Any]]
#: What to say of a pricing that failed.
Said = Callable[[Exception], str]


def failure_text(exc: Exception) -> str:
    """Why a pricing failed, in its own words: what whoever builds the pipeline is told."""
    return str(getattr(exc, "message", None) or exc) or type(exc).__name__


class EarlierVersionError(WorkbenchInputError):
    """A change of a version as an earlier Haute kept it, which holds no charges to work one out
    from: whoever priced it says how to make it again."""

    def __init__(self, kind: TransactionType) -> None:
        self.kind = kind
        super().__init__(
            f"{PREVIOUS_KEY} is as an earlier Haute kept it, without what the policy was charged: "
            "open it in the workbench's Preview, make it again the same way and save it"
        )


@dataclass(frozen=True, slots=True)
class Entry:
    """An entry of the quotes as a request holds it, read for its pricing and its sums."""

    form: FormSpec
    kind: TransactionType
    #: The request as the pipeline reads it: without what is typed of its charges and without
    #: the version it changes, its ``transaction_details`` holding the day whose rates price it.
    request: Mapping[str, Any]
    #: What is typed on the entry: the fields charged on it, over what Haute works out, whether
    #: the fees are refunded, and why anything is typed over.
    typed: Amounts = field(default_factory=dict)
    overrides: Amounts = field(default_factory=dict)
    refund_fees: bool = False
    reason: str | None = None
    #: The version of the policy it changes; None for a new quote or a renewal.
    version: PreviousVersion | None = None
    #: The days it is worked out by, or why there are none.
    dates: Dates | str = ""

    @property
    def details(self) -> Mapping[str, Any]:
        """What it says of itself (:func:`haute._workbench_form.entry_details`)."""
        return entry_details(self.request)

    @property
    def rates(self) -> RatesBasis:
        """The rates an MTA is at, inception's until it says otherwise."""
        chosen = self.details.get("rates_basis") == EFFECTIVE_RATES
        return EFFECTIVE_RATES if chosen else INCEPTION_RATES

    @property
    def compared(self) -> RatesBasis | None:
        """The rates an MTA is not at, to compare; None where they are the same day's, and for
        any other entry."""
        if self.kind != "mta" or isinstance(self.dates, str):
            return None
        if self.dates.effective == self.dates.period.inception:
            return None
        return INCEPTION_RATES if self.rates == EFFECTIVE_RATES else EFFECTIVE_RATES

    def at(self, rates: RatesBasis) -> Entry:
        """The entry on *rates*."""
        day = rating_date({**self.details, "rates_basis": rates})
        own = self.request.get(TRANSACTION_NAME) or {}
        return replace(
            self,
            request={
                **self.request,
                TRANSACTION_NAME: {**own, "rates_basis": rates, "rating_date": day},
            },
        )

    def request_of_old(self) -> Mapping[str, Any]:
        """The request that prices the details an MTA changes: its own, with every input the
        version holds in place of the MTA's, but what says what the change is, which is the
        MTA's."""
        assert self.version is not None
        own = managed_details(self.form.reference)
        held = self.version.inputs.get(QUOTE_DETAILS_NAME) or {}
        details = self.request.get(QUOTE_DETAILS_NAME) or {}
        return {
            **self.version.inputs,
            QUOTE_DETAILS_NAME: {
                **{name: value for name, value in held.items() if name not in own},
                **{name: value for name, value in details.items() if name in own},
            },
            TRANSACTION_NAME: self.request.get(TRANSACTION_NAME) or {},
        }


def entry_of(form: FormSpec, request: Mapping[str, Any]) -> Entry:
    """*request*, a quote of *form*'s with what is typed of its charges and, on an MTA or a
    cancellation, the version it changes, read for its pricing: refused, naming the spot, when a
    part Haute reads does not fit, when what it says it is and the version do not go together,
    and when it names another day's rates than it is priced at. What the pipeline reads is left
    for the Workbench Input to refuse."""
    details: Mapping[str, Any] = entry_details(request)
    # Anything that is none of the three is the Workbench Input's to refuse.
    kind = entry_type(details.get(TRANSACTION_TYPE)) or "new"
    version = _version_of(form, kind, request.get(PREVIOUS_KEY))
    if version is not None:
        # Every change takes these from the version it changes.
        held = entry_details(version.inputs)
        details = as_dated({**details, **{name: held.get(name) for name in VERSION_DETAILS}})
    day = rating_date(details)
    given = details.get("rating_date")
    if given is not None and given != day:
        raise WorkbenchInputError(rating_date_problem(given, day))
    # A part of another shape is the Workbench Input's to refuse, and is left as it came.
    parts = [request.get(name, {}) for name in (QUOTE_DETAILS_NAME, TRANSACTION_NAME)]
    sent = details_alone(request)
    if QUOTE_DETAILS_NAME in request and all(isinstance(part, Mapping) for part in parts):
        said = {**details, "rating_date": day}
        sent[QUOTE_DETAILS_NAME] = {n: v for n, v in said.items() if n not in ENTRY_NAMES}
        sent[TRANSACTION_NAME] = {n: said[n] for n in ENTRY_NAMES if n in said}
    own = _typed_amounts(form, kind, request)
    fields, places = amount_fields(form)
    named = {each.name for each in fields}

    def amounts(column_of: Callable[[str], str]) -> dict[str, float | None]:
        return {
            name: rounded_amount(value, places)
            for name in named
            if (value := own.get(column_of(name))) is not None
        }

    return Entry(
        form=form,
        kind=kind,
        request=sent,
        typed=amounts(lambda name: name),
        overrides=amounts(override_of),
        refund_fees=own.get(REFUND_FEES) is True,
        reason=own.get(OVERRIDE_REASON),
        version=version,
        dates="" if version is None else _dates(details, version),
    )


def _version_of(form: FormSpec, kind: TransactionType, given: Any) -> PreviousVersion | None:
    """The version an entry of *kind* changes, read from *given*, what its request holds."""
    said = f"{TRANSACTION_NAME}.{TRANSACTION_TYPE}"
    if kind == "new":
        if given is not None:
            raise WorkbenchInputError(
                f"{PREVIOUS_KEY} is given and {said} is 'new': a new quote changes no version"
            )
        return None
    if given is None:
        raise WorkbenchInputError(
            f"{said} is {kind!r} and {PREVIOUS_KEY} is not given: {CHANGE_NAMES[kind]} charges "
            "for what it changes"
        )
    try:
        version = PreviousVersion.model_validate(given)
    except ValidationError as exc:
        first = exc.errors()[0]
        spot = "".join(
            f"[{part}]" if isinstance(part, int) else f".{part}" for part in first["loc"]
        )
        raise WorkbenchInputError(f"{PREVIOUS_KEY}{spot}: {first['msg']}") from None
    if version.charges is None:
        raise EarlierVersionError(kind)
    # As they were given: the model holds a number a browser would round as its text.
    version = version.model_copy(update={"inputs": given["inputs"]})
    for name in (QUOTE_DETAILS_NAME, TRANSACTION_NAME):
        held = version.inputs.get(name)
        if held is not None and not isinstance(held, Mapping):
            raise WorkbenchInputError(f"{PREVIOUS_KEY}.inputs.{name} is not an object")
    unplaced = unplaced_problem(form, version.inputs)
    if unplaced is not None:
        raise WorkbenchInputError(f"The change cannot be priced: {unplaced}.")
    return version


def _typed_amounts(
    form: FormSpec, kind: TransactionType, request: Mapping[str, Any]
) -> dict[str, Any]:
    """What *request* holds under ``transaction_details``, each value typed as its column, of the
    columns typed on an entry of *kind*: what it holds under any other is not read."""
    table = next((each for each in form.data_schema.tables if each.name == TRANSACTION_NAME), None)
    side = next((each for each in input_tables(form) if each.name == TRANSACTION_NAME), None)
    if table is None or side is None:
        return {}
    return {
        name: value
        for name, value in read_values(side, request.get(TRANSACTION_NAME)).items()
        if kind in (typed_on(table, name) or ())
    }


def _dates(details: Mapping[str, Any], version: PreviousVersion) -> Dates | str:
    """The days a change of *version* whose details are *details* is worked out by, or
    why there are none: a day missing, or one the change cannot take effect on."""
    days: dict[str, date] = {}
    for name, said in (
        ("inception_date", "the policy has no inception date"),
        ("expiry_date", "the policy has no expiry date"),
        ("effective_date", "it has no effective date"),
    ):
        day = _day(details.get(name))
        if day is None:
            return said
        days[name] = day
    period = Period(days["inception_date"], days["expiry_date"])
    effective = days["effective_date"]
    if period.days < 1:
        return "the policy expires before it begins"
    # Cancelled from inception it goes back before every change made since, as no other does.
    earliest = None if from_inception(details) else version.earliest
    first = max(period.inception, earliest or period.inception)
    held = (first.isoformat(), period.expiry.isoformat())
    if not in_period(effective.isoformat(), held):
        return f"its effective date {period_text(held)}"
    return Dates(period, effective)


def _day(value: object) -> date | None:
    """A day as a request holds it, its ISO text; None for none, and for what is no day, which
    the Workbench Input refuses."""
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


def details_alone(request: Mapping[str, Any]) -> dict[str, Any]:
    """*request*, a quote's, as the pipeline prices its details and no change of them, without what
    is typed of its charges: what an amendment is warned by, as it changes the wording of an entry
    and nothing it charges."""
    sent = {name: part for name, part in request.items() if name != PREVIOUS_KEY}
    held = sent.get(TRANSACTION_NAME)
    if isinstance(held, Mapping):
        sent[TRANSACTION_NAME] = {n: value for n, value in held.items() if n in ENTRY_NAMES}
    return sent


# ── Pricing ───────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class Old:
    """What the details an MTA changes price at for the full term, on the MTA's rates, or why
    they could not be priced."""

    amounts: Amounts = field(default_factory=dict)
    failed: str | None = None


@dataclass(frozen=True, slots=True)
class Priced:
    """An entry priced: the pipeline's answer, empty for a cancellation, and, for an MTA, what
    the details it changes price at."""

    document: Mapping[str, Any]
    old: Old | None = None


def price_entry(entry: Entry, price: Price, said: Said) -> Priced:
    """*entry* priced on the rates it is at: a cancellation not at all, and an MTA twice. One
    that cannot be priced itself fails as *price* does; the old details that cannot be leave
    what they were for to be typed, saying why, as *said* words it, unless the machine was too
    busy, when the whole can be asked for again."""
    if entry.kind == "cancellation":
        return Priced({})
    document = filled_on(entry.kind, price(entry.request))
    if entry.kind == "new" or isinstance(entry.dates, str):
        return Priced(document)
    try:
        answered = price(entry.request_of_old())
    except ExecutionAdmissionError:
        raise
    except Exception as exc:
        return Priced(document, Old(failed=said(exc)))
    return Priced(document, Old(_outputs(answered)))


def filled_on(kind: TransactionType, document: Mapping[str, Any]) -> Mapping[str, Any]:
    """A pipeline's *document* without what it gives the columns of ``transaction_details`` it
    does not fill on an entry of *kind* (:func:`haute._workbench_amounts.unread_on`)."""
    part, unread = document.get(TRANSACTION_NAME), unread_on(kind)
    if not isinstance(part, Mapping) or not unread & part.keys():
        return document
    return {**document, TRANSACTION_NAME: {n: v for n, v in part.items() if n not in unread}}


class OtherRates(BaseModel):
    """What an MTA would charge in all on the rates it is not at, or why that is not known."""

    model_config = ConfigDict(extra="forbid")

    rates_basis: RatesBasis
    total: float | None
    why: str | None


def compare_rates(entry: Entry, price: Price, said: Said) -> OtherRates | None:
    """What *entry* would charge in all on the rates it is not at, only to compare: whatever
    stops it is said, and stops nothing else. None where there are no others."""
    rates = entry.compared
    if rates is None:
        return None
    try:
        other = entry.at(rates)
        worked = _charges(other, price_entry(other, price, said))
    except Exception as exc:
        return OtherRates(rates_basis=rates, total=None, why=said(exc))
    return OtherRates(rates_basis=rates, total=worked.total, why=_why(worked))


def _why(worked: Charges) -> str | None:
    """Why *worked* come to no total: the first field in it that has no charge says."""
    if worked.total is not None:
        return None
    return next((line.why for line in worked.lines if line.in_total and line.charged is None), None)


def _outputs(document: Mapping[str, Any]) -> Amounts:
    """What a priced quote's *document* holds of ``transaction_details``: a number that is not
    finite is none, as the quote store keeps it."""
    held = document.get(TRANSACTION_NAME)
    if not isinstance(held, Mapping):
        return {}
    return {name: value if holds_output(value) else None for name, value in held.items()}


# ── What it charges ───────────────────────────────────────────────────────


class ChargeLine(BaseModel):
    """What an entry charges for one field of ``transaction_details``."""

    model_config = ConfigDict(extra="forbid")

    field: str
    #: An MTA's old amount for the full term, and what a cancellation's term has been charged so
    #: far; None for a field charged once on an MTA, and where it is not known.
    before: float | None
    #: What the entry itself was priced at or had typed; None where it has no amount of its own.
    after: float | None
    #: What Haute works out, or why it cannot: on a cancellation, what it refunds.
    worked_out: float | None
    why: str | None
    #: What is typed over what was worked out.
    override: float | None
    #: What the entry charges: what was worked out, or typed over it, and on a cancellation
    #: ``after``, its own amount, beside that.
    charged: float | None
    in_total: bool


class EntryCharge(BaseModel):
    """What an entry charges and what that was worked out from: a pricing answers it, and the
    history keeps it of each save."""

    model_config = ConfigDict(extra="forbid", serialize_by_alias=True)

    kind: TransactionType
    #: An MTA's rates; None for any other entry.
    rates_basis: RatesBasis | None
    rating_date: str | None
    #: The policy's days and those left when the change takes effect; None where there are none.
    days: int | None
    days_left: int | None
    lines: list[ChargeLine]
    total: float | None
    reason: str | None
    #: What each bound and actioned entry of the term charged, to the version being changed.
    term: list[TermEntry]
    #: What an MTA would charge on the other rates; None where they were not priced.
    other: OtherRates | None
    #: The inputs an MTA changed.
    changed: list[ChangedInput]
    notices: list[str]


@dataclass(frozen=True, slots=True)
class Worked:
    """What an entry charges: the sums, and the answer that shows them."""

    charges: Charges
    answer: EntryCharge


def work_out(entry: Entry, priced: Priced, other: OtherRates | None = None) -> Worked:
    """What *entry*, *priced*, charges, beside what it would on the *other* rates."""
    worked = _charges(entry, priced)
    own = _own_amounts(entry, priced)
    old = {} if priced.old is None else priced.old.amounts
    term = (entry.version.charges if entry.version is not None else None) or []
    fields, _ = amount_fields(entry.form)
    lines = []
    for each, line in zip(fields, worked.lines, strict=True):
        if entry.kind == "cancellation":
            before = _so_far(term, each.name)
        else:
            before = old.get(each.name) if each.charge.charged == "term" else None
        lines.append(
            ChargeLine(
                field=line.name,
                before=before,
                after=own.get(line.name) if each.charge.on_entry(entry.kind) else None,
                worked_out=line.worked_out,
                why=line.why,
                override=line.override,
                charged=line.charged,
                in_total=line.in_total,
            )
        )
    changed = _changed(entry)
    dates = None if isinstance(entry.dates, str) else entry.dates
    answer = EntryCharge(
        kind=entry.kind,
        rates_basis=entry.rates if entry.kind == "mta" else None,
        rating_date=rating_date(entry.details),
        days=None if dates is None else dates.period.days,
        days_left=None if dates is None else dates.left,
        lines=lines,
        total=worked.total,
        reason=entry.reason,
        term=list(term),
        other=other,
        changed=changed,
        notices=_notices(entry, worked, old, changed),
    )
    return Worked(worked, answer)


def charged_amounts(answer: EntryCharge) -> dict[str, float | None]:
    """What *answer* says the entry charges, by the names of the columns that hold it."""
    return {
        **{charged_of(line.field): line.charged for line in answer.lines},
        TOTAL_CHARGED: answer.total,
    }


def _own_amounts(entry: Entry, priced: Priced) -> dict[str, float | None]:
    """The amount of its own each field of *entry* has: what the pipeline gave one it fills on
    such an entry, and what the underwriter typed of any other."""
    answered = _outputs(priced.document)
    return {
        each.name: (answered if entry.kind in each.priced else entry.typed).get(each.name)
        for each in amount_fields(entry.form)[0]
    }


def _charges(entry: Entry, priced: Priced) -> Charges:
    fields, places = amount_fields(entry.form)
    amounts = _own_amounts(entry, priced)
    if entry.version is None:
        return charges(fields, places, amounts)
    change = Change(
        kind=entry.kind,
        dates=entry.dates,
        term=[_term_charge(entry, held, places) for held in entry.version.charges or []],
        old={} if priced.old is None else priced.old.amounts,
        old_failed=None if priced.old is None else priced.old.failed,
        refund_fees=entry.refund_fees,
    )
    return charges(fields, places, amounts, change=change, overrides=entry.overrides)


def _term_charge(entry: Entry, held: TermEntry, places: int) -> TermCharge:
    reference = entry.details.get(entry.form.reference)
    return TermCharge(
        label=f"{reference}/{held.option}",
        effective=held.effective,
        counted=None if held.counted is None else tuple(held.counted),
        # As they were charged, rounded; one written by hand is rounded as it is read.
        amounts={
            name: None if amount is None else rounded_amount(amount, places)
            for name, amount in (held.amounts or {}).items()
        },
    )


def _so_far(term: list[TermEntry], name: str) -> float | None:
    """What *term*'s entries have charged for the field *name* in all; None while the amounts of
    any of them do not count."""
    if any(held.amounts is None for held in term):
        return None
    return float(_sum(term, name))


def _sum(term: list[TermEntry], name: str) -> Fraction:
    amounts = (amount for held in term if (amount := (held.amounts or {}).get(name)))
    return sum((Fraction(repr(amount)) for amount in amounts), Fraction())


def _changed(entry: Entry) -> list[ChangedInput]:
    """The inputs an MTA changed of the version it changes; none for any other entry."""
    if entry.kind != "mta" or entry.version is None:
        return []
    return changed_inputs(
        entry.form,
        entry.version.inputs,
        entry.request,
        leaving=managed_details(entry.form.reference),
    )


def _notices(entry: Entry, worked: Charges, old: Amounts, changed: list[ChangedInput]) -> list[str]:
    """What an underwriter is told of a change's charge, none of which stops anything."""
    if entry.version is None:
        return []
    fields, places = amount_fields(entry.form)
    notices: list[str] = []

    def said(amount: float) -> str:
        return f"{amount:,.0f}" if float(amount).is_integer() else f"{amount:,.{places}f}"

    held = entry_details(entry.version.inputs)
    same_day = (held.get("rating_date") or rating_date(held)) == rating_date(entry.details)
    for each in fields:
        was, now = (entry.version.priced or {}).get(each.name), old.get(each.name)
        if each.charge.charged != "term" or not same_day or was is None or now is None:
            continue
        if now != was:
            what = (
                "The old details now price"
                if each.name == PREMIUM
                else f"The old details' {_words(each.name)} now prices"
            )
            were = "were" if each.name == PREMIUM else "was"
            notices.append(
                f"{what} at {said(now)}, and {were} priced at {said(was)}. The charge may not "
                "be what was paid."
            )
    by_name = {line.name: line for line in worked.lines}
    premium = by_name[PREMIUM].charged
    if (
        entry.compared is not None
        and entry.rates == EFFECTIVE_RATES
        and ((premium or 0) < 0 or any(each.change == "removed" for each in changed))
        and not isinstance(entry.dates, str)
    ):
        day = day_text(entry.dates.effective.isoformat())
        notices.append(f"What is taken off is refunded at {day}'s rates, not at what was paid.")
    term = entry.version.charges or []
    if all(charge.amounts is not None for charge in term):
        notices.extend(
            f"This refunds more {_words(line.name)} than was charged."
            for line in worked.lines
            if line.settled is not None
            and line.settled < 0
            and _sum(term, line.name) + Fraction(repr(line.settled)) < 0
        )
    if entry.kind == "cancellation" and (worked.total or 0) > 0:
        notices.append("This cancellation charges the customer.")
    return notices


def _words(name: str) -> str:
    """What the field *name* charges, as a sentence says it: ``survey_fee`` as "survey fee", and
    the full-term premium's as "premium", as the columns made for it are named."""
    return " ".join(stem_of(name).split("_")).strip()
