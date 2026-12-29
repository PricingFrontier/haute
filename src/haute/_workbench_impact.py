"""Impact on saved quotes: ``haute app impact`` (specs/workbench, Control flow 36).

Before production is approved, the workbench's CI prices a sample of the quotes production
keeps on both apps, the release staging runs and the release production runs, and compares
the answers on the output fields the two releases share, for whoever approves production. It
changes nothing: production's quotes are listed and opened, and each one's values, with the
version of the policy a change is made of, are priced through the apps' own routes (a pricing
saves nothing), what each charges compared with its tables, signed in as the CI service principal
``haute app rollout`` signs in as. Staging is given a quote as its own form would open it from
production's store (:class:`_Opening`). A price that moves never fails the run; staging failing on
a quote production prices does, once the report is written.

The apps are reached through :class:`AppReader`, which
:class:`~haute._workbench_rollout.AzureContainerApps` implements, and their routes through
:func:`~haute._workbench_rollout.fetch` and :func:`~haute._workbench_rollout.post`, so every
step is tested against fakes of both.
"""

from __future__ import annotations

import json
import math
import re
import urllib.parse
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, TypeGuard

from haute import _workbench_rollout as rollouts
from haute._workbench_compare import (
    Move,
    SharedFields,
    compare_charges,
    compare_quote,
    is_number,
    shared_fields,
)
from haute._workbench_config import WorkbenchError
from haute._workbench_form import (
    QUOTE_DETAILS_NAME,
    TRANSACTION_TYPE,
    RawIndex,
    SchemaColumn,
    SchemaTable,
    entry_details,
    entry_type,
    raw_index,
    raw_reference,
    raw_tables,
)
from haute._workbench_rollout import (
    CLOCK,
    RECORD_TAGS,
    AppState,
    Clock,
    Fetch,
    HttpAnswer,
    Post,
)
from haute._workbench_tables import RowGapsError, numbered_places
from haute._workbench_transaction import FEE_CHARGED, PREMIUM_CHARGED, TOTAL_CHARGED

#: The whole run, every request and wait included.
IMPACT_TIMEOUT_SECONDS = 600
#: How long an app's first answer of a run is asked for while it goes unanswered: an app
#: its host has scaled to nothing starts as it is asked, and takes longer than one request
#: has, its host answering nothing, or a 502 or 503, meanwhile.
START_TIMEOUT_SECONDS = 300
#: The quotes priced unless ``--sample`` says otherwise, and the most it takes.
DEFAULT_SAMPLE = 100
MAX_SAMPLE = 1_000
#: Tries of a request a busy app answers 503, the first included.
BUSY_TRIES = 3
#: The report, in the working directory.
REPORT_FILE = "impact_report.md"
#: A pricing request's bound: longer than the app's own 60 seconds on a pricing
#: (``haute._workbench_app.PRICE_TIMEOUT_SECONDS``), so the app's 504 comes first.
PRICE_REQUEST_SECONDS = 75
#: The tag whose absence says production was never rolled out: there is no baseline.
RELEASE_TAG = RECORD_TAGS["release"]

#: Answers that say an app, not a quote, is failing, which stop the run: no answer, a
#: sign-in refused, a release other than the one the run read, or still busy or closed after
#: its tries; and any redirect, which is the host sending the request to its sign-in.
_APP_FAILURES = frozenset({0, 401, 403, 409, 503})
#: What an app's answer to one quote means, said without the app's own words.
_QUOTE_FAILURES: Mapping[int, str] = {
    413: "the quote is larger than the app takes",
    422: "the release refuses the quote's values",
    500: "the pipeline failed on the quote",
    504: "pricing the quote took too long",
    507: "the quote needed more memory than the app has",
}

#: An incident as an app names one, the one part of its answer to a failed quote said.
_INCIDENT = re.compile(r"[0-9a-f]{12}")
#: The most quotes the quotes route lists in one page.
_PAGE_LIMIT = 200
#: The wait before a busy app is asked again: its ``Retry-After``, five seconds without one,
#: ten at most.
_BUSY_WAIT_SECONDS = 5.0
_MAX_BUSY_WAIT_SECONDS = 10.0

Verdict = Literal["compared", "same_release", "no_baseline", "stopped"]
Outcome = Literal[
    "moved",
    "unchanged",
    "no_longer_compares",
    "refused",
    "failed",
    "baseline_failed",
    "not_compared",
]


class ImpactError(WorkbenchError):
    """An app the impact cannot reach or use: what failed, naming the environment."""


class AppReader(Protocol):
    """A hosted app as the impact reads it: its state on the host and a token to sign in."""

    def state(self) -> AppState: ...

    def token(self, client_id: str) -> str: ...


@dataclass(frozen=True, slots=True)
class Side:
    """An app as the impact reaches it: its environment, address, token, the release recorded
    on it, the release it answers and its form revision, and its form."""

    environment: str
    address: str
    token: str
    release: str
    form_revision: str
    form: Mapping[str, Any]
    commit: str | None = None

    def url(self, path: str) -> str:
        return f"https://{self.address}{path}"

    def signed(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}


@dataclass(frozen=True, slots=True)
class QuoteImpact:
    """A quote of the sample: its reference and option, its outcome, its moves and the reason
    for an outcome that is not a comparison."""

    reference: str
    option: int
    outcome: Outcome
    moves: tuple[Move, ...] = ()
    reason: str | None = None

    @property
    def label(self) -> str:
        return f"{self.reference}/{self.option}"


@dataclass(frozen=True, slots=True)
class Released:
    """An app's release as the report names it: its environment, release id and commit."""

    environment: str
    release: str | None
    commit: str | None


@dataclass(frozen=True, slots=True)
class ImpactReport:
    """What the impact found: each app's release, the sample asked for and listed, the shared
    fields, each quote's outcome, whether time ran out, and the verdict: ``compared``,
    ``same_release`` or ``no_baseline``, or ``stopped`` with why, an app that could not be
    reached or used."""

    baseline: Released
    candidate: Released
    sample: int
    verdict: Verdict = "compared"
    why: str | None = None
    listed: int = 0
    fields: SharedFields | None = None
    quotes: tuple[QuoteImpact, ...] = ()
    timed_out: bool = False

    def count(self, outcome: Outcome) -> int:
        return sum(1 for quote in self.quotes if quote.outcome == outcome)

    @property
    def failed(self) -> tuple[QuoteImpact, ...]:
        """The quotes staging failed on, which fail the run."""
        return tuple(quote for quote in self.quotes if quote.outcome == "failed")

    @property
    def passed(self) -> bool:
        """Whether the run passes: it did not stop and staging failed on no quote."""
        return self.verdict != "stopped" and not self.failed


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------


def _body(answer: HttpAnswer) -> dict[str, Any]:
    try:
        payload = json.loads(answer.body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _reason(answer: HttpAnswer) -> str:
    """Why an app answered as it did, for a failure of the app's own (never a quote's): its
    status and the reason it gave."""
    if answer.status == 0:
        return f"no answer: {answer.body.decode('utf-8', 'replace')}"
    detail = _body(answer).get("detail")
    if isinstance(detail, Mapping):
        detail = detail.get("message")
    return f"HTTP {answer.status}: {detail}" if isinstance(detail, str) else f"HTTP {answer.status}"


def _quote_reason(answer: HttpAnswer, side: Side) -> str:
    """Why *side*'s app refused or failed a quote, said without the app's own words, which
    may quote the values typed: its status and what the status means, and for a pipeline
    failing on the quote the incident under which that app's log holds what failed."""
    said = f"HTTP {answer.status}: " + _QUOTE_FAILURES.get(answer.status, "the app's own error")
    detail = _body(answer).get("detail")
    incident = detail.get("incident") if isinstance(detail, Mapping) else None
    if answer.status == 500 and isinstance(incident, str) and _INCIDENT.fullmatch(incident):
        said += f" (incident {incident} in {side.environment}'s log)"
    return said


class _StoppedError(WorkbenchError):
    """An app that stopped answering as the impact needs, mid-run."""


class _OutOfTimeError(Exception):
    """The run's deadline passed before a request or a wait."""


@dataclass(slots=True)
class _Budget:
    """The run's deadline, checked before each request and each wait."""

    clock: Clock
    deadline: float

    def check(self) -> None:
        """:class:`_OutOfTimeError` once the deadline has passed: asked before each of
        Azure's reads and tokens, which are bounded on their own."""
        if self.clock.now() >= self.deadline:
            raise _OutOfTimeError

    def ask(self, call: Callable[[], HttpAnswer]) -> HttpAnswer:
        """*call*'s answer, asked again after a busy app's wait (503), :data:`BUSY_TRIES`
        tries in all; :class:`_OutOfTimeError` when the deadline passes before a try or would
        pass during a wait."""
        for attempt in range(BUSY_TRIES):
            if self.clock.now() >= self.deadline:
                raise _OutOfTimeError
            answer = call()
            if answer.status != 503 or attempt == BUSY_TRIES - 1:
                return answer
            self.wait(_wait(answer.retry_after))
        raise AssertionError("unreachable")

    def wait(self, seconds: float) -> None:
        """Wait *seconds*; :class:`_OutOfTimeError` when the deadline would pass meanwhile."""
        if self.clock.now() + seconds >= self.deadline:
            raise _OutOfTimeError
        self.clock.sleep(seconds)


def _wait(retry_after: str | None) -> float:
    """A busy app's ``Retry-After`` in seconds, :data:`_BUSY_WAIT_SECONDS` without one, at most
    :data:`_MAX_BUSY_WAIT_SECONDS`."""
    try:
        seconds = float(retry_after) if retry_after is not None else _BUSY_WAIT_SECONDS
    except ValueError:
        seconds = _BUSY_WAIT_SECONDS
    if not math.isfinite(seconds) or seconds < 0:
        seconds = _BUSY_WAIT_SECONDS
    return min(seconds, _MAX_BUSY_WAIT_SECONDS)


def _token(environment: str, host: AppReader, state: AppState, budget: _Budget) -> str:
    """The token the impact signs in to *environment*'s app with; refused, naming the
    environment, for an app it cannot reach signed in."""
    if state.address is None or state.client_id is None:
        raise ImpactError(
            f"{environment}'s app takes no requests at an address outside its environment, "
            "signed in through Microsoft Entra ID: the impact prices quotes through it."
        )
    budget.check()
    return host.token(state.client_id)


def _first_answer(call: Callable[[], HttpAnswer], budget: _Budget) -> HttpAnswer:
    """An app's first answer of the run. An app its host has scaled to nothing starts as it
    is asked, and the request can time out before it has, or be answered a 502 or 503 by the
    host meanwhile: while it goes unanswered (:func:`rollouts.unanswered`, the hosted check's
    rule: no answer, or a 5xx), the app is asked again every :data:`rollouts.POLL_SECONDS`.

    No request begins once :data:`START_TIMEOUT_SECONDS` have passed, nor once the run's
    deadline has; one begun before may finish. An app still unanswered then is answered
    with its last answer, for the caller to refuse. Any other answer, a sign-in refused or a
    redirect included, is the app's and is answered as it comes. This is the start alone: a
    request left unanswered once an app has answered is not asked again, and stops the run.
    """
    until = budget.clock.now() + START_TIMEOUT_SECONDS
    answer: HttpAnswer | None = None
    while True:
        budget.check()
        if answer is not None and budget.clock.now() >= until:
            return answer
        answer = call()
        if not rollouts.unanswered(answer):
            return answer
        budget.wait(rollouts.POLL_SECONDS)


def _side(environment: str, state: AppState, token: str, get: Fetch, budget: _Budget) -> Side:
    """*environment*'s app as the impact reaches it, signed in with *token*, its quotes open;
    refused, naming the environment, when it cannot be."""
    assert state.address is not None
    signed = {"Authorization": f"Bearer {token}"}
    base = f"https://{state.address}"
    release = _first_answer(lambda: get(f"{base}/api/app/release", signed), budget)
    if release.status != 200:
        asked = (
            f", asked for {START_TIMEOUT_SECONDS} seconds" if rollouts.unanswered(release) else ""
        )
        raise ImpactError(
            f"Signed in as the CI service principal, {environment}'s app answered "
            f"{_reason(release)}{asked}."
        )
    body = _body(release)
    if not _named(body.get("id")) or not _named(body.get("form_revision")):
        raise ImpactError(
            f"{environment}'s app answered its release without an id and a form revision."
        )
    quotes = body.get("quotes")
    if not isinstance(quotes, Mapping) or quotes.get("open") is not True:
        message = quotes.get("message") if isinstance(quotes, Mapping) else None
        raise ImpactError(
            f"{environment}'s app has its quotes closed: {message or 'no reason given'}"
        )
    form = budget.ask(lambda: get(f"{base}/api/app/form", signed))
    document = _body(form).get("form")
    if form.status != 200 or not isinstance(document, Mapping):
        raise ImpactError(f"{environment}'s app answered its form with {_reason(form)}.")
    recorded = state.recorded
    return Side(
        environment=environment,
        address=state.address,
        token=token,
        release=body["id"],
        form_revision=body["form_revision"],
        form=document,
        commit=recorded.commit if recorded is not None else None,
    )


def _named(value: Any) -> TypeGuard[str]:
    return isinstance(value, str) and bool(value)


def _listed(
    side: Side, sample: int, get: Fetch, budget: _Budget, listed: list[tuple[str, int]]
) -> None:
    """Production's final, bound and actioned quotes, archived ones left out, newest saved first,
    *sample* at most, by reference and option, added to *listed* page by page, so a run that
    stops keeps those listed before it stopped."""
    cursor: str | None = None
    while len(listed) < sample:
        query = {
            "view": "team",
            # Final last: an app from before Bind takes one stage, the last named.
            "stage": ("actioned", "bound", "final"),
            "sort": "saved",
            "limit": str(min(_PAGE_LIMIT, sample - len(listed))),
        }
        if cursor is not None:
            query["cursor"] = cursor
        url = side.url("/api/app/quotes?" + urllib.parse.urlencode(query, doseq=True))
        answer = budget.ask(lambda url=url: get(url, side.signed()))  # type: ignore[misc]
        if answer.status != 200:
            raise ImpactError(f"prod's app listed its quotes with {_reason(answer)}.")
        body = _body(answer)
        page = body.get("quotes")
        cursor = body.get("next_cursor")
        if not isinstance(page, list) or not (cursor is None or isinstance(cursor, str)):
            raise ImpactError("prod's app answered a page of its quotes without its list.")
        for quote in page:
            reference = quote.get("reference") if isinstance(quote, Mapping) else None
            option = quote.get("option") if isinstance(quote, Mapping) else None
            if not _named(reference) or not isinstance(option, int) or isinstance(option, bool):
                raise ImpactError("prod's app listed a quote without its reference and option.")
            if len(listed) < sample:
                listed.append((reference, option))
        if not cursor:
            break


def _checked(side: Side, answer: HttpAnswer) -> HttpAnswer:
    """*answer*, unless it says *side*'s app, not the quote, is failing: no answer, a sign-in
    refused, another release, or still busy or closed after its tries."""
    if answer.status in _APP_FAILURES or 300 <= answer.status < 400:
        raise _StoppedError(f"{side.environment}'s app answered {_reason(answer)}.")
    return answer


def _priced(
    side: Side, values: Any, previous: Mapping[str, Any] | None, send: Post, budget: _Budget
) -> HttpAnswer:
    """*values* priced on *side*'s app, with the *previous* version of the policy they change,
    None for a new quote's."""
    body = json.dumps(
        {
            "form_revision": side.form_revision,
            "release": side.release,
            "values": values,
            **({} if previous is None else {"previous": previous}),
        }
    ).encode("utf-8")
    return _checked(side, budget.ask(lambda: send(side.url("/api/app/price"), side.signed(), body)))


def _tables(side: Side, answer: HttpAnswer) -> Mapping[str, Any]:
    """A pricing's tables as the price route answers them, each a row or a list of rows; a
    200 that holds none stops the run, rather than reading as every value left empty."""
    tables = _body(answer).get("tables")
    if isinstance(tables, Mapping) and all(
        rows is None
        or isinstance(rows, Mapping)
        or (isinstance(rows, list) and all(isinstance(row, Mapping) for row in rows))
        for rows in tables.values()
    ):
        return tables
    raise _StoppedError(f"{side.environment}'s app answered a pricing without its tables.")


def _charge(side: Side, answer: HttpAnswer) -> Mapping[str, Any]:
    """What a pricing says the quote charges, by the ``transaction_details`` column each amount
    is kept in; nothing from an app of a release that prices without saying it."""
    charge = _body(answer).get("charge")
    if charge is None:
        return {}
    premium, fee = (
        charge.get(name) if isinstance(charge, Mapping) else None for name in ("premium", "fee")
    )
    if not isinstance(premium, Mapping) or not isinstance(fee, Mapping):
        raise _StoppedError(f"{side.environment}'s app answered a pricing without its charges.")
    return {
        PREMIUM_CHARGED: premium.get("charged"),
        FEE_CHARGED: fee.get("charged"),
        TOTAL_CHARGED: charge.get("total"),
    }


@dataclass(frozen=True, slots=True)
class _Key:
    """What the rows of a table are known by, in production's form (*was*) and in staging's
    (*now*): a many-row table's index, or the quote's reference in ``quote_details``."""

    was: RawIndex
    now: RawIndex

    def named(self, row: Any) -> Any:
        """*row* with what it is known by under the name staging's form has for it, whatever other
        column production has under that name: a table's key is renamed for its index, and no
        other takes it by name (``haute._quote_store._compare``)."""
        was, now = self.was.name, self.now.name
        if was == now or not isinstance(row, Mapping) or was not in row:
            return row
        others = {name: value for name, value in row.items() if name not in (was, now)}
        return {now: row[was], **others}

    def on_sheet(self, table: str, rows: list[Any]) -> list[Any]:
        """*rows*, the sheet of *table* on production, as staging's sheet has them: each under what
        production knows it by, its line's number where that is its index. :class:`RowGapsError`
        where they are further apart than a numbered sheet takes."""
        if self.was.kind == self.now.kind:
            return rows
        name = self.now.name
        if self.was.kind == "numbered":
            return [{**row, name: str(line)} for line, row in enumerate(rows, 1) if row]
        if self.now.kind != "numbered":
            return rows
        index = SchemaColumn(name=name, index="numbered")
        numbered = SchemaTable(name=table, rows="many", inputs=[index])
        places = numbered_places(numbered, index, [row.get(name) for row in rows])
        return [{} if place is None else rows[place] for place in places]


@dataclass(frozen=True, slots=True)
class _Opening:
    """How staging's form opens what production's app holds of a quote. Each app builds its
    request by its own form, so a row sent as production knows it, by a column staging names
    otherwise or an index that gets its values otherwise there, would be another row of the quote
    or none: staging's own store hands its form each row under what it was kept by."""

    keys: Mapping[str, _Key]

    @classmethod
    def between(cls, was: Mapping[str, Any], now: Mapping[str, Any]) -> _Opening:
        """From production's form document to staging's, by each table of both whose rows they know
        by a column."""
        before, after = raw_tables(was), raw_tables(now)
        reference = (RawIndex(raw_reference(each), "typed", "str") for each in (before, after))
        keys = {QUOTE_DETAILS_NAME: _Key(*reference)}
        held = {each.get("name"): each for each in before if isinstance(each, Mapping)}
        for table in after:
            if not isinstance(table, Mapping) or table.get("name") not in held:
                continue
            old, new = raw_index(held[table["name"]]), raw_index(table)
            if old is not None and new is not None:
                keys[table["name"]] = _Key(old, new)
        return cls(keys)

    def inputs(self, held: Mapping[str, Any]) -> dict[str, Any]:
        """*held*, what a quote holds by table, as staging's form names what its rows are known
        by: all it takes of a version, whose rows its app puts on their lines itself."""
        named = dict(held)
        for table, key in self.keys.items():
            rows = held.get(table)
            if rows is not None:
                many = isinstance(rows, list)
                named[table] = [key.named(row) for row in rows] if many else key.named(rows)
        return named

    def sheets(self, values: Mapping[str, Any]) -> dict[str, Any]:
        """*values*, a quote's sheets on production, as staging's sheets open it
        (:meth:`_Key.on_sheet`)."""
        opened = self.inputs(values)
        for table, key in self.keys.items():
            rows = opened.get(table)
            if isinstance(rows, list) and all(isinstance(row, Mapping) for row in rows):
                opened[table] = key.on_sheet(table, rows)
        return opened

    def version(self, previous: Mapping[str, Any]) -> dict[str, Any]:
        """*previous*, the version a change is of as production's app gave it: its own inputs and,
        for an MTA dated before others, those of every version of its term, each of which staging
        prices."""

        def opened(version: Any) -> dict[str, Any]:
            held = version.get("inputs") if isinstance(version, Mapping) else None
            if not isinstance(held, Mapping):
                raise _StoppedError(
                    "prod's app answered the version of a policy a quote changes without its "
                    "inputs."
                )
            return {**version, "inputs": self.inputs(held)}

        whole = opened(previous)
        versions = whole.get("versions")
        if not isinstance(versions, list):
            return whole
        return {**whole, "versions": [opened(each) for each in versions]}


def _changes(values: Mapping[str, Any]) -> bool:
    """Whether a quote whose *values* these are is an MTA or a cancellation."""
    return entry_type(entry_details(values).get(TRANSACTION_TYPE)) != "quote"


def _quote(
    reference: str,
    option: int,
    baseline: Side,
    candidate: Side,
    fields: SharedFields,
    opening: _Opening,
    get: Fetch,
    send: Post,
    budget: _Budget,
) -> QuoteImpact:
    """One quote opened on production, priced on both apps and compared."""
    path = "/api/app/quotes/{}/{}".format(urllib.parse.quote(reference, safe=""), option)
    opened = _checked(baseline, budget.ask(lambda: get(baseline.url(path), baseline.signed())))
    if opened.status == 404:
        return QuoteImpact(reference, option, "not_compared", reason="gone since it was listed")
    if opened.status != 200:
        return QuoteImpact(
            reference, option, "baseline_failed", reason=_quote_reason(opened, baseline)
        )
    values = _body(opened).get("values")
    if not isinstance(values, Mapping):
        raise _StoppedError("prod's app answered a quote it opened without its values.")
    previous = None
    if _changes(values):
        # Staging's store holds none of production's quotes: both are given what it changes.
        url = baseline.url(f"{path}/previous")
        given = _checked(baseline, budget.ask(lambda: get(url, baseline.signed())))
        if given.status != 200:
            return QuoteImpact(
                reference, option, "baseline_failed", reason=_quote_reason(given, baseline)
            )
        previous = _body(given)
    before = _priced(baseline, values, previous, send, budget)
    if before.status != 200:
        return QuoteImpact(
            reference, option, "baseline_failed", reason=_quote_reason(before, baseline)
        )
    # Production's answer is held to its shape before staging is asked: whatever staging
    # answers, a malformed baseline stops the run.
    baseline_tables = _tables(baseline, before)
    version = None if previous is None else opening.version(previous)
    try:
        sheets = opening.sheets(values)
    except RowGapsError as exc:
        # Staging's app does not open it either.
        return QuoteImpact(reference, option, "refused", reason=str(exc).rstrip("."))
    after = _priced(candidate, sheets, version, send, budget)
    if after.status == 422:
        return QuoteImpact(reference, option, "refused", reason=_quote_reason(after, candidate))
    if after.status != 200:
        return QuoteImpact(reference, option, "failed", reason=_quote_reason(after, candidate))
    compared = compare_quote(
        fields, baseline_tables, _tables(candidate, after), sides=("on production", "on staging")
    )
    if compared.why is not None:
        return QuoteImpact(reference, option, "no_longer_compares", reason=compared.why)
    moves = (
        *compared.moves,
        *compare_charges(_charge(baseline, before), _charge(candidate, after)),
    )
    outcome: Outcome = "moved" if moves else "unchanged"
    return QuoteImpact(reference, option, outcome, moves=moves)


def _post_pricing(url: str, headers: Mapping[str, str], body: bytes) -> HttpAnswer:
    """A pricing's POST, given longer than the app's own bound on a pricing, so the app's
    504 arrives before the request gives up."""
    return rollouts.post(url, headers, body, timeout=PRICE_REQUEST_SECONDS)


@dataclass(slots=True)
class _Run:
    """What a run has found so far, which a run that stops still reports."""

    sample: int
    baseline: Released = Released("prod", None, None)
    candidate: Released = Released("staging", None, None)
    verdict: Verdict = "compared"
    why: str | None = None
    listed: list[tuple[str, int]] = field(default_factory=list)
    fields: SharedFields | None = None
    #: Whether the sample is listed whole: time running out before is a stop.
    listed_all: bool = False
    quotes: list[QuoteImpact] = field(default_factory=list)
    timed_out: bool = False

    def report(self) -> ImpactReport:
        reached = len(self.quotes)
        left = tuple(
            QuoteImpact(
                reference,
                option,
                "not_compared",
                reason="the impact ran out of time" if self.timed_out else "the run stopped",
            )
            for reference, option in self.listed[reached:]
        )
        return ImpactReport(
            baseline=self.baseline,
            candidate=self.candidate,
            sample=self.sample,
            verdict=self.verdict,
            why=self.why,
            listed=len(self.listed),
            fields=self.fields,
            quotes=(*self.quotes, *left),
            timed_out=self.timed_out,
        )


def impact(
    baseline: AppReader,
    candidate: AppReader,
    *,
    sample: int,
    say: Callable[[str], None],
    get: Fetch | None = None,
    send: Post | None = None,
    clock: Clock = CLOCK,
) -> ImpactReport:
    """Production's app (*baseline*) and staging's (*candidate*) compared on up to *sample*
    of production's final, bound and actioned quotes (specs/workbench, Control flow 36). Never
    raises for an app: one that cannot be reached or used stops the run, which the report's
    ``verdict`` says."""
    run = _Run(sample)
    budget = _Budget(clock, clock.now() + IMPACT_TIMEOUT_SECONDS)
    # The transport is looked up when the run starts, the rollout's own unless given.
    get = rollouts.fetch if get is None else get
    send = _post_pricing if send is None else send
    try:
        _measure(run, baseline, candidate, say, get, send, budget)
    except _OutOfTimeError:
        if run.verdict == "compared" and run.listed_all:
            run.timed_out = True
        else:
            run.verdict, run.why = "stopped", "the impact ran out of time before it priced a quote"
    except WorkbenchError as error:
        run.verdict, run.why = "stopped", str(error)
    return run.report()


def _measure(
    run: _Run,
    baseline: AppReader,
    candidate: AppReader,
    say: Callable[[str], None],
    get: Fetch,
    send: Post,
    budget: _Budget,
) -> None:
    budget.check()
    production_state = baseline.state()
    budget.check()
    staging_state = candidate.state()
    # Every token the run needs, before either app is asked anything: a sign-in can ask for a
    # token it does not hold yet only in its first minutes (a federated service connection's),
    # and an app's answers, asked again while it is busy, can outlast them.
    staging_token = _token("staging", candidate, staging_state, budget)
    compared = production_state.recorded is not None
    production_token = _token("prod", baseline, production_state, budget) if compared else None
    staging = _side("staging", staging_state, staging_token, get, budget)
    run.candidate = Released("staging", staging.release, staging.commit)
    say(f"  ✓ staging runs release {staging.release}")
    if RELEASE_TAG not in production_state.tag_names:
        run.verdict = "no_baseline"
        run.why = "production records no release: it has never been rolled out"
        return
    if production_state.recorded is None:
        raise ImpactError(
            "prod's app records its release incompletely: haute app rollout sets its "
            + ", ".join(RECORD_TAGS.values())
            + " tags together, so restore them or roll prod out again."
        )
    assert production_token is not None
    production = _side("prod", production_state, production_token, get, budget)
    run.baseline = Released("prod", production.release, production.commit)
    say(f"  ✓ prod runs release {production.release}")
    if production.release == staging.release:
        run.verdict = "same_release"
        return
    run.fields = fields = shared_fields(production.form, staging.form)
    _listed(production, run.sample, get, budget, run.listed)
    run.listed_all = True
    if not run.listed:
        run.verdict = "no_baseline"
        run.why = "production holds no final, bound or actioned quote"
        return
    say(f"  ✓ {len(run.listed)} of prod's final, bound and actioned quotes listed")
    opening = _Opening.between(production.form, staging.form)
    for reference, option in run.listed:
        quote = _quote(reference, option, production, staging, fields, opening, get, send, budget)
        run.quotes.append(quote)
    priced = sum(1 for quote in run.quotes if quote.outcome in _PRICED_ON_BOTH)
    say(f"  ✓ {priced} quotes priced on both apps")


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------


def _cell(value: Any) -> str:
    """A value as a report's table cell holds it."""
    if value is None:
        text = "empty"
    elif isinstance(value, bool):
        text = "true" if value else "false"
    elif isinstance(value, int):
        text = f"{value:,}"
    elif isinstance(value, float):
        text = f"{value:,.2f}" if value == 0 or abs(value) >= 1 else f"{value:.6g}"
    else:
        text = str(value)
    return text.replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _change(before: Any, after: Any) -> tuple[str, str]:
    """A number's move as its difference and as a percentage of production's."""
    if not (is_number(before) and is_number(after)):
        return "", ""
    difference = after - before
    percent = "" if before == 0 else f"{difference / abs(before) * 100:+.2f}%"
    return ("+" if difference > 0 else "") + _cell(difference), percent


def _percent(move: Move) -> float | None:
    if is_number(move.before) and is_number(move.after) and move.before != 0:
        return float((move.after - move.before) / abs(move.before) * 100)
    return None


def _field(move: Move) -> str:
    return move.table if move.column is None else f"{move.table}.{move.column}"


def _released(side: Released, title: str) -> str:
    release = f"`{side.release}`" if side.release else "none"
    commit = f"`{side.commit[:12]}`" if side.commit else "unrecorded"
    return f"| {title} | {release} | {commit} |"


#: The outcomes of a quote priced on both apps.
_PRICED_ON_BOTH = frozenset({"moved", "unchanged", "no_longer_compares", "refused", "failed"})


def render_report(report: ImpactReport) -> str:
    """The report as Markdown: quotes named by reference and option alone, no input value."""
    lines = [
        "# Impact on saved quotes",
        "",
        "| App | Release | Commit |",
        "|---|---|---|",
        _released(report.baseline, "Production (now)"),
        _released(report.candidate, "Staging (to approve)"),
        "",
    ]
    if report.verdict == "same_release":
        lines.append("Staging and production run the same release: nothing was priced.")
        return "\n".join(lines) + "\n"
    if report.verdict == "no_baseline":
        lines += [
            f"No baseline: {report.why}. Nothing was compared; the release answers only for "
            "the test quotes `haute app build` scored in the validate job.",
        ]
        return "\n".join(lines) + "\n"
    if report.verdict == "stopped":
        lines += [f"**The run stopped, and fails:** {report.why}", ""]
    if report.failed:
        lines += ["**The run fails:** staging failed on a quote production prices.", ""]
    priced = sum(1 for quote in report.quotes if quote.outcome in _PRICED_ON_BOTH)
    lines.append(
        f"Sample: up to {report.sample:,} of production's final, bound and actioned quotes, "
        f"newest saved first; {report.listed:,} listed, {priced:,} priced on both apps."
    )
    if report.timed_out:
        lines.append(
            f"The impact ran out of time after {IMPACT_TIMEOUT_SECONDS // 60} minutes: the "
            "quotes left are not compared."
        )
    lines.append("")
    fields = report.fields
    if fields is not None:
        lines += ["## Fields only one release has", ""]
        if not (fields.added or fields.removed or fields.reshaped):
            lines.append("The two releases have the same output fields.")
        for title, names in (
            ("Added in staging", fields.added),
            ("Removed in staging", fields.removed),
            ("One row per quote in one release and many in the other", fields.reshaped),
        ):
            if names:
                lines.append(f"- {title}: " + ", ".join(f"`{name}`" for name in names))
        lines.append("")
    lines += ["## Outcomes", "", "| Outcome | Quotes |", "|---|---|"]
    for outcome, title in (
        ("moved", "Moved"),
        ("unchanged", "Unchanged"),
        ("no_longer_compares", "No longer compare"),
        ("refused", "Refused by the new release"),
        ("failed", "Staging failed on them"),
        ("baseline_failed", "Production could not price them"),
        ("not_compared", "Not compared"),
    ):
        lines.append(f"| {title} | {report.count(outcome):,} |")  # type: ignore[arg-type]
    lines.append("")
    _field_summary(report, lines)
    _moved_quotes(report, lines)
    for outcome, title in (
        ("no_longer_compares", "Quotes that no longer compare"),
        ("refused", "Quotes the new release refuses"),
        ("failed", "Quotes staging failed on"),
        ("baseline_failed", "Quotes production could not price"),
        ("not_compared", "Quotes not compared"),
    ):
        named = [quote for quote in report.quotes if quote.outcome == outcome]
        if named:
            lines += [f"## {title}", ""]
            lines += [f"- `{quote.label}`: {_cell(quote.reason)}" for quote in named]
            lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


def _field_summary(report: ImpactReport, lines: list[str]) -> None:
    quotes_by_field: dict[str, set[str]] = {}
    percents: dict[str, list[float]] = {}
    for quote in report.quotes:
        for move in quote.moves:
            name = _field(move)
            quotes_by_field.setdefault(name, set()).add(quote.label)
            percent = _percent(move)
            if percent is not None:
                percents.setdefault(name, []).append(percent)
    if not quotes_by_field:
        return
    lines += [
        "## Fields that moved",
        "",
        "| Field | Quotes | Largest rise | Largest fall |",
        "|---|---|---|---|",
    ]
    for name, labels in quotes_by_field.items():
        found = percents.get(name, [])
        rises = [each for each in found if each > 0]
        falls = [each for each in found if each < 0]
        rise = f"{max(rises):+.2f}%" if rises else ""
        fall = f"{min(falls):+.2f}%" if falls else ""
        lines.append(f"| `{name}` | {len(labels):,} | {rise} | {fall} |")
    lines.append("")


def _moved_quotes(report: ImpactReport, lines: list[str]) -> None:
    moving = [quote for quote in report.quotes if quote.outcome == "moved"]
    if not moving:
        return
    lines += ["## Quotes that moved", ""]
    for quote in moving:
        lines += [
            f"### `{quote.label}`",
            "",
            "| Field | Row | Production | Staging | Change | Change % |",
            "|---|---|---|---|---|---|",
        ]
        for move in quote.moves:
            row = _cell(move.row) if move.row is not None else ""
            if move.column is None:
                held = "row added" if move.after else "row removed"
                lines.append(f"| `{move.table}` | {row} | {held} | | | |")
                continue
            difference, percent = _change(move.before, move.after)
            lines.append(
                f"| `{_field(move)}` | {row} | {_cell(move.before)} | {_cell(move.after)} "
                f"| {difference} | {percent} |"
            )
        lines.append("")
