"""How an entry of the quotes is priced and what it charges: the one module that makes the
requests and the sums (specs/workbench).

Everything that prices an entry goes through here, given a way to price one request: the
underwriter app, Preview, the test quotes and the quote store. So all of them charge alike. A
request holds what is typed of its charges under ``transaction_details`` and the version of the
policy an MTA or a cancellation changes under ``haute_previous``; both are read here and neither
is sent to the pipeline, which prices one quote's details for the full term.

An MTA is priced twice on the rates it is at: itself, and the details it changes, which are its
own request with every input that version holds in place of the MTA's, but for
``transaction_details``, which is of the MTA and not of the policy. The two then differ by what the
underwriter changed of the policy and by nothing else (:meth:`Entry.request_of_old`). It is priced
twice more on the other rates, as its sheets would send it with those chosen, only to compare them
(:func:`compare_rates`), and whatever happens there is said beside them. A cancellation is not
priced. The sums are ``haute._workbench_charge``.
What a policy prices at for the full term is worked out once and kept (:class:`KnownPremiums`), so
an underwriter still typing an MTA waits for what they changed and not for the policy it changes;
what an entry is saved with is worked out from the premiums of its own pricing alone.

An MTA dated before one already made is charged as though it had been made before it: what it
changes is priced on the policy as it stood on its day, and what each later one changes, on that
one's own rates, both without it and with it made first (:class:`_Term`). The policy on each of
those days is rebuilt from the versions its term holds (``haute._workbench_versions``).
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from functools import cached_property
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from haute._cache import canonical_json
from haute._json_safe import to_json_safe
from haute._lru_cache import LRUCache
from haute._memory_errors import memory_error_in
from haute._workbench_charge import (
    Amounts,
    Change,
    Charges,
    Dates,
    FullTerm,
    LaterMta,
    Line,
    Period,
    TermCharge,
    amount_places,
    cancellation_charges,
    mta_charges,
    quote_charges,
    refund_places,
    rounded_amount,
    summed,
)
from haute._workbench_checks import in_period, period_text
from haute._workbench_differences import ChangedInput, changed_inputs
from haute._workbench_form import (
    CHANGE_NAMES,
    PREVIOUS_KEY,
    QUOTE_DETAILS_NAME,
    TRANSACTION_TYPE,
    VERSION_DETAILS,
    ChangedVersion,
    Day,
    FormSpec,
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
from haute._workbench_tables import holds_output, input_tables
from haute._workbench_transaction import (
    CHARGE_NAMES,
    EFFECTIVE_RATES,
    ENTRY_NAMES,
    FEE,
    FULL_TERM_PREMIUM,
    INCEPTION_RATES,
    OVERRIDE_REASON,
    PREMIUM_OVERRIDE,
    REFUND_FEES,
    TRANSACTION_NAME,
    RatesBasis,
    TransactionType,
    unread_on,
)
from haute._workbench_versions import UnknownPolicyError, Versions, unordered

#: Prices one request, as a deployed one is priced, and answers its typed document.
Price = Callable[[Mapping[str, Any]], Mapping[str, Any]]
#: What to say of a pricing that failed.
Said = Callable[[Exception], str]


def failure_text(exc: Exception) -> str:
    """Why a pricing failed, in its own words: what whoever builds the pipeline is told."""
    return str(getattr(exc, "message", None) or exc) or type(exc).__name__


@dataclass(frozen=True, slots=True)
class Entry:
    """An entry of the quotes as a request holds it, read for its pricing and its sums."""

    form: FormSpec
    kind: TransactionType
    #: The request as the pipeline reads it: without what is typed of its charges and without
    #: the version it changes, its ``transaction_details`` holding the day whose rates price it.
    request: Mapping[str, Any]
    #: What is typed on the entry: its fee, the premium over what Haute works out, whether the
    #: term's fees are refunded, and why the premium is typed over.
    fee: float | None = None
    override: float | None = None
    refund_fees: bool = False
    reason: str | None = None
    #: The version of the policy it changes; None for a new quote or a renewal.
    version: ChangedVersion | None = None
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

    @property
    def dated_after(self) -> tuple[int, ...]:
        """The places, among the versions of its term, of the MTAs that take effect after it, in
        the order they do: what an MTA dated before others moves the charges of. None for any
        other entry."""
        if self.kind != "mta" or self.version is None or isinstance(self.dates, str):
            return ()
        held, own = self.version.versions, self.dates.effective
        after = (place for place, each in enumerate(held) if each.effective > own)
        return tuple(sorted(after, key=lambda place: (held[place].effective, place)))

    def label(self, option: int) -> str:
        """What a message names an *option* of its policy, "ABC-1/2"."""
        return f"{self.details.get(self.form.reference)}/{option}"

    def request_of_old(self) -> Mapping[str, Any]:
        """The request that prices the details an MTA changes (:meth:`over`)."""
        assert self.version is not None
        return self.over(self.version.inputs)

    def over(self, policy: Mapping[str, Any]) -> Mapping[str, Any]:
        """The request that prices a *policy*'s inputs as an MTA is priced: its own, with every
        input that holds in place of the MTA's, but the details the app sets and the whole of
        ``transaction_details``, the project's columns among it, which are the MTA's. So a
        pipeline that prices on what the transaction is reads the same of it on both sides of a
        change, and an MTA that changes nothing of the policy charges no premium."""
        own = managed_details(self.form.reference)
        held = policy.get(QUOTE_DETAILS_NAME) or {}
        said = self.request.get(QUOTE_DETAILS_NAME) or {}
        return {
            **policy,
            QUOTE_DETAILS_NAME: {
                **{name: value for name, value in held.items() if name not in own},
                **{name: value for name, value in said.items() if name in own},
            },
            TRANSACTION_NAME: self.request.get(TRANSACTION_NAME) or {},
        }


def entry_of(form: FormSpec, request: Mapping[str, Any]) -> Entry:
    """*request*, a quote of *form*'s with what is typed of its charges and, on an MTA or a
    cancellation, the version it changes (:func:`haute._workbench_versions.entry_request`), read
    for its pricing: refused, naming the spot, when a part Haute reads does not fit, when what it
    says it is and the version do not go together, and when it names another day's rates than it is
    priced at. What the pipeline reads is left for the Workbench Input to refuse."""
    details: Mapping[str, Any] = entry_details(request)
    # Anything that is none of the three is the Workbench Input's to refuse.
    kind = entry_type(details.get(TRANSACTION_TYPE)) or "quote"
    version = _version_of(kind, request.get(PREVIOUS_KEY))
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
    sent = _details_alone(request)
    if QUOTE_DETAILS_NAME in request and all(isinstance(part, Mapping) for part in parts):
        said = {**details, "rating_date": day}
        sent[QUOTE_DETAILS_NAME] = {n: v for n, v in said.items() if n not in ENTRY_NAMES}
        sent[TRANSACTION_NAME] = {
            **{n: v for n, v in sent.get(TRANSACTION_NAME, {}).items() if n not in ENTRY_NAMES},
            **{n: said[n] for n in ENTRY_NAMES if n in said},
        }
    own = _typed_charge(form, kind, request)
    places = amount_places(form)
    if version is not None and kind == "cancellation":
        places = refund_places(
            places,
            (Amounts(held.premium_charged, held.fee_charged) for held in version.charges or ()),
        )

    def amount(name: str) -> float | None:
        return None if (value := own.get(name)) is None else rounded_amount(value, places)

    dates = "" if version is None else _dates(form, details)
    if (
        version is not None
        and not version.versions
        and isinstance(dates, Dates)
        and dated_before(kind, details, (held.effective for held in version.charges))
    ):
        raise WorkbenchInputError(
            f"{PREVIOUS_KEY}.versions is not given: an MTA dated before one already made is "
            "priced on each version of the policy"
        )
    return Entry(
        form=form,
        kind=kind,
        request=sent,
        fee=amount(FEE),
        override=amount(PREMIUM_OVERRIDE),
        refund_fees=own.get(REFUND_FEES) is True,
        reason=own.get(OVERRIDE_REASON),
        version=version,
        dates=dates,
    )


def _version_of(kind: TransactionType, given: Any) -> ChangedVersion | None:
    """The version an entry of *kind* changes, read from *given*, what its request holds, with its
    inputs as they are there: whoever made the request made both sides of the change alike
    (:func:`haute._workbench_versions.entry_request`), and so they are priced."""
    said = f"{TRANSACTION_NAME}.{TRANSACTION_TYPE}"
    if kind == "quote":
        if given is not None:
            raise WorkbenchInputError(
                f"{PREVIOUS_KEY} is given and {said} is 'quote': a new quote changes no version"
            )
        return None
    if given is None:
        raise WorkbenchInputError(
            f"{said} is {kind!r} and {PREVIOUS_KEY} is not given: {CHANGE_NAMES[kind]} charges "
            "for what it changes"
        )
    try:
        version = ChangedVersion.model_validate(given)
    except ValidationError as exc:
        first = exc.errors()[0]
        spot = "".join(
            f"[{part}]" if isinstance(part, int) else f".{part}" for part in first["loc"]
        )
        raise WorkbenchInputError(f"{PREVIOUS_KEY}{spot}: {first['msg']}") from None
    # As they were given: the model holds a number a browser would round as its text.
    version = version.model_copy(update={"inputs": given["inputs"]})
    for name in (QUOTE_DETAILS_NAME, TRANSACTION_NAME):
        held = version.inputs.get(name)
        if held is not None and not isinstance(held, Mapping):
            raise WorkbenchInputError(f"{PREVIOUS_KEY}.inputs.{name} is not an object")
    return version


def _typed_charge(
    form: FormSpec, kind: TransactionType, request: Mapping[str, Any]
) -> dict[str, Any]:
    """What *request* holds under ``transaction_details``, each value typed as its column, of the
    columns typed on an entry of *kind*: what it holds under any other is not read."""
    table = next(each for each in form.data_schema.tables if each.name == TRANSACTION_NAME)
    side = next(each for each in input_tables(form) if each.name == TRANSACTION_NAME)
    return {
        name: value
        for name, value in read_values(side, request.get(TRANSACTION_NAME)).items()
        if kind in (typed_on(table, name) or ())
    }


def _dates(form: FormSpec, details: Mapping[str, Any]) -> Dates | str:
    """The days a change whose details are *details* is worked out by, or why there are none: a
    day missing, or one its policy does not cover. Cancelled from inception a policy covers a day
    at least, as all of it goes back however few it covers since cover was said to end sooner."""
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
    inception, last = days["inception_date"], form.last_day(days["expiry_date"])
    period = Period(inception, max(inception, last) if from_inception(details) else last)
    effective = days["effective_date"]
    if period.days < 1:
        return "the policy covers no days"
    held = (period.inception.isoformat(), period.last.isoformat())
    if not in_period(effective.isoformat(), held):
        return f"its effective date {period_text(held)}"
    return Dates(period, effective)


def dated_before(kind: TransactionType, details: Mapping[str, Any], made: Iterable[date]) -> bool:
    """Whether a change, *kind*, whose details are *details* is an MTA that takes effect before one
    of those already *made*, by the days they do: one priced on each version of its term."""
    effective = _day(details.get("effective_date")) if kind == "mta" else None
    return effective is not None and any(day > effective for day in made)


def _day(value: object) -> date | None:
    """A day as a request holds it, its ISO text; None for none, and for what is no day, which
    the Workbench Input refuses."""
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


def _details_alone(request: Mapping[str, Any]) -> dict[str, Any]:
    """*request*, a quote's, as the pipeline prices its details and no change of them, without what
    is typed of its charges."""
    sent = {name: part for name, part in request.items() if name != PREVIOUS_KEY}
    held = sent.get(TRANSACTION_NAME)
    if isinstance(held, Mapping):
        sent[TRANSACTION_NAME] = {n: value for n, value in held.items() if n not in CHARGE_NAMES}
    return sent


# ── Pricing ───────────────────────────────────────────────────────────────

#: Why a pricing that did not end in the time there was, or that none was left for, gives nothing.
TOO_LONG = "it took too long"

#: How many premiums are kept, more than every underwriter at work on an MTA needs at once, and for
#: how many seconds one is shown again.
_KNOWN, _KNOWN_SECONDS = 4096, 600.0


class KnownPremiums:
    """What requests have priced at for the full term, kept so that none is priced again while an
    MTA is typed: most of what its charge is worked out from is the policy it changes, which no
    edit of it moves.

    Two requests are one to the pipeline when they hold the same in the tables it takes, *taken*
    (:func:`haute._workbench_nodes.tables_taken`; None when any table may count), and in
    ``quote_details``, whose identity every answer is given. Only the premium is kept, never an
    answer, which is the quote's own; only of a request that was priced, so one that failed, or
    that there was no time for, is tried again; and only for some minutes, as a pipeline may read
    more than its request, what day it is among it."""

    def __init__(self, taken: Iterable[str] | None = None) -> None:
        self._read = None if taken is None else frozenset({QUOTE_DETAILS_NAME, *taken})
        #: Each with when it was priced.
        self._held: LRUCache[str, tuple[float, FullTerm]] = LRUCache(max_size=_KNOWN)
        #: Where what is priced is kept: here, and where these were made to know none of
        #: (:meth:`afresh`).
        self._kept_in = [self._held]

    def afresh(self) -> KnownPremiums:
        """Ones that know none of these, for one pricing that is to go by its own premiums and no
        other's, whenever that other ran: a rate its pipeline reads elsewhere may have moved
        between the two. What it prices, these know too."""
        own = KnownPremiums(self._read)
        own._kept_in = [own._held, *self._kept_in]
        return own

    def full_term(self, request: Mapping[str, Any], price: Price) -> FullTerm:
        """What *request* prices at: as it is known, or as *price* answers it now."""
        kept = self._held.get(self._key(request))
        if kept is not None and time.monotonic() - kept[0] < _KNOWN_SECONDS:
            return kept[1]
        return self.keep(request, price(request))

    def keep(self, request: Mapping[str, Any], document: Mapping[str, Any]) -> FullTerm:
        """What *request* prices at, by the *document* that answered it just now, known from now."""
        key, premium = self._key(request), FullTerm(_priced(document).premium)
        priced = (time.monotonic(), premium)
        for held in self._kept_in:
            held.put(key, priced)
        return premium

    def _key(self, request: Mapping[str, Any]) -> str:
        read = {
            name: _filled(part)
            for name, part in request.items()
            if self._read is None or name in self._read
        }
        read = {name: part for name, part in read.items() if part not in ({}, [])}
        return hashlib.sha256(canonical_json(to_json_safe(read)).encode("utf-8")).hexdigest()


def _filled(part: Any) -> Any:
    """*part*, a table of a request, without the columns its rows hold nothing in, which the
    pipeline is given the same of whether a row names them or not."""
    if isinstance(part, list):
        return [_filled(row) for row in part]
    if isinstance(part, Mapping):
        return {name: value for name, value in part.items() if value is not None}
    return part


@dataclass(frozen=True, slots=True)
class Pricer:
    """How the requests an entry makes are priced."""

    price: Price
    #: What to say of one that failed.
    said: Said
    #: What is already known of them: for what is only shown, by any pricing of the last minutes,
    #: and for what an entry is saved with, by this one alone (:meth:`KnownPremiums.afresh`).
    known: KnownPremiums = field(default_factory=KnownPremiums)

    def full_term(self, request: Mapping[str, Any]) -> FullTerm:
        """What *request* prices at for the full term, or why it has no price: but memory refused
        it, by a machine too busy to price it among them, is raised, as nothing more should be
        priced after it and the whole can be asked for again."""
        try:
            return self.known.full_term(request, self.price)
        except Exception as exc:
            if memory_error_in(exc) is not None:
                raise
            return FullTerm(failed=self.said(exc))


@dataclass(frozen=True, slots=True)
class Priced:
    """An entry priced: the pipeline's answer, empty for a cancellation, and, for an MTA, what
    the details it changes price at."""

    document: Mapping[str, Any]
    old: FullTerm | None = None
    #: On an MTA dated before others, and on one priced only to compare its rates, in place of
    #: *old*: what it changes of the policy as it stood on its day; and what each of those others
    #: changes, without it and beside it, None where its own is not known, as they then are not
    #: priced.
    own: Change | None = None
    later: tuple[LaterMta, ...] | None = ()


def price_entry(entry: Entry, pricer: Pricer) -> Priced:
    """*entry* priced on the rates it is at: a cancellation not at all, and an MTA with what it
    changes, one dated before others on its own day and on theirs (:func:`pricings`)."""
    if entry.kind == "cancellation":
        return Priced({})
    *_, whole = pricings(entry, pricer)
    return whole


def pricings(entry: Entry, pricer: Pricer) -> Iterator[Priced]:
    """*entry*, a quote or an MTA, priced on the rates it is at: what is known of it each time more
    is, and the whole last, for whoever can wait no longer than some time to go by what there is.
    It is priced itself first, as its answer is what it keeps, and fails as that does. What it
    changes is known all at once, having taken :data:`TOO_LONG` until then; and what of that cannot
    be priced leaves the premium to be typed, saying why (:meth:`Pricer.full_term`)."""
    document = filled_on(entry.kind, pricer.price(entry.request))
    if entry.kind == "quote" or isinstance(entry.dates, str):
        yield Priced(document)
        return
    pricer.known.keep(entry.request, document)
    unknown = FullTerm(failed=TOO_LONG)
    if not entry.dated_after:
        yield Priced(document, unknown)
        yield Priced(document, pricer.full_term(entry.request_of_old()))
        return
    yield Priced(document, own=Change(unknown, unknown), later=None)
    term = _Term(entry, pricer)
    own = term.own()
    yield Priced(document, own=own, later=tuple(term.later()) if own.known else None)


class _Term:
    """The MTAs of a term, the last made of them, *entry*, dated before others: each priced as it
    changes the policy on its own day."""

    def __init__(self, entry: Entry, pricer: Pricer) -> None:
        assert entry.version is not None and isinstance(entry.dates, Dates)
        self._entry, self._pricer = entry, pricer
        self._made = entry.version.versions
        #: The place of the last made, and the day each takes effect, by the place of its version.
        self._last = len(self._made)
        self._days = {
            **{place: each.effective for place, each in enumerate(self._made) if place},
            self._last: entry.dates.effective,
        }

    @cached_property
    def _policy(self) -> Versions:
        """The versions of the term, the last made's among them."""
        held = [*(each.inputs for each in self._made), self._entry.request]
        return Versions(self._entry.form, held)

    def own(self) -> Change:
        """What the last made changes of the policy as it stood on its day."""
        return self._change(self._last, self._entry)

    def later(self) -> Iterator[LaterMta]:
        """What each MTA dated after it changes, without it and beside it: but one whose premium
        was typed over, which stays as it is. None is priced after one that cannot be, as the
        whole then cannot be worked out."""
        assert self._entry.version is not None
        # Any version of a term says whose policy it is and for what days.
        version = {"inputs": self._entry.version.inputs, "charges": []}
        for place in self._entry.dated_after:
            made = self._made[place]
            if made.overridden:
                continue
            entry = entry_of(self._entry.form, {**made.inputs, PREVIOUS_KEY: version})
            moved = LaterMta(
                made.option,
                self._entry.label(made.option),
                made.effective,
                without=self._change(place, entry, leaving=self._last),
                beside=self._change(place, entry),
            )
            yield moved
            if not (moved.without.known and moved.beside.known):
                return

    def _change(self, place: int, entry: Entry, leaving: int | None = None) -> Change:
        """What *entry*, the MTA at *place*, changes of the policy as those that take effect before
        it left that, but the one *leaving* it."""
        before = {
            other
            for other, day in self._days.items()
            if (day, other) < (self._days[place], place) and other != leaving
        }
        try:
            sides = [self._policy.readings(made) for made in (before, before | {place})]
        except UnknownPolicyError as exc:
            unknown = FullTerm(failed=str(exc))
            return Change(unknown, unknown)
        return Change(*(self._full_term(entry, side) for side in sides))

    def _full_term(self, entry: Entry, readings: Sequence[Mapping[str, Any]]) -> FullTerm:
        """What a policy prices at as *entry* is priced, *readings* being each order its rows can
        be in: the premium that all of them come to, and none where they come to more than one, as
        nothing says which it is."""
        first, *others = readings
        premium = self._pricer.full_term(entry.over(first))
        for policy in others:
            if premium.failed is not None:
                break
            priced = self._pricer.full_term(entry.over(policy))
            if priced.failed is None and priced != premium:
                moved = [
                    name for name in first if any(each[name] != first[name] for each in others)
                ]
                priced = FullTerm(failed=unordered(moved))
            premium = priced
        return premium


def filled_on(kind: TransactionType, document: Mapping[str, Any]) -> Mapping[str, Any]:
    """A pipeline's *document* without what it gives the columns of ``transaction_details`` it
    does not fill on an entry of *kind* (:func:`haute._workbench_transaction.unread_on`)."""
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


def on_rates(values: Mapping[str, Any], rates: RatesBasis) -> dict[str, Any]:
    """An MTA's *values*, typed into its sheets, with *rates* chosen on them."""
    rows = values.get(TRANSACTION_NAME) or [{}]
    return {**values, TRANSACTION_NAME: [{**row, "rates_basis": rates} for row in rows]}


def compare_rates(
    other: Entry, pricer: Pricer, *, later: tuple[LaterMta, ...] | None
) -> OtherRates:
    """What an MTA would charge in all on the rates it is not at (:attr:`Entry.compared`), or why
    that is not known: *other*, the entry its sheets send with those chosen (:func:`on_rates`), so
    what is compared is what choosing them charges, whatever they show and hide by it. It is only
    to compare, so what this raises, as it does where memory is refused it, is said beside the
    price by whoever asks. What the MTA moves the charge of each dated after it by is on that one's
    rates, so is the same: *later*, as :attr:`Priced.later` holds it, and priced here where it was
    not for want of what the MTA changes itself on the rates it is at."""
    if other.dated_after:
        term = _Term(other, pricer)
        own = term.own()
        if later is None and own.known:
            later = tuple(term.later())
    else:
        sides = (other.request_of_old(), other.request)
        own = Change(*(pricer.full_term(side) for side in sides))
    worked = _charges(other, Priced({}, own=own, later=later))
    return OtherRates(rates_basis=other.rates, total=worked.total, why=_why(worked))


def _why(worked: Charges) -> str | None:
    """Why *worked* come to no total: what cannot be worked out of them says."""
    return next((line.why for line in (worked.premium, worked.fee) if line.charged is None), None)


def _priced(document: Mapping[str, Any]) -> Amounts:
    """The premium and the fee a priced quote's *document* holds: a number that is not finite is
    none, as the quote store keeps it."""
    part = document.get(TRANSACTION_NAME)
    held = part if isinstance(part, Mapping) else {}
    premium, fee = (
        value if holds_output(value := held.get(name)) else None
        for name in (FULL_TERM_PREMIUM, FEE)
    )
    return Amounts(premium, fee)


# ── What it charges ───────────────────────────────────────────────────────


class ChargeLine(BaseModel):
    """What an entry charges of the premium, or of its fee."""

    model_config = ConfigDict(extra="forbid")

    #: The policy's full-term premium on an MTA's day before it, and what a cancellation's term has
    #: been charged so far; None for an MTA's fee, and where it is not known.
    before: float | None
    #: What the entry itself was priced at or had typed; None for a cancellation's premium.
    after: float | None
    #: What Haute works out, or why it cannot: on a cancellation, what it refunds.
    worked_out: float | None
    why: str | None
    #: What the entry charges: what was worked out, or typed over it, and a cancellation's own
    #: fee, ``after``, beside what it refunds.
    charged: float | None


class DatedPremium(BaseModel):
    """What the term an MTA is made in is charged of its premium from the day one of its entries
    took effect, with the MTA made: a line of the term in the order of its dates, which come to
    what it was charged so far and what the MTA charges."""

    model_config = ConfigDict(extra="forbid", serialize_by_alias=True, validate_by_name=True)

    #: The entry that took effect then; None for the MTA itself.
    option: int | None
    #: None while the MTA has no day it can take effect on.
    effective: Day | None = Field(alias="from")
    #: The policy's full-term premium on that day before the entry and after it: None before a
    #: new quote or a renewal, and where it is not known.
    before: float | None
    after: float | None
    #: What the MTA charges from that day, and what the term is charged from it in all: None while
    #: either is not known.
    charged: float | None
    total: float | None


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
    premium: ChargeLine
    #: The premium of the term with an MTA made, in the order of its dates: none for any other
    #: entry.
    by_date: list[DatedPremium] = Field(default_factory=list)
    #: What is typed over the premium worked out, and why.
    premium_override: float | None
    reason: str | None
    fee: ChargeLine
    total: float | None
    #: What the term was charged for each of its entries, to the version being changed.
    term: list[TermEntry]
    #: What an MTA would charge on the other rates; None where they were not priced.
    other: OtherRates | None
    #: The inputs an MTA changed.
    changed: list[ChangedInput]
    notices: list[str]


class ChargedAmounts(BaseModel):
    """What an entry charges, by the names of the columns of ``transaction_details`` that hold it
    (:data:`haute._workbench_transaction.WORKED_OUT`), each None where it is not known: what a page
    sends back of an :class:`EntryCharge` it showed."""

    model_config = ConfigDict(extra="forbid")

    premium_charged: float | None
    fee_charged: float | None
    total_charged: float | None


@dataclass(frozen=True, slots=True)
class Worked:
    """What an entry charges: the sums, and the answer that shows them."""

    charges: Charges
    answer: EntryCharge


def work_out(entry: Entry, priced: Priced, other: OtherRates | None = None) -> Worked:
    """What *entry*, *priced*, charges, beside what it would on the *other* rates."""
    worked = _charges(entry, priced)
    own = _own_amounts(entry, priced)
    before = Amounts()
    if entry.kind == "mta":
        before = Amounts(_change(entry, priced).before.amount)
    elif entry.kind == "cancellation":
        before = _so_far(_term(entry))
    dates = None if isinstance(entry.dates, str) else entry.dates
    changed = _changed(entry)
    answer = EntryCharge(
        kind=entry.kind,
        rates_basis=entry.rates if entry.kind == "mta" else None,
        rating_date=rating_date(entry.details),
        days=None if dates is None else dates.period.days,
        days_left=None if dates is None else dates.left,
        premium=_line(before.premium, own.premium, worked.premium),
        by_date=_by_date(entry, priced, worked),
        premium_override=entry.override,
        reason=entry.reason,
        fee=_line(before.fee, own.fee, worked.fee),
        total=worked.total,
        term=list(_term(entry)),
        other=other,
        changed=changed,
        notices=[],
    )
    answer.notices = notices_of(answer)
    return Worked(worked, answer)


def _line(before: float | None, after: float | None, line: Line) -> ChargeLine:
    return ChargeLine(
        before=before,
        after=after,
        worked_out=line.worked_out,
        why=line.why,
        charged=line.charged,
    )


def _change(entry: Entry, priced: Priced) -> Change:
    """What *entry*, an MTA, changes of the policy as it stood on its day, as it was *priced*."""
    if priced.own is not None:
        return priced.own
    if entry.dated_after:
        raise ValueError("an MTA dated before others was priced without them")
    return Change(priced.old or FullTerm(), FullTerm(_own_amounts(entry, priced).premium))


def _by_date(entry: Entry, priced: Priced, worked: Charges) -> list[DatedPremium]:
    """The premium of the term *entry*, an MTA, is made in, in the order of its dates, with what
    it charges, *worked* out from what was *priced*: none for any other entry. An MTA dated after
    it is shown as it was priced beside it, and one whose premium was typed over, which was not
    priced again, by what it charged alone."""
    if entry.kind != "mta":
        return []
    day = entry.dates.effective if isinstance(entry.dates, Dates) else None
    # A premium typed over is all from its own day, as what is made since takes it to be.
    laters = priced.later or ()
    own, moved = worked.premium.charged, [0.0] * len(laters)
    if entry.override is None and worked.parts:
        own, *moved = worked.parts
    beside = {
        later.option: (later.beside, None if own is None else each)
        for later, each in zip(laters, moved, strict=True)
    }
    unpriced = Change(FullTerm(), FullTerm()), None if own is None else 0.0
    lines = [_dated(None, day, _change(entry, priced), own, 0.0)]
    for place, held in enumerate(_term(entry)):
        # What a quote is priced at is what it charges.
        after = held.full_term_after if place else held.premium_charged
        change = Change(FullTerm(held.full_term_before), FullTerm(after))
        charged: float | None = 0.0
        if day is not None and held.effective > day:
            change, charged = beside.get(held.option, unpriced)
        lines.append(_dated(held.option, held.effective, change, charged, held.premium_charged))
    # Those of one day are in the order they were made, the MTA last.
    return sorted(lines, key=lambda line: (line.effective or date.max, line.option is None))


def _dated(
    option: int | None,
    effective: date | None,
    change: Change,
    charged: float | None,
    so_far: float | None,
) -> DatedPremium:
    known = charged is not None and so_far is not None
    return DatedPremium.model_validate(
        {
            "option": option,
            "from": effective,
            "before": change.before.amount,
            "after": change.after.amount,
            "charged": charged,
            "total": summed((so_far, charged)) if known else None,
        }
    )


def charged_amounts(answer: EntryCharge) -> ChargedAmounts:
    """What *answer* says the entry charges."""
    return ChargedAmounts(
        premium_charged=answer.premium.charged,
        fee_charged=answer.fee.charged,
        total_charged=answer.total,
    )


def _own_amounts(entry: Entry, priced: Priced) -> Amounts:
    """The premium and the fee *entry* has of its own: what the pipeline gave each it fills on
    such an entry, and what the underwriter typed as the fee of any other."""
    answered = _priced(priced.document)
    return answered if entry.kind == "quote" else Amounts(answered.premium, entry.fee)


def _charges(entry: Entry, priced: Priced) -> Charges:
    places = amount_places(entry.form)
    own = _own_amounts(entry, priced)
    if entry.kind == "quote":
        return quote_charges(own, places)
    if entry.kind == "mta":
        return mta_charges(
            _change(entry, priced),
            entry.dates,
            places,
            later=priced.later or (),
            fee=own.fee,
            override=entry.override,
        )
    return cancellation_charges(
        [_term_charge(entry, held) for held in _term(entry)],
        entry.dates,
        places,
        fee=own.fee,
        refund_fees=entry.refund_fees,
        override=entry.override,
    )


def _term(entry: Entry) -> list[TermEntry]:
    """What each bound and actioned entry of the term *entry* changes charged; none for a new
    quote or a renewal."""
    return [] if entry.version is None else entry.version.charges or []


def _term_charge(entry: Entry, held: TermEntry) -> TermCharge:
    """What *held* charged, as it did, never rounded again to the places the form running shows,
    which may be fewer since."""
    premium, fee = held.premium_charged, held.fee_charged
    return TermCharge(
        label=entry.label(held.option),
        effective=held.effective,
        charged=None if premium is None else Amounts(premium, fee),
    )


def _so_far(term: Sequence[TermEntry]) -> Amounts:
    """What *term* has been charged of the premium and in fees; neither known while the amounts of
    any entry of it do not count."""
    if any(held.premium_charged is None for held in term):
        return Amounts()
    return Amounts(
        summed(held.premium_charged for held in term), summed(held.fee_charged for held in term)
    )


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


def notices_of(answer: EntryCharge) -> list[str]:
    """What an underwriter is told of what a change charges, as *answer* says it, none of which
    stops anything. By its amounts alone, so one the history kept is told of as one priced now."""
    if answer.kind == "quote":
        return []
    notices: list[str] = []
    premium, fee = answer.premium.charged or 0.0, answer.fee.charged or 0.0
    so_far = _so_far(answer.term)
    for charge, paid, what in (
        (premium, so_far.premium, "premium"),
        (fee, so_far.fee, "in fees"),
    ):
        if charge < 0 and paid is not None and summed((paid, charge)) < 0:
            notices.append(f"This refunds more {what} than was charged.")
    if answer.kind == "cancellation" and (answer.total or 0) > 0:
        notices.append("This cancellation charges the customer.")
    return notices
