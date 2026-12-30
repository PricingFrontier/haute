"""``haute app impact``: staging's release compared with production's on production's saved
quotes (specs/workbench, Control flow 36), against fake hosts and fake apps, and once through
two real apps serving releases of different forms."""

from __future__ import annotations

import json
import urllib.parse
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import pytest

from haute import _workbench_impact as impacts
from haute import _workbench_rollout as rollouts
from haute._workbench_compare import SharedFields, SharedTable, compare_quote
from haute._workbench_config import AppEnvironment
from haute._workbench_impact import (
    IMPACT_TIMEOUT_SECONDS,
    ImpactReport,
    impact,
    render_report,
)
from haute._workbench_rollout import (
    AppState,
    AzureSignIn,
    Clock,
    HttpAnswer,
    ServicePrincipal,
)
from tests._project import use_project

COMMIT = "c0ffee" + "0" * 34
PROD = "motor-prod.example.azurecontainerapps.io"
STAGING = "motor-staging.example.azurecontainerapps.io"


def _compare(fields: SharedFields, before: Any, after: Any) -> Any:
    """Two answers compared as the impact compares production's and staging's."""
    return compare_quote(fields, before, after, sides=("on production", "on staging"))


# ── Fakes ─────────────────────────────────────────────────────────────────


def _table(
    name: str, columns: list[str], *, rows: str = "one", keys: tuple[str, ...] = ()
) -> dict[str, Any]:
    """A table of outputs alone as a form document holds it."""
    return {
        "name": name,
        "rows": rows,
        "outputs": [{"name": column, "type": "float", "key": column in keys} for column in columns],
    }


def _form(*tables: dict[str, Any]) -> dict[str, Any]:
    policy = {
        "name": "policy_details",
        "rows": "one",
        "inputs": [{"name": "exposure", "type": "float"}],
    }
    return {"version": 1, "name": "x", "schema": {"tables": [policy, *tables]}}


PRICING = _table("pricing_output", ["premium"])


def _ok(body: Mapping[str, Any]) -> HttpAnswer:
    return HttpAnswer(200, json.dumps(body).encode("utf-8"))


def _refused(status: int, detail: Any = None, retry_after: str | None = None) -> HttpAnswer:
    body = json.dumps({"detail": detail}).encode("utf-8") if detail is not None else b""
    return HttpAnswer(status, body, retry_after=retry_after)


#: The route an app prices a quote at as production's database holds it.
PRICE = "/api/app/held/price"


def _given(rows: dict[str, Any]) -> dict[str, Any]:
    """A quote of *rows* as an app gives one that changes no policy."""
    return {"provider": "sqlite", "tables": [], "unread": {}, "rows": rows, "previous": None}


def _answered(premium: float) -> HttpAnswer:
    """A pricing at *premium* of a quote that charges nothing yet."""
    nothing = {"premium": {"charged": None}, "fee": {"charged": None}, "total": None}
    return _ok({"tables": {"pricing_output": [{"premium": premium}]}, "charge": nothing})


@dataclass
class FakeApp:
    """A hosted app as the impact reaches it: its release, its form, the final quotes it
    lists newest first, each quote's rows, and how it prices them."""

    release: str
    form: dict[str, Any] = field(default_factory=lambda: _form(PRICING))
    form_revision: str = ""
    quotes: list[tuple[str, int]] = field(default_factory=list)
    rows: dict[tuple[str, int], Any] = field(default_factory=dict)
    #: Rows to the answer's tables; the default prices half the exposure.
    pricing: Callable[[Any], HttpAnswer] | None = None
    #: Answers queued per path, taken before the app's own.
    queued: dict[str, list[HttpAnswer]] = field(default_factory=dict)
    quotes_open: bool = True
    asked: list[tuple[str, str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.form_revision = self.form_revision or f"rev-{self.release}"

    def answer(self, method: str, path: str, body: Any) -> HttpAnswer:
        self.asked.append((method, path, body))
        route = urllib.parse.urlsplit(path).path
        if self.queued.get(route):
            return self.queued[route].pop(0)
        if route == "/api/app/release":
            return _ok(
                {
                    "id": self.release,
                    "form_revision": self.form_revision,
                    "quotes": {"open": self.quotes_open, "message": "the tables do not fit"},
                }
            )
        if route == "/api/app/form":
            return _ok({"form": self.form, "revision": self.form_revision})
        if route == "/api/app/quotes":
            query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(path).query))
            start = int(query.get("cursor", "0"))
            end = start + int(query["limit"])
            page = self.quotes[start:end]
            return _ok(
                {
                    "quotes": [{"reference": r, "option": o} for r, o in page],
                    "next_cursor": str(end) if end < len(self.quotes) else None,
                    "counts": {},
                }
            )
        if route.startswith("/api/app/quotes/"):
            _, _, _, _, reference, option, held = route.split("/")
            assert held == "held"
            key = (urllib.parse.unquote(reference), int(option))
            if key not in self.rows:
                return _refused(404, {"message": "no such quote", "error_code": "quote_not_found"})
            return _ok(_given(self.rows[key]))
        if route == PRICE:
            assert method == "POST"
            if body["release"] != self.release or body["form_revision"] != self.form_revision:
                return _refused(409, "This page was drawn for another release of the app")
            rows = body["held"]["rows"]
            if self.pricing is not None:
                return self.pricing(rows)
            return _answered(rows["policy_details"][0]["exposure"] / 2)
        raise AssertionError(f"unexpected request {method} {path}")

    def priced(self) -> list[Any]:
        """The quote each pricing request carried, in order."""
        return [body["held"] for method, _, body in self.asked if method == "POST"]


@dataclass
class Apps:
    """The two apps behind one transport, by address, each request signed in."""

    prod: FakeApp
    staging: FakeApp

    def _app(self, url: str, headers: Mapping[str, str]) -> tuple[FakeApp, str]:
        parts = urllib.parse.urlsplit(url)
        app = {PROD: self.prod, STAGING: self.staging}[parts.netloc]
        assert parts.scheme == "https"
        assert headers["Authorization"] == f"Bearer token-for-{parts.netloc}"
        return app, parts.path + (f"?{parts.query}" if parts.query else "")

    def get(self, url: str, headers: Mapping[str, str]) -> HttpAnswer:
        app, path = self._app(url, headers)
        return app.answer("GET", path, None)

    def send(self, url: str, headers: Mapping[str, str], body: bytes) -> HttpAnswer:
        app, path = self._app(url, headers)
        return app.answer("POST", path, json.loads(body))


class FakeHost:
    """A Container App as the impact reads it: its address, its Entra ID client, its tags."""

    def __init__(
        self, address: str, *, recorded: bool = True, tags: dict[str, str] | None = None
    ) -> None:
        self.address = address
        self.client_id: str | None = address
        self.tags = (
            tags
            if tags is not None
            else (
                {
                    "haute-image": "img@sha256:" + "0" * 64,
                    "haute-release": "x",
                    "haute-commit": COMMIT,
                }
                if recorded
                else {}
            )
        )
        self.tokens = 0

    def state(self) -> AppState:
        return AppState(
            single_revision=True,
            images=(),
            address=self.address,
            latest_revision=None,
            active_revisions=(),
            client_id=self.client_id,
            tag_names=frozenset(self.tags),
            recorded=rollouts._recorded(self.tags),
        )

    def token(self, client_id: str) -> str:
        self.tokens += 1
        return f"token-for-{client_id}"


class FakeClock:
    """Time that passes as the run sleeps, and as each request takes *per_request* seconds."""

    def __init__(self) -> None:
        self.t = 0.0
        self.slept: list[float] = []

    def clock(self) -> Clock:
        return Clock(now=lambda: self.t, sleep=self._sleep)

    def _sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.t += seconds


def _rows(exposure: float) -> dict[str, Any]:
    return {"policy_details": [{"exposure": exposure}], "quote_details": [{"insured": "Acme Ltd"}]}


def _apps(count: int = 2, **staging: Any) -> Apps:
    """Production on release p1 with *count* final quotes, staging on release s1 pricing a
    quarter of the exposure."""
    quotes = [(f"Q-{n:06d}", 1) for n in range(1, count + 1)]
    prod = FakeApp(
        "p1",
        quotes=quotes,
        rows={quote: _rows(1000.0 * n) for n, quote in enumerate(quotes, 1)},
    )
    staging.setdefault(
        "pricing",
        lambda rows: _answered(rows["policy_details"][0]["exposure"] / 4),
    )
    return Apps(prod, FakeApp("s1", **staging))


def _run(
    apps: Apps,
    *,
    sample: int = 100,
    prod: FakeHost | None = None,
    staging: FakeHost | None = None,
    clock: FakeClock | None = None,
) -> ImpactReport:
    return impact(
        prod or FakeHost(PROD),
        staging or FakeHost(STAGING),
        sample=sample,
        say=lambda _: None,
        get=apps.get,
        send=apps.send,
        clock=(clock or FakeClock()).clock(),
    )


# ── Baselines ─────────────────────────────────────────────────────────────


def test_production_never_rolled_out_has_no_baseline_and_is_not_reached() -> None:
    apps = _apps()
    production = FakeHost(PROD, recorded=False)

    report = _run(apps, prod=production)

    assert (report.verdict, report.passed) == ("no_baseline", True)
    assert "never been rolled out" in str(report.why)
    # Neither its app nor a token for it is asked for.
    assert apps.prod.asked == [] and production.tokens == 0
    assert report.candidate.release == "s1"
    text = render_report(report)
    assert "No baseline" in text
    assert "the test quotes `haute app build` scored" in text


def test_an_incomplete_record_on_production_stops_the_run() -> None:
    apps = _apps()
    host = FakeHost(PROD, tags={"haute-release": "p1"})

    report = _run(apps, prod=host)

    assert (report.verdict, report.passed) == ("stopped", False)
    assert "records its release incompletely" in str(report.why)
    assert apps.prod.asked == []


def test_the_same_release_on_both_prices_nothing() -> None:
    apps = _apps()
    apps.staging.release = "p1"
    apps.staging.form_revision = apps.prod.form_revision

    report = _run(apps)

    assert (report.verdict, report.passed) == ("same_release", True)
    assert apps.prod.priced() == [] and apps.staging.priced() == []
    assert "the same release" in render_report(report)


def test_production_holding_no_quote_past_draft_has_no_baseline() -> None:
    report = _run(_apps(count=0))

    assert (report.verdict, report.why) == (
        "no_baseline",
        "production holds no final, bound or actioned quote",
    )


@pytest.mark.parametrize("which", ["prod", "staging"])
def test_an_app_with_its_quotes_closed_stops_the_run(which: str) -> None:
    apps = _apps()
    getattr(apps, which).quotes_open = False

    report = _run(apps)

    assert (report.verdict, report.passed) == ("stopped", False)
    assert f"{which}'s app has its quotes closed: the tables do not fit" == report.why


def test_an_app_without_a_sign_in_stops_the_run() -> None:
    host = FakeHost(STAGING)
    host.client_id = None

    report = _run(_apps(), staging=host)

    assert report.verdict == "stopped"
    assert "staging's app takes no requests" in str(report.why)


# ── The sample ────────────────────────────────────────────────────────────


def test_the_sample_is_productions_quotes_past_draft_listed_across_pages_and_cut() -> None:
    apps = _apps(count=300)

    report = _run(apps, sample=250)

    # Final last, which an app from before Bind, reading one stage, takes alone.
    asked = {"view": ["team"], "stage": ["actioned", "bound", "final"], "sort": ["saved"]}
    listed = [
        urllib.parse.parse_qs(urllib.parse.urlsplit(path).query)
        for method, path, _ in apps.prod.asked
        if path.startswith("/api/app/quotes?")
    ]
    assert listed == [
        {**asked, "limit": ["200"]},
        {**asked, "limit": ["50"], "cursor": ["200"]},
    ]
    assert (report.listed, len(report.quotes)) == (250, 250)
    assert report.quotes[0].label == "Q-000001/1"


def test_each_app_is_given_the_quote_as_production_holds_it_with_its_own_release() -> None:
    apps = _apps(count=1)

    report = _run(apps)

    assert apps.prod.priced() == apps.staging.priced() == [_given(_rows(1000.0))]
    for app in (apps.prod, apps.staging):
        [body] = [body for method, _, body in app.asked if method == "POST"]
        assert (body["release"], body["form_revision"]) == (app.release, app.form_revision)
    assert [quote.outcome for quote in report.quotes] == ["moved"]


def test_a_busy_app_is_asked_again_after_a_capped_wait() -> None:
    apps = _apps(count=1)
    apps.staging.queued[PRICE] = [_refused(503, "busy", retry_after="60")]
    clock = FakeClock()

    report = _run(apps, clock=clock)

    assert clock.slept == [10]
    assert report.quotes[0].outcome == "moved"


#: What an app starting from nothing can be asked and not answer: nothing at all, as the
#: request times out, or a 5xx its host gives while it pulls and starts the container.
_NOT_STARTED = [
    HttpAnswer(0, b"The read operation timed out"),
    HttpAnswer(500),
    HttpAnswer(502),
    _refused(503, "busy"),
    HttpAnswer(504),
]


@pytest.mark.parametrize("unanswered", _NOT_STARTED, ids=lambda answer: str(answer.status))
@pytest.mark.parametrize("which", ["prod", "staging"])
def test_an_app_that_is_starting_is_asked_again_until_it_answers(
    which: str, unanswered: HttpAnswer
) -> None:
    """An app its host has scaled to nothing starts as it is asked, and takes longer than one
    request has: its first request is asked again, a 503 more times than a busy app's is
    mid-run, and the run then compares as ever."""
    apps = _apps(count=2)
    getattr(apps, which).queued["/api/app/release"] = [unanswered] * (impacts.BUSY_TRIES + 3)
    clock = FakeClock()

    report = _run(apps, clock=clock)

    assert (report.verdict, report.passed) == ("compared", True)
    assert [quote.outcome for quote in report.quotes] == ["moved"] * 2
    assert clock.slept == [rollouts.POLL_SECONDS] * (impacts.BUSY_TRIES + 3)


@pytest.mark.parametrize(
    ("unanswered", "said"),
    [
        (HttpAnswer(0, b"timed out"), "no answer: timed out"),
        (HttpAnswer(502), "HTTP 502"),
        (_refused(503, "busy"), "HTTP 503: busy"),
    ],
    ids=["no-answer", "502", "503"],
)
@pytest.mark.parametrize("request_seconds", [0.0, 30.0], ids=["instant", "thirty-seconds"])
def test_an_app_that_never_answers_is_refused_after_its_time_to_start(
    unanswered: HttpAnswer, said: str, request_seconds: float
) -> None:
    apps = _apps(count=2)
    apps.prod.queued["/api/app/release"] = [unanswered] * 100
    clock = FakeClock()
    begun: list[float] = []

    def get(url: str, headers: Mapping[str, str]) -> HttpAnswer:
        if PROD in url:
            begun.append(clock.t)
            clock.t += request_seconds
        return apps.get(url, headers)

    report = impact(
        FakeHost(PROD),
        FakeHost(STAGING),
        sample=100,
        say=lambda _: None,
        get=get,
        send=apps.send,
        clock=clock.clock(),
    )

    assert (report.verdict, report.passed) == ("stopped", False)
    assert f"prod's app answered {said}, asked for 300 seconds" in str(report.why)
    assert not report.quotes
    # No request began once the five minutes had passed, however long each took; the last
    # one, begun within them, could finish.
    assert len(begun) > impacts.BUSY_TRIES
    assert max(begun) < impacts.START_TIMEOUT_SECONDS


@pytest.mark.parametrize(
    ("answer", "said"),
    [
        (_refused(401, "Sign in"), "HTTP 401: Sign in"),
        (HttpAnswer(302, b"", "/.auth/login/aad"), "HTTP 302"),
        (_refused(404, "no such route"), "HTTP 404: no such route"),
    ],
    ids=["sign-in-refused", "sign-in-redirect", "not-found"],
)
def test_an_answer_of_the_apps_at_first_contact_is_taken_at_once(
    answer: HttpAnswer, said: str
) -> None:
    """A sign-in refused or a redirect is the app's own answer, starting or not: it is not
    asked again."""
    apps = _apps(count=2)
    apps.prod.queued["/api/app/release"] = [answer]
    clock = FakeClock()

    report = _run(apps, clock=clock)

    assert (report.verdict, report.passed) == ("stopped", False)
    assert f"prod's app answered {said}." in str(report.why)
    assert "asked for" not in str(report.why)
    assert clock.slept == []


def test_the_runs_deadline_passing_as_an_app_starts_stops_it_as_out_of_time() -> None:
    """Two apps started from nothing can use the whole run between them, requests taking time
    as waits do: the run's own deadline still holds, and ends the asking."""
    apps = _apps(count=2)
    unanswered = HttpAnswer(0, b"timed out")
    # Staging answers on its eighth request, 310 seconds in, each taking the thirty seconds
    # a request has; production, refusing its connections in twelve, never answers.
    apps.staging.queued["/api/app/release"] = [unanswered] * 7
    apps.prod.queued["/api/app/release"] = [unanswered] * 100
    clock = FakeClock()

    def taking_time(url: str, headers: Mapping[str, str]) -> HttpAnswer:
        if url.endswith("/api/app/release"):
            clock.t += rollouts.REQUEST_TIMEOUT_SECONDS if STAGING in url else 12
        return apps.get(url, headers)

    report = impact(
        FakeHost(PROD),
        FakeHost(STAGING),
        sample=100,
        say=lambda _: None,
        get=taking_time,
        send=apps.send,
        clock=clock.clock(),
    )

    assert (report.verdict, report.passed) == ("stopped", False)
    assert "ran out of time" in str(report.why)
    # No wait was taken past the deadline; the last request, begun before it, could finish.
    assert clock.t < impacts.IMPACT_TIMEOUT_SECONDS + rollouts.REQUEST_TIMEOUT_SECONDS
    assert max(clock.slept) == rollouts.POLL_SECONDS


def test_an_app_still_busy_after_its_tries_stops_the_run() -> None:
    apps = _apps(count=2)
    apps.staging.queued[PRICE] = [_refused(503, "busy")] * impacts.BUSY_TRIES
    clock = FakeClock()

    report = _run(apps, clock=clock)

    assert clock.slept == [5, 5]
    assert (report.verdict, report.passed) == ("stopped", False)
    assert "staging's app answered HTTP 503: busy" in str(report.why)
    assert [quote.outcome for quote in report.quotes] == ["not_compared"] * 2


@pytest.mark.parametrize(
    ("answer", "said"),
    [
        (HttpAnswer(0, b"timed out"), "no answer: timed out"),
        (_refused(401, "Sign in"), "HTTP 401: Sign in"),
        (_refused(409, "drawn for another release"), "HTTP 409: drawn for another release"),
        (HttpAnswer(302, b"", "/.auth/login/aad"), "HTTP 302"),
        (_refused(503, "busy"), "HTTP 503: busy"),
    ],
    ids=["no-answer", "sign-in-refused", "release-changed", "sign-in-redirect", "busy"],
)
@pytest.mark.parametrize("route", ["/api/app/quotes/Q-000002/1/held", PRICE])
def test_production_failing_mid_run_stops_the_run_and_the_report_is_written(
    answer: HttpAnswer, said: str, route: str
) -> None:
    apps = _apps(count=3)
    # A busy answer stops the run only once it is still busy after its tries.
    failing = [answer] * (impacts.BUSY_TRIES if answer.status == 503 else 1)
    if route == PRICE:
        # The first quote's pricing answers; the second's fails.
        drawn = {"release": "p1", "form_revision": "rev-p1"}
        first = apps.prod.answer("POST", route, {**drawn, "held": _given(_rows(1.0))})
        apps.prod.asked.clear()
        apps.prod.queued[route] = [first, *failing]
    else:
        apps.prod.queued[route] = failing

    report = _run(apps)

    assert (report.verdict, report.passed) == ("stopped", False)
    assert report.why == f"prod's app answered {said}."
    assert [quote.outcome for quote in report.quotes] == ["moved", "not_compared", "not_compared"]
    text = render_report(report)
    assert "**The run stopped, and fails:**" in text
    assert "`Q-000003/1`: the run stopped" in text


def test_quotes_listed_before_a_later_page_fails_are_kept_not_compared() -> None:
    apps = _apps(count=300)
    query = "/api/app/quotes?view=team&stage=bound&stage=final&sort=saved&limit=200"
    first = apps.prod.answer("GET", query, None)
    apps.prod.asked.clear()
    apps.prod.queued["/api/app/quotes"] = [first, _refused(500, "boom")]

    report = _run(apps, sample=250)

    assert (report.verdict, report.listed) == ("stopped", 200)
    assert {quote.outcome for quote in report.quotes} == {"not_compared"}
    assert len(report.quotes) == 200
    assert apps.prod.priced() == []


@pytest.mark.parametrize(
    "page",
    [
        {"quotes": "Q-000001"},
        {"quotes": [{"reference": "Q-000001"}]},
        {"quotes": [{"reference": "Q-000001", "option": True}]},
        {"quotes": [], "next_cursor": 200},
    ],
    ids=["no-list", "no-option", "option-not-a-number", "cursor-not-text"],
)
def test_a_page_of_quotes_in_an_unknown_shape_stops_the_run(page: dict[str, Any]) -> None:
    apps = _apps()
    apps.prod.queued["/api/app/quotes"] = [_ok(page)]

    report = _run(apps)

    assert report.verdict == "stopped"
    assert "prod's app" in str(report.why)


@pytest.mark.parametrize(
    ("answer", "lacks"),
    [
        (HttpAnswer(200, b"<html>signed out</html>"), "tables"),
        (_ok({"request": {}}), "tables"),
        (_ok({"tables": []}), "tables"),
        (_ok({"tables": {"pricing_output": "500"}}), "tables"),
        (_ok({"tables": {"pricing_output": [500.0]}}), "tables"),
        (_ok({"tables": {}}), "charges"),
        (_ok({"tables": {}, "charge": {"premium": {"charged": None}}}), "charges"),
    ],
    ids=[
        "not-json",
        "no-tables",
        "tables-a-list",
        "rows-text",
        "row-not-a-row",
        "no-charge",
        "no-fee",
    ],
)
@pytest.mark.parametrize("which", ["prod", "staging"])
def test_a_pricing_answered_without_its_tables_or_its_charges_stops_the_run(
    answer: HttpAnswer, lacks: str, which: str
) -> None:
    apps = _apps(count=2)
    getattr(apps, which).queued[PRICE] = [answer]

    report = _run(apps)

    assert (report.verdict, report.passed) == ("stopped", False)
    assert report.why == f"{which}'s app answered a pricing without its {lacks}."
    assert [quote.outcome for quote in report.quotes] == ["not_compared"] * 2
    if which == "prod":
        assert apps.staging.priced() == []


@pytest.mark.parametrize(
    "staged", [_refused(422, "values refused"), _refused(500, "boom")], ids=["refused", "failed"]
)
def test_a_malformed_production_pricing_stops_the_run_before_staging_is_asked(
    staged: HttpAnswer,
) -> None:
    apps = _apps(count=1)
    apps.prod.queued[PRICE] = [_ok({})]
    apps.staging.queued[PRICE] = [staged]

    report = _run(apps)

    assert (report.verdict, report.passed) == ("stopped", False)
    assert report.why == "prod's app answered a pricing without its tables."
    assert apps.staging.priced() == []


@pytest.mark.parametrize("answer", [_ok({"quote": {}}), _ok({"rows": []})], ids=["none", "a-list"])
def test_a_quote_given_without_its_rows_stops_the_run(answer: HttpAnswer) -> None:
    apps = _apps(count=1)
    apps.prod.queued["/api/app/quotes/Q-000001/1/held"] = [answer]

    report = _run(apps)

    assert (report.verdict, report.passed) == ("stopped", False)
    assert report.why == "prod's app answered a quote without its rows."
    assert apps.prod.priced() == []


def test_a_404_that_is_not_the_apps_stops_the_run() -> None:
    apps = _apps(count=2)
    apps.prod.queued["/api/app/quotes/Q-000001/1/held"] = [HttpAnswer(404, b"<html>stopped</html>")]

    report = _run(apps)

    assert (report.verdict, report.why) == ("stopped", "prod's app answered HTTP 404.")


def test_a_release_answered_without_its_id_stops_the_run() -> None:
    apps = _apps()
    apps.staging.queued["/api/app/release"] = [_ok({"quotes": {"open": True}})]

    report = _run(apps)

    assert report.verdict == "stopped"
    assert report.why == "staging's app answered its release without an id and a form revision."


def test_a_quotes_page_production_does_not_answer_stops_the_run() -> None:
    apps = _apps()
    apps.prod.queued["/api/app/quotes"] = [_refused(500, "boom")]

    report = _run(apps)

    assert report.verdict == "stopped"
    assert "listed its quotes with HTTP 500" in str(report.why)


# ── Outcomes of a quote ───────────────────────────────────────────────────

DISTINCTIVE = "ZEBRA-CROSSING-9931"


def test_each_quote_outcome_is_named_and_a_staging_failure_fails_the_run() -> None:
    apps = _apps(count=5)
    refusal = _refused(422, f"exposure: {DISTINCTIVE!r} is not a number")
    apps.prod.rows.pop(("Q-000005", 1))

    def failed(incident: str) -> HttpAnswer:
        # As the app answers a pipeline failing on a quote: a fixed sentence and its incident.
        message = f"The pipeline failed on this quote (incident {incident}). {DISTINCTIVE}"
        return _refused(
            500, {"error_code": "pricing_failed", "message": message, "incident": incident}
        )

    apps.prod.queued[PRICE] = [
        _answered(500.0),
        failed("0123456789ab"),
        _answered(1500.0),
        _answered(2000.0),
    ]
    apps.staging.queued[PRICE] = [
        _answered(500.0),
        refusal,
        failed("ba9876543210"),
    ]

    report = _run(apps)

    assert [(quote.label, quote.outcome) for quote in report.quotes] == [
        ("Q-000001/1", "unchanged"),
        ("Q-000002/1", "baseline_failed"),
        ("Q-000003/1", "refused"),
        ("Q-000004/1", "failed"),
        ("Q-000005/1", "not_compared"),
    ]
    assert report.passed is False
    assert report.verdict == "compared"
    assert [quote.label for quote in report.failed] == ["Q-000004/1"]
    text = render_report(report)
    assert "**The run fails:** staging failed on a quote production prices." in text
    assert "`Q-000003/1`: HTTP 422: the release refuses the quote's values" in text
    # The incident each app's log holds the failure under, which the analyst reads there.
    assert (
        "`Q-000004/1`: HTTP 500: the pipeline failed on the quote (incident ba9876543210 in "
        "staging's log)" in text
    )
    assert (
        "`Q-000002/1`: HTTP 500: the pipeline failed on the quote (incident 0123456789ab in "
        "prod's log)" in text
    )
    assert "`Q-000005/1`: gone since it was listed" in text
    # No app's own words, which may quote the values typed, and no input value.
    assert DISTINCTIVE not in text
    assert "Acme" not in text and "1,000" not in text


def _not_opened(what: str) -> HttpAnswer:
    """An app refusing a quote whose rows its form cannot open, of which it says *what*."""
    return _refused(422, {"error_code": "quote_not_opened", "message": what})


def test_why_the_release_could_not_open_quotes_is_said_in_the_apps_words_once() -> None:
    """What a release does to a table is one reason, however many quotes it is of."""
    by_hand = "The release changes gear in a way its exported SQL leaves to be done by hand."
    stops = "gear.worth holds a value that does not convert to Integer."
    apps = _apps(count=5)
    apps.staging.queued[PRICE] = [
        _not_opened(by_hand),
        _answered(500.0),
        _not_opened(stops),
        _not_opened(by_hand),
    ]
    held = "What the quote holds in crew is not known."
    apps.prod.queued[PRICE] = [*(_answered(500.0) for _ in range(4)), _not_opened(held)]

    report = _run(apps)

    assert [quote.outcome for quote in report.quotes] == [
        *("not_compared", "unchanged", "not_compared", "not_compared", "baseline_failed")
    ]
    assert report.passed
    text = render_report(report)
    assert f"- `Q-000001/1`, `Q-000004/1`: {by_hand}\n- `Q-000003/1`: {stops}\n" in text
    assert f"- `Q-000005/1`: {held}\n" in text
    assert "| Not compared | 3 |" in text


def test_production_is_asked_for_the_rows_of_each_table_only_the_release_has() -> None:
    beside = [_table(name, ["worth"]) for name in ("gear & crew", "deck")]
    apps = _apps(count=1, form=_form(PRICING, *beside))

    _run(apps)

    [asked] = [path for _, path, _ in apps.prod.asked if "/held?" in path]
    assert asked == "/api/app/quotes/Q-000001/1/held?table=gear+%26+crew&table=deck"
    apps = _apps(count=1)
    _run(apps)
    assert [path for _, path, _ in apps.prod.asked if "/held" in path] == [
        "/api/app/quotes/Q-000001/1/held",
        PRICE,
    ]


# ── The deadline ──────────────────────────────────────────────────────────


def test_time_running_out_during_a_request_leaves_the_rest_not_compared() -> None:
    apps = _apps(count=4)
    clock = FakeClock()
    staged = apps.staging.pricing
    assert staged is not None

    def slow(rows: Any) -> HttpAnswer:
        clock.t += 350
        return staged(rows)

    apps.staging.pricing = slow
    apps.staging.queued[PRICE] = [_refused(500, "boom")]

    report = _run(apps, clock=clock)

    assert report.timed_out and report.verdict == "compared"
    assert [quote.outcome for quote in report.quotes] == [
        "failed",
        "moved",
        "moved",
        "not_compared",
    ]
    # The earlier failure still fails the run.
    assert report.passed is False
    assert "ran out of time" in render_report(report)


def test_a_wait_that_would_pass_the_deadline_is_not_taken() -> None:
    apps = _apps(count=2)
    clock = FakeClock()
    clock.t = 0.0
    apps.staging.queued[PRICE] = [_refused(503, "busy", retry_after="10")]

    def late(rows: Any) -> HttpAnswer:
        clock.t = IMPACT_TIMEOUT_SECONDS - 5
        return _answered(1.0)

    apps.prod.pricing = late

    report = _run(apps, clock=clock)

    assert clock.slept == []
    assert report.timed_out and report.passed
    assert [quote.outcome for quote in report.quotes] == ["not_compared", "not_compared"]


def test_time_running_out_before_the_quotes_are_listed_stops_the_run() -> None:
    apps = _apps()
    clock = FakeClock()
    clock.t = 0.0
    real = apps.prod.answer

    def slow(method: str, path: str, body: Any) -> HttpAnswer:
        if path.startswith("/api/app/form"):
            clock.t = IMPACT_TIMEOUT_SECONDS + 1
        return real(method, path, body)

    apps.prod.answer = slow  # type: ignore[method-assign]

    report = _run(apps, clock=clock)

    assert report.verdict == "stopped" and not report.timed_out
    assert "ran out of time before it priced a quote" in str(report.why)


# ── The fields compared ───────────────────────────────────────────────────


def test_both_apps_tokens_are_taken_before_either_app_is_asked() -> None:
    """A sign-in can ask for a token it does not hold yet only in its first minutes (a
    federated service connection's), so production's is taken before staging's answers,
    which can be slow, are read."""
    apps = _apps()
    clock = FakeClock()
    real = apps.staging.answer
    production = FakeHost(PROD)
    held: list[int] = []

    def slow(method: str, path: str, body: Any) -> HttpAnswer:
        held.append(production.tokens)
        if path.startswith("/api/app/form"):
            clock.t = IMPACT_TIMEOUT_SECONDS
        return real(method, path, body)

    apps.staging.answer = slow  # type: ignore[method-assign]

    report = _run(apps, prod=production, clock=clock)

    # Time ran out on staging's answers: production's token was held from the first of
    # them, and its app was never asked.
    assert report.verdict == "stopped"
    assert held and set(held) == {1}
    assert apps.prod.asked == []


def test_time_running_out_before_the_tokens_asks_azure_for_none() -> None:
    apps = _apps()
    clock = FakeClock()
    production, staging = FakeHost(PROD), FakeHost(STAGING)
    read = staging.state

    def slow() -> AppState:
        clock.t = IMPACT_TIMEOUT_SECONDS
        return read()

    staging.state = slow  # type: ignore[method-assign]

    report = _run(apps, prod=production, staging=staging, clock=clock)

    assert report.verdict == "stopped"
    assert (production.tokens, staging.tokens) == (0, 0)
    assert apps.prod.asked == [] and apps.staging.asked == []


# ── The report ────────────────────────────────────────────────────────────


def test_the_report_gives_percentages_only_between_numbers_from_a_non_zero_value() -> None:
    fields = SharedFields(
        (SharedTable("pricing_output", False, ("premium", "loading", "note", "credit"), ()),)
    )
    quote = impacts.QuoteImpact(
        "Q-1",
        1,
        "moved",
        moves=_compare(
            fields,
            {"pricing_output": [{"premium": 0.0, "loading": -200.0, "note": 5.0, "credit": None}]},
            {"pricing_output": [{"premium": 12.5, "loading": -100.0, "note": "n/a", "credit": 3}]},
        ).moves,
    )
    report = ImpactReport(
        impacts.Released("prod", "p1", COMMIT),
        impacts.Released("staging", "s1", None),
        100,
        listed=1,
        fields=fields,
        quotes=(quote,),
    )

    text = render_report(report)

    # From zero: the difference, no percent. A negative value's size is the denominator.
    assert "| `pricing_output.premium` |  | 0.00 | 12.50 | +12.50 |  |" in text
    assert "| `pricing_output.loading` |  | -200.00 | -100.00 | +100.00 | +50.00% |" in text
    # Across kinds, or from empty: neither.
    assert "| `pricing_output.note` |  | 5.00 | n/a |  |  |" in text
    assert "| `pricing_output.credit` |  | empty | 3 |  |  |" in text
    assert "| `pricing_output.loading` | 1 | +50.00% |  |" in text
    assert "| `pricing_output.premium` | 1 |  |  |" in text
    assert "| Production (now) | `p1` | `c0ffee000000` |" in text
    assert "| Staging (to approve) | `s1` | unrecorded |" in text


def test_the_report_lists_the_fields_only_one_release_has_once() -> None:
    apps = _apps(count=2)
    apps.staging.form = _form(_table("pricing_output", ["premium", "fee"]))

    text = render_report(_run(apps))

    assert text.count("`pricing_output.fee`") == 1
    assert "- Added in staging: `pricing_output.fee`" in text
    assert "| `pricing_output.premium` | 2 |  | -50.00% |" in text


def test_a_cell_keeps_its_table_whole() -> None:
    fields = SharedFields((SharedTable("t", False, ("why",), ()),))
    quote = impacts.QuoteImpact(
        "Q-1", 1, "moved", moves=_compare(fields, {}, {"t": [{"why": "a|b\nc"}]}).moves
    )
    report = ImpactReport(
        impacts.Released("prod", "p1", None),
        impacts.Released("staging", "s1", None),
        1,
        listed=1,
        fields=fields,
        quotes=(quote,),
    )

    assert "| `t.why` |  | empty | a\\|b c |  |  |" in render_report(report)


# ── The credential ────────────────────────────────────────────────────────


def test_the_credential_is_bounded_as_the_client_is() -> None:
    host = rollouts.AzureContainerApps(
        AppEnvironment("prod", "rg", "motor-prod"),
        AzureSignIn(
            "subscription",
            ServicePrincipal("00000000-0000-0000-0000-000000000000", "client", "secret"),
        ),
    )
    found: dict[str, Any] = {}

    def walk(value: Any, seen: set[int]) -> None:
        if id(value) in seen or not hasattr(value, "__dict__"):
            return
        seen.add(id(value))
        kind = type(value).__name__
        if kind == "_BoundedRetry":
            found["retry"] = value
        if kind == "ConnectionConfiguration":
            found["connection"] = value
        for each in vars(value).values():
            for item in each if isinstance(each, list) else [each]:
                walk(item, seen)

    walk(host._credential, set())

    assert (found["connection"].timeout, found["connection"].read_timeout) == (30, 30)
    assert (found["retry"].total_retries, found["retry"].backoff_max) == (2, 10)


# ── The command ───────────────────────────────────────────────────────────


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, runner: Any) -> Path:
    """A workbench project on Azure Container Apps, both hosted environments named, with the
    CI service principal's variables set."""
    from haute.cli import cli

    use_project(tmp_path)
    initialised = runner.invoke(
        cli, ["init", "--workbench", "--store", "sqlserver", "--sign-in", "password"]
    )
    assert initialised.exit_code == 0, initialised.output
    toml = tmp_path / "haute.toml"
    text = toml.read_text(encoding="utf-8")
    for name in ("staging", "prod"):
        text = text.replace(
            f'[workbench.app.{name}]\nresource_group = ""\ncontainer_app = ""\n',
            f'[workbench.app.{name}]\nresource_group = "pricing-rg"\n'
            f'container_app = "motor-{name}"\n',
        )
    toml.write_text(text, encoding="utf-8")
    for name in (rollouts.SUBSCRIPTION_VARIABLE, *rollouts.SERVICE_PRINCIPAL_VARIABLES):
        monkeypatch.setenv(name, f"value-of-{name.lower()}")
    return tmp_path


def _serve(monkeypatch: pytest.MonkeyPatch, apps: Apps, **hosts: FakeHost) -> None:
    made = {"prod": FakeHost(PROD), "staging": FakeHost(STAGING), **hosts}

    def make(environment: AppEnvironment, sign_in: AzureSignIn) -> FakeHost:
        assert sign_in.service_principal is not None
        assert sign_in.service_principal.client_secret == "value-of-azure_client_secret"
        return made[environment.name]

    monkeypatch.setattr(rollouts, "AzureContainerApps", make)
    monkeypatch.setattr(rollouts, "fetch", apps.get)
    monkeypatch.setattr(
        rollouts, "post", lambda url, headers, body, timeout: apps.send(url, headers, body)
    )


def test_the_cli_writes_the_report_and_passes_on_moved_prices(
    project: Path, monkeypatch: pytest.MonkeyPatch, runner: Any
) -> None:
    from haute.cli import cli

    _serve(monkeypatch, _apps(count=3))

    result = runner.invoke(cli, ["app", "impact", "--sample", "2"])

    assert result.exit_code == 0, result.output
    assert "✓ 2 of prod's final, bound and actioned quotes listed" in result.output
    report = (project / "impact_report.md").read_bytes()
    assert b"\r\n" not in report
    assert "## Quotes that moved" in report.decode("utf-8")


def test_the_cli_writes_the_report_for_a_first_release(
    project: Path, monkeypatch: pytest.MonkeyPatch, runner: Any
) -> None:
    from haute.cli import cli

    _serve(monkeypatch, _apps(), prod=FakeHost(PROD, recorded=False))

    result = runner.invoke(cli, ["app", "impact"])

    assert result.exit_code == 0, result.output
    assert "No baseline" in (project / "impact_report.md").read_text(encoding="utf-8")


def test_the_cli_fails_after_writing_the_report_when_staging_fails_a_quote(
    project: Path, monkeypatch: pytest.MonkeyPatch, runner: Any
) -> None:
    from haute.cli import cli

    apps = _apps(count=2)
    apps.staging.queued[PRICE] = [_refused(500, "boom")]
    _serve(monkeypatch, apps)

    result = runner.invoke(cli, ["app", "impact"])

    assert result.exit_code == 1
    assert "Q-000001/1: HTTP 500: the pipeline failed on the quote" in result.output
    text = (project / "impact_report.md").read_text(encoding="utf-8")
    assert "## Quotes staging failed on" in text and "## Quotes that moved" in text


def test_the_cli_fails_after_writing_the_report_when_the_run_stops(
    project: Path, monkeypatch: pytest.MonkeyPatch, runner: Any
) -> None:
    from haute.cli import cli

    apps = _apps()
    apps.staging.quotes_open = False
    _serve(monkeypatch, apps)

    result = runner.invoke(cli, ["app", "impact"])

    assert result.exit_code == 1
    assert "The impact stopped: staging's app has its quotes closed" in result.output
    assert (project / "impact_report.md").is_file()


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            lambda text: text.replace('host = "azure-container-apps"\n', ""),
            "[workbench.app].host must be one of azure-container-apps",
        ),
        (
            lambda text: text.replace('container_app = "motor-prod"', 'container_app = ""'),
            "[workbench.app.prod] leaves container_app empty",
        ),
    ],
    ids=["no-host", "prod-empty"],
)
def test_the_cli_refuses_before_any_host_and_writes_no_report(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    runner: Any,
    change: Callable[[str], str],
    message: str,
) -> None:
    from haute.cli import cli

    toml = project / "haute.toml"
    toml.write_text(change(toml.read_text(encoding="utf-8")), encoding="utf-8")
    _serve(monkeypatch, _apps())

    result = runner.invoke(cli, ["app", "impact"])

    assert result.exit_code == 1
    assert message in result.output
    assert not (project / "impact_report.md").exists()


def test_the_cli_refuses_unset_credentials_naming_each(
    project: Path, monkeypatch: pytest.MonkeyPatch, runner: Any
) -> None:
    from haute.cli import cli

    monkeypatch.delenv("AZURE_CLIENT_SECRET")
    _serve(monkeypatch, _apps())

    result = runner.invoke(cli, ["app", "impact"])

    assert result.exit_code == 1
    assert "set AZURE_CLIENT_SECRET too, to sign in as the CI service principal" in result.output
    assert not (project / "impact_report.md").exists()


@pytest.mark.parametrize("sample", ["0", "1001"])
def test_the_cli_takes_a_sample_from_one_to_a_thousand(
    project: Path, runner: Any, sample: str
) -> None:
    from haute.cli import cli

    result = runner.invoke(cli, ["app", "impact", "--sample", sample])

    assert result.exit_code == 2


# ── Two real apps ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("reference", "outcome", "reason"),
    [
        ("quote_reference", "unchanged", None),
        (
            "control_number",
            "not_compared",
            "The release renames the quote's reference from quote_reference to control_number. Its "
            "exported SQL does that in every table of the database, or in none where one has "
            "another column control_number, so what the quote will hold is not known.",
        ),
    ],
    ids=["the reference as it was", "the reference renamed"],
)
def test_a_change_moves_nothing_on_a_release_that_prices_as_production_does(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    reference: str,
    outcome: str,
    reason: str | None,
) -> None:
    """Though a rate moves under both, production having priced the policy before it did: each
    prices the policy and the change of it now, on the version of it production holds. One that
    renames the quote's reference too is not compared, and passes."""
    from tests._workbench_impact_apps import PROD_CODE, PROD_FORM, Release, TwoApps

    rates = tmp_path / "rates.csv"
    rates.write_text("by\n1.0\n", encoding="utf-8")
    amounts = (
        f"by = pl.read_csv({rates.as_posix()!r})['by'][0]\n"
        "df = policy_details_input.select("
        "full_term_premium=pl.col('exposure') / 2 * by, fee=pl.lit(0.0))"
    )
    named = json.loads(json.dumps(PROD_FORM).replace('"quote_reference"', f'"{reference}"'))
    releases = {
        "production": Release(PROD_FORM, PROD_CODE, amounts),
        "staging": Release(named, PROD_CODE, f"{amounts}  # another release than production's"),
    }
    with TwoApps(tmp_path, monkeypatch, **releases) as apps:
        apps.final_quote("Q-000001", vehicles="3", note="private", bound=True)
        apps.actioned_change("Q-000001")
        # One dated before it, so what is priced goes by every version of the term.
        apps.actioned_change("Q-000001", 2, "2027-02-01", exposure="2000")
        apps.cancelled("Q-000001", 3)
        apps.shown("Q-000001", 3)
        rates.write_text("by\n1.1\n", encoding="utf-8")

        report = impact(
            apps.prod_host,
            apps.staging_host,
            sample=10,
            say=lambda _: None,
            get=apps.get,
            send=apps.send,
        )

    assert (report.verdict, report.passed) == ("compared", True), report.why
    found = {quote.label: (quote.outcome, quote.reason, quote.moves) for quote in report.quotes}
    assert found == {f"Q-000001/{option}": (outcome, reason, ()) for option in (1, 2, 3, 4)}


#: The index of the policy's gear on the release a quote was saved on, on production's now and on
#: staging's: each its name, how it gets its values and its type, None where the form has no gear.
INDEXES: dict[str, tuple[tuple[str, str, str] | None, ...]] = {
    "gone since it was saved, and back by staging's": (
        ("line", "typed", "str"),
        None,
        ("line", "typed", "str"),
    ),
    "numbered by staging's": (
        ("line", "typed", "str"),
        ("line", "typed", "str"),
        ("line", "numbered", "str"),
    ),
    "numbered since it was saved": (
        ("line", "typed", "str"),
        ("line", "numbered", "str"),
        ("line", "numbered", "str"),
    ),
    "numbered since, and renamed by staging's": (
        ("line", "typed", "int"),
        ("line", "numbered", "int"),
        ("item_no", "numbered", "int"),
    ),
    "numbered since, and by name again": (
        ("line", "typed", "str"),
        ("line", "numbered", "str"),
        ("line", "typed", "str"),
    ),
    # Which production's form allows two of, so its app prices the quote without the third, and no
    # change of the policy, where staging's reads all three.
    "one of values since, and by name again": (
        ("line", "typed", "str"),
        ("line", "values", "str"),
        ("line", "typed", "str"),
    ),
}


@pytest.mark.parametrize("releases", INDEXES.values(), ids=INDEXES)
def test_staging_prices_a_quote_as_production_would_once_it_has_its_release(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    releases: tuple[tuple[str, str, str] | None, ...],
) -> None:
    """The pipeline prices a row by what it is known by. An MTA that changes none of the gear
    charges nothing on either, however the policy was kept."""
    from tests._workbench_impact_apps import STAGING, TwoApps

    saved, now, then = (_geared(*each or ()) for each in releases)
    then = replace(then, amounts=f"{then.amounts}  # another release than production's")
    answered: list[dict[str, Any]] = []
    with TwoApps(tmp_path, monkeypatch, production=saved, staging=then) as apps:

        def send(url: str, headers: Any, body: bytes) -> HttpAnswer:
            answer = apps.send(url, headers, body)
            if STAGING in url:
                answered.append(json.loads(answer.body))
            return answer

        named = ["4", "2", "5" if "int" in (releases[0] or ()) else "Hull"]
        worth = ({"worth": "10"}, {"worth": "100"}, {"worth": "7"})
        gear = [{"line": name, **row} for name, row in zip(named, worth, strict=True)]
        apps.final_quote("Q-1", vehicles="3", note="", bound=True, gear=gear)
        apps.actioned_change("Q-1", 1, "2027-06-01")
        apps.actioned_change("Q-1", 2, "2027-02-01")
        apps.cancelled("Q-1", 3)
        apps.release(now)

        report = impact(
            apps.prod_host,
            apps.staging_host,
            sample=10,
            say=lambda _: None,
            get=apps.get,
            send=send,
        )

        apps.release(then)
        compared = [
            quote.option for quote in report.quotes if quote.outcome in ("moved", "unchanged")
        ]
        reopened = [apps.shown("Q-1", option) for option in compared]

    assert [quote.option for quote in report.quotes] == [4, 3, 2, 1]
    # Removed presets rule out editable MTAs. The cancellation uses all the stored gear.
    assert compared == ([4, 1] if "values" in (releases[1] or ()) else [4, 3, 2, 1])
    of_each = [answer["charge"]["premium"]["charged"] for answer in answered]
    assert of_each == [answer["charge"]["premium"]["charged"] for answer in reopened]
    premiums = dict(zip(compared, of_each, strict=True))
    assert premiums[4] < 0
    for option in (2, 3):
        if option in premiums:
            assert premiums[option] == 0.0
    assert [answer["tables"] for answer in answered] == [answer["tables"] for answer in reopened]


def _geared(name: str = "", kind: str = "", type_: str = "") -> Any:
    """A release whose policy holds gear under an index *name* of a *kind* and *type_*, priced by
    each row's worth and what it is known by, 40 for a name that is no number; or none, with no
    *name*."""
    from tests._workbench_impact_apps import PROD_CODE, Release, column, form_of

    policy = [column("state"), column("exposure", "float"), column("vehicles"), column("note")]
    if not name:
        return Release(form_of(policy, [column("premium", "float")]), PROD_CODE)
    index: dict[str, Any] = {**column(name, type_), "index": kind}
    if kind == "values":
        source = {"file": "lines.csv", "column": "line"}
        index |= {"options": ["5", "4", "2"], "options_source": source}
    gear = {"name": "gear", "rows": "many", "inputs": [index, column("worth", "float")]}
    known = f"pl.col('{name}').cast(pl.String).cast(pl.Float64, strict=False).fill_null(40.0)"
    amounts = (
        f"df = gear_input.select(full_term_premium=({known} * "
        "pl.col('worth').fill_null(0.0)).sum(), fee=pl.lit(0.0))"
    )
    return Release(form_of(policy, [column("premium", "float")], gear), PROD_CODE, amounts)


def test_production_built_with_an_earlier_haute_gives_no_quote_to_compare(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its app has no such address, which is not a quote gone since it was listed."""
    from tests._workbench_impact_apps import TwoApps

    with TwoApps(tmp_path, monkeypatch) as apps:
        apps.final_quote("Q-1", vehicles="3", note="")

        report = impact(
            apps.prod_host,
            apps.staging_host,
            sample=10,
            say=lambda _: None,
            get=lambda url, headers: apps.get(url.replace("/held", "/unknown"), headers),
            send=lambda *_: pytest.fail("a quote was priced"),
        )

    assert (report.verdict, report.passed) == ("no_baseline", True)
    why = "production's app was built with an earlier Haute, which gives no quote to compare"
    assert report.why == why
    assert f"No baseline: {why}. Nothing was compared" in render_report(report)


def test_a_quote_staging_could_not_open_for_its_rows_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests._workbench_impact_apps import TwoApps

    production, staging = _geared("line", "typed", "int"), _geared("line", "numbered", "int")
    with TwoApps(tmp_path, monkeypatch, production=production, staging=staging) as apps:
        gear = [{"line": "1", "worth": "10"}, {"line": "10003", "worth": "100"}]
        apps.final_quote("Q-1", vehicles="3", note="", gear=gear)

        report = impact(
            apps.prod_host,
            apps.staging_host,
            sample=10,
            say=lambda _: None,
            get=apps.get,
            send=apps.send,
        )

    [quote] = report.quotes
    said = "HTTP 422: the release refuses the quote's values"
    assert (quote.outcome, quote.reason) == ("refused", said)
    assert report.passed


def test_quotes_are_not_compared_where_the_releases_script_leaves_their_table_to_be_changed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The vehicles, a text, are a number in the release, which SQLite's script leaves to be done
    by hand: no app knows what each quote will hold then."""
    from tests._workbench_impact_apps import PROD_CODE, PROD_FORM, Release, TwoApps

    form = json.loads(json.dumps(PROD_FORM))
    [policy] = [each for each in form["schema"]["tables"] if each["name"] == "policy_details"]
    [vehicles] = [each for each in policy["inputs"] if each["name"] == "vehicles"]
    vehicles["type"] = "int"
    with TwoApps(tmp_path, monkeypatch, staging=Release(form, PROD_CODE)) as apps:
        apps.final_quote("Q-1", vehicles="3", note="private")
        apps.final_quote("Q-2", vehicles="three", note="private")

        report = impact(
            apps.prod_host,
            apps.staging_host,
            sample=10,
            say=lambda _: None,
            get=apps.get,
            send=apps.send,
        )

    assert [quote.outcome for quote in report.quotes] == ["not_compared"] * 2, report.why
    assert report.passed
    assert (
        "- `Q-2/1`, `Q-1/1`: The release changes policy_details in a way its exported SQL leaves "
        "to be done by hand (vehicles: the database holds it as TEXT, not BIGINT), so what the "
        "quote will hold there is not known.\n"
    ) in render_report(report)


def test_saved_quotes_priced_on_two_real_apps_of_different_forms(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Production's form keeps a note; staging's drops it, adds an age and prices a quarter of the
    exposure, not half."""
    from tests._workbench_impact_apps import TwoApps

    with TwoApps(tmp_path, monkeypatch) as apps:
        apps.final_quote("Q-000001", vehicles="3", note="private")
        apps.final_quote("Q-000003", vehicles="3", note="private", bound=True)
        apps.actioned_change("Q-000003")
        apps.cancelled("Q-000003", 2)

        report = impact(
            apps.prod_host,
            apps.staging_host,
            sample=10,
            say=lambda _: None,
            get=apps.get,
            send=apps.send,
        )

    outcomes = {quote.label: quote for quote in report.quotes}
    assert report.verdict == "compared", report.why

    def moves(label: str) -> dict[str, tuple[Any, Any]]:
        assert outcomes[label].outcome == "moved"
        return {
            f"{move.table}.{move.column}": (move.before, move.after)
            for move in outcomes[label].moves
        }

    halved = (500.0, 250.0)
    assert moves("Q-000001/1") == {
        "transaction_details.full_term_premium": halved,
        "pricing_output.premium": halved,
        "transaction_details.premium_charged": halved,
        "transaction_details.total_charged": halved,
    }
    assert moves("Q-000003/1") == moves("Q-000001/1")
    # An MTA of 1,600 for 1,000 with 245 of 365 days left: each app prices both for itself.
    charged = (round(300 * 245 / 365, 2), round(150 * 245 / 365, 2))
    assert moves("Q-000003/2") == {
        "transaction_details.full_term_premium": (800.0, 400.0),
        "pricing_output.premium": (800.0, 400.0),
        "transaction_details.premium_charged": charged,
        "transaction_details.total_charged": charged,
    }
    # What the policy was charged is given back as it was charged, and neither app prices it.
    assert (outcomes["Q-000003/3"].outcome, outcomes["Q-000003/3"].moves) == ("unchanged", ())
    assert report.fields is not None and report.fields.added == ("pricing_output.fee",)
    assert "private" not in render_report(report)
