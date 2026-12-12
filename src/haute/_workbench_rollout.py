"""The hosted app rolled out and checked: ``haute app rollout`` (specs/workbench, Control flow 35).

A workbench project's CI rolls the Container App ``[workbench.app.<environment>]`` names to
one image, by digest, and leaves the switch to Azure, as single revision mode makes it: the
new release starts on a revision of its own beside the one running, which takes every
request until Azure finds the new one ready, then none, so an app is updated release after
release with its underwriters never without it. Nothing is stopped first: Azure starts a
stopped revision again as the next one is made, to serve until that one is ready. The hosted
check then holds the app to the release: its own revision answers, the host's sign-in stands
in front of it, and its quotes are open. A
release that fails is replaced by the one before; one whose quotes are closed because its
environment's tables do not fit its form yet stays, since the people who own the database
change them in SQL and the app opens its quotes once they fit. The release that stays is
recorded on the Container App as Azure tags, which ``--from`` reads to promote it.

The host is reached through the :class:`ContainerAppHost` protocol, which
:class:`AzureContainerApps` implements with the Azure SDK, and the app through :func:`fetch`,
so every step is tested against fakes of both. Everything that can be refused is refused
before anything changes. The guard against undoing another rollout is a read before each
write, best effort: Azure takes no conditional update of a Container App, so the generated
jobs, serialised per environment, are what keep two rollouts of one app apart.
"""

from __future__ import annotations

import base64
import http.client
import json
import os
import re
import secrets
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from haute._workbench_config import AppEnvironment, WorkbenchConfig, WorkbenchError

if TYPE_CHECKING:
    from azure.core.credentials import TokenCredential
    from azure.mgmt.appcontainers import ContainerAppsAPIClient

#: The variable naming the subscription the hosted apps are in.
SUBSCRIPTION_VARIABLE = "AZURE_SUBSCRIPTION_ID"
#: The variables the CI service principal is named in, its tenant, client ID and secret: with
#: the subscription's, the four secrets a GitHub or GitLab workbench project's CI is given.
SERVICE_PRINCIPAL_VARIABLES: tuple[str, ...] = (
    "AZURE_TENANT_ID",
    "AZURE_CLIENT_ID",
    "AZURE_CLIENT_SECRET",
)
#: The two ways a run signs in to Azure, as a refusal names them.
_SIGN_IN_WAYS = (
    f"set {', '.join(SERVICE_PRINCIPAL_VARIABLES)} to sign in as the CI service principal, or "
    "sign in through the Azure CLI (az login, or on Azure DevOps a service connection's step)"
)
#: How a refusal of the sign-in opens for a workbench project's commands.
_REACHING = "haute app rollout and haute app impact reach the apps on Azure"
#: An image named by digest: a tag can be pointed at other bytes, a digest cannot.
DIGEST_REFERENCE = re.compile(r"[a-z0-9][a-z0-9._:/-]*@sha256:[0-9a-f]{64}")
#: Azure's update and the new revision's provisioning, together.
ROLLOUT_TIMEOUT_SECONDS = 600
#: How long a provisioned revision's app may take to answer its health check.
HEALTH_TIMEOUT_SECONDS = 300
#: A rollback's update and provisioning, together.
RECOVERY_TIMEOUT_SECONDS = 600
#: Each request the hosted check sends.
REQUEST_TIMEOUT_SECONDS = 30
#: How often a revision and the app's health are asked again while waiting.
POLL_SECONDS = 10
#: How many times the Azure SDK retries a request, each within the request timeout.
_SDK_RETRIES = 2
#: The longest a request, its retries and their waits included, may take outside a deadline.
_CALL_TIMEOUT_SECONDS = 60
#: The longest the Azure SDK waits before a retry, whatever ``Retry-After`` Azure asks for:
#: a request's budget is checked only between its attempts.
_MAX_RETRY_WAIT_SECONDS = 10
#: Azure's limits on a resource's tags: how many it holds, and how long a value may be.
TAG_LIMIT = 50
TAG_VALUE_LIMIT = 256
#: The error code the app's quotes are closed with when the store's tables do not fit its form.
STORE_MISMATCH = "quote_store_mismatch"
#: The Azure tags a rollout records the release it leaves running under, on the Container App.
RECORD_TAGS: Mapping[str, str] = {
    "image": "haute-image",
    "release": "haute-release",
    "commit": "haute-commit",
}
#: The Azure tags a pricing API's staging checks record on its app as each passes: the image,
#: by digest, the smoke test passed, and the image the impact analysis, the last of them,
#: then passed (it checks only an image carrying the smoke test's). Every record of a release
#: written without them removes them, so a deploy's new image is unchecked until both pass.
SMOKE_TAG = "haute-smoke-passed"
CHECKED_TAG = "haute-checked"
#: Where a host's sign-in redirects a request it refuses: its own login path on the app's
#: address, or Microsoft's login host.
_SIGN_IN_PATH = "/.auth/login"
_MICROSOFT_LOGIN = "login.microsoftonline.com"
#: A revision's states that say it is provisioned, and that it cannot serve.
PROVISIONED = "Provisioned"
_FAILED_PROVISIONING = frozenset({"Failed"})
#: Running states of a revision that is not ready, whatever else Azure says of it: failed
#: or degraded (how a restarting container is reported, for seconds), and failed to activate
#: (its first replica did not start: reported of a release that could not start, five
#: minutes in and from then on). None ends a wait: Azure documents none as final.
_FAILED_RUNNING = frozenset({"Failed", "Degraded", "ActivationFailed"})


class RolloutError(WorkbenchError):
    """The rollout cannot go ahead, or failed: the message names what, and what was done."""


class QuotesClosedError(RolloutError):
    """The release stays, its quotes closed because its environment's tables do not fit its
    form: the release and each difference, for the database's owners to change in SQL."""

    def __init__(self, message: str, release: str, differences: tuple[str, ...]) -> None:
        super().__init__(message)
        self.release = release
        self.differences = differences


@dataclass(frozen=True, slots=True)
class Recorded:
    """The release a rollout recorded on an app: its image by digest, its id and its commit;
    and, on a pricing API's staging app, the image its smoke test passed (:data:`SMOKE_TAG`)
    and the image its checks passed in full (:data:`CHECKED_TAG`), each None until then."""

    image: str
    release: str
    commit: str
    smoke_passed: str | None = None
    checked: str | None = None


@dataclass(frozen=True, slots=True)
class RevisionState:
    """A revision of the app as the host reports it: *address* is the revision's own, at
    which requests reach it alone, whichever revision the app's address is answered by."""

    name: str
    image: str | None
    active: bool
    provisioning: str
    running: str
    address: str | None = None


@dataclass(frozen=True, slots=True)
class AppState:
    """The Container App as the rollout needs it: whether it keeps one revision active at a
    time, its containers' images, its address outside its Container Apps environment (None
    without external ingress), its latest revision
    and every active one, its Microsoft Entra ID registration's client ID (None without one),
    the names of its Azure tags, the release recorded on it (None without a whole record) and
    the registries it holds settings to pull from, each by its server in lower case."""

    single_revision: bool
    images: tuple[str, ...]
    address: str | None
    latest_revision: str | None
    active_revisions: tuple[str, ...]
    client_id: str | None
    tag_names: frozenset[str] = frozenset()
    recorded: Recorded | None = None
    #: Azure's latest ready revision: in single revision mode the one serving, while it is
    #: active. A revision on its way out can stay active beside it, taking no traffic.
    ready_revision: str | None = None
    #: A pricing API's deploy reads these before it builds; a rollout does not.
    registries: tuple[str, ...] = ()


class ContainerAppHost(Protocol):
    """One Container App, as the rollout reads and changes it. Every failure is a
    :class:`RolloutError` naming the app."""

    def state(self) -> AppState: ...

    def revision(self, name: str) -> RevisionState: ...

    def deactivate(self, name: str) -> None: ...

    def limit(self, seconds: float | None) -> None:
        """Bound every request from now on, retries and their waits included, to end within
        *seconds* from now, refusing one asked after; None lifts the bound."""
        ...

    def set_image(self, image: str, suffix: str, timeout: float) -> str:
        """Set the app's one container to *image* on a revision suffixed *suffix*, waiting on
        the host's update no longer than *timeout* seconds, and answer the revision made."""
        ...

    def record(self, recorded: Recorded) -> None:
        """Set the record's Azure tags on the app, keeping its other tags
        (:func:`record_tags`: the checks' tag removed when the record has none)."""
        ...

    def token(self, client_id: str) -> str:
        """A bearer token, as the run is signed in, for the app registration *client_id*."""
        ...


@dataclass(frozen=True, slots=True)
class HttpAnswer:
    """One answer of the hosted app: its status (0 when no server answered), its body, where
    a redirect points and how long a busy app asks to be left (``Retry-After``)."""

    status: int
    body: bytes = b""
    location: str | None = None
    retry_after: str | None = None


Fetch = Callable[[str, Mapping[str, str]], HttpAnswer]
#: One POST of a JSON body: the URL, the headers and the body.
Post = Callable[[str, Mapping[str, str], bytes], HttpAnswer]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def fetch(url: str, headers: Mapping[str, str]) -> HttpAnswer:
    """One GET of *url* with *headers* within :data:`REQUEST_TIMEOUT_SECONDS`, redirects not
    followed: a sign-in's redirect is an answer of its own. A request no server answers, or
    one that stalls, answers status 0 with the reason as its body."""
    return _send(urllib.request.Request(url, headers=dict(headers), method="GET"))


def post(
    url: str, headers: Mapping[str, str], body: bytes, *, timeout: float | None = None
) -> HttpAnswer:
    """One POST of the JSON *body* to *url* with *headers*, answered as :func:`fetch` answers,
    within *timeout* seconds (:data:`REQUEST_TIMEOUT_SECONDS` unless given)."""
    sent = {**headers, "Content-Type": "application/json"}
    return _send(urllib.request.Request(url, data=body, headers=sent, method="POST"), timeout)


def _send(request: urllib.request.Request, timeout: float | None = None) -> HttpAnswer:
    opener = urllib.request.build_opener(_NoRedirect)
    bound = REQUEST_TIMEOUT_SECONDS if timeout is None else timeout
    try:
        with opener.open(request, timeout=bound) as response:
            return HttpAnswer(
                response.status,
                response.read(),
                response.headers.get("Location"),
                response.headers.get("Retry-After"),
            )
    except urllib.error.HTTPError as error:
        # An error's status is its answer; a body that stalls or ends early is none.
        try:
            body = error.read()
        except (http.client.HTTPException, OSError):
            body = b""
        return HttpAnswer(
            error.code, body, error.headers.get("Location"), error.headers.get("Retry-After")
        )
    except (urllib.error.URLError, http.client.HTTPException, OSError) as error:
        # No server, a stall (a timeout is an OSError) or a body that ends early.
        return HttpAnswer(0, (str(error) or type(error).__name__).encode("utf-8"))


def forged_principal() -> dict[str, str]:
    """The headers a host's sign-in would set for a signed-in principal, roles included: the
    app accepts them when they reach it unchanged, so a host whose sign-in stands in front of
    the app must refuse a request carrying them unsigned."""
    claims = {
        "auth_typ": "aad",
        "name_typ": "name",
        "role_typ": "roles",
        "claims": [
            {"typ": "name", "val": "haute-rollout-check"},
            {"typ": "roles", "val": "haute-rollout-check"},
        ],
    }
    return {
        "X-MS-CLIENT-PRINCIPAL-NAME": "haute-rollout-check",
        "X-MS-CLIENT-PRINCIPAL-ID": "00000000-0000-0000-0000-000000000000",
        "X-MS-CLIENT-PRINCIPAL": base64.b64encode(json.dumps(claims).encode("utf-8")).decode(),
    }


@dataclass(frozen=True, slots=True)
class ServicePrincipal:
    """The CI service principal: its tenant, its client ID and its secret, never shown."""

    tenant_id: str
    client_id: str
    client_secret: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class AzureSignIn:
    """How a run signs in to Azure and the subscription it reads the apps in: as
    *service_principal*, or, without one, through the Azure CLI's own sign-in."""

    subscription: str
    service_principal: ServicePrincipal | None = None


def azure_sign_in(*, reaching: str = _REACHING) -> AzureSignIn:
    """The run's sign-in to Azure, from the environment: by what the job gives, never by
    what Azure then accepts. *reaching* opens a refusal: which commands reach Azure.

    All three of :data:`SERVICE_PRINCIPAL_VARIABLES` set are the CI service principal. None
    set is the Azure CLI's sign-in, which an Azure DevOps service connection's step makes and
    ``az login`` a person. :class:`RolloutError` names whatever is missing: the subscription,
    the rest of a service principal given in part (which is never read as the Azure CLI's),
    or, with none of the three and no ``az`` on the path, both ways.
    """
    subscription = os.environ.get(SUBSCRIPTION_VARIABLE, "").strip()
    given = {name: os.environ.get(name, "").strip() for name in SERVICE_PRINCIPAL_VARIABLES}
    unset = [name for name, value in given.items() if not value]
    every = ", ".join(SERVICE_PRINCIPAL_VARIABLES)
    missing: list[str] = []
    if not subscription:
        missing.append(f"set {SUBSCRIPTION_VARIABLE}, the subscription the apps are in")
    principal: ServicePrincipal | None = None
    if not unset:
        principal = ServicePrincipal(*given.values())
    elif len(unset) < len(given):
        missing.append(
            f"set {', '.join(unset)} too, to sign in as the CI service principal, or none of "
            f"{every}, to sign in through the Azure CLI"
        )
    elif shutil.which("az") is None:
        missing.append(f"{_SIGN_IN_WAYS}, which is not on the path here")
    elif not subscription:
        # Nothing was given at all, a job whose secrets were never set: the whole sign-in
        # is named with the subscription, whether or not the Azure CLI is signed in.
        missing.append(_SIGN_IN_WAYS)
    if missing:
        raise RolloutError(f"{reaching}: " + "; ".join(missing) + ".")
    return AzureSignIn(subscription, principal)


def _credential(sign_in: AzureSignIn) -> TokenCredential:
    """The credential *sign_in* takes tokens from, each request bounded as the client's are.

    A service principal's asks Microsoft Entra ID itself: each attempt's connection and read,
    the retries and their waits. The Azure CLI's asks ``az`` for each token, and so holds
    whatever sign-in ``az`` has, a service connection's (with a secret or federated) or a
    person's, for the account the subscription is in; ``az`` is given the request's bound.
    """
    principal = sign_in.service_principal
    if principal is None:
        from azure.identity import AzureCliCredential

        return AzureCliCredential(
            subscription=sign_in.subscription, process_timeout=REQUEST_TIMEOUT_SECONDS
        )
    from azure.identity import ClientSecretCredential

    return ClientSecretCredential(
        principal.tenant_id,
        principal.client_id,
        principal.client_secret,
        connection_timeout=REQUEST_TIMEOUT_SECONDS,
        read_timeout=REQUEST_TIMEOUT_SECONDS,
        retry_policy_class=_bounded_retry(),
        retry_total=_SDK_RETRIES,
        retry_backoff_max=_MAX_RETRY_WAIT_SECONDS,
    )


def app_environment(config: WorkbenchConfig, name: str) -> AppEnvironment:
    """The hosted environment *name*'s app, as ``[workbench.app.<name>]`` names it: refused for
    a project without a workbench, with an app host the rollout does not reach, or naming no
    such environment or leaving its resource group or Container App empty."""
    if not config.enabled:
        raise RolloutError("This project has no workbench: it hosts no app.")
    if config.app_host != "azure-container-apps":
        raise RolloutError(
            "haute app rollout and haute app impact reach an app on Azure Container Apps: set "
            f'[workbench.app] host = "azure-container-apps" in haute.toml (it is '
            f"{config.app_host!r})."
        )
    found = next((each for each in config.app_environments if each.name == name), None)
    if found is None:
        raise RolloutError(
            f"haute.toml names no [workbench.app.{name}]: name the resource group and the "
            f"Container App {name}'s app runs as there."
        )
    empty = [key for key in ("resource_group", "container_app") if not getattr(found, key)]
    if empty:
        raise RolloutError(
            f"[workbench.app.{name}] leaves {' and '.join(empty)} empty: fill them in with the "
            "Container App your IT team runs the app as."
        )
    return found


def head_commit(project_dir: Path) -> str:
    """The commit checked out in *project_dir*, which the rollout records; refused when git
    names none."""
    from haute._git_core import _run_git_ok, git_binary_available

    named, commit = (
        _run_git_ok("rev-parse", "HEAD", cwd=project_dir) if git_binary_available() else (False, "")
    )
    if not named or not commit:
        raise RolloutError(
            "A rollout records the commit it rolls out, and git names none here: run it in a "
            "clone of the project with git installed and a commit checked out."
        )
    return commit


@dataclass(frozen=True, slots=True)
class PromotionRemedies:
    """What a refusal to promote tells its reader to do, each with ``{source}`` where the
    source is named: put a release on it for the first time, put one on it again, and what
    to do when it runs another commit than the one checked out."""

    first: str
    again: str
    other_commit: str


#: A workbench rollout's remedies: ``haute app rollout`` is what puts a release on an app.
ROLLOUT_REMEDIES = PromotionRemedies(
    first="roll {source} out first, with haute app rollout.",
    again="roll {source} out again.",
    other_commit="promote the commit {source} runs, or roll {source} out to this one first.",
)


def promoted_release(
    source: ContainerAppHost,
    source_name: str,
    commit: str,
    remedies: PromotionRemedies = ROLLOUT_REMEDIES,
) -> Recorded:
    """The release promoted from *source*: the one its record names, refused when the record
    is missing, names an image other than by digest or another commit than *commit*, or
    *source* does not run it. Each refusal ends with what *remedies* says to do."""
    first, again, other = (
        each.format(source=source_name)
        for each in (remedies.first, remedies.again, remedies.other_commit)
    )
    state = source.state()
    recorded = state.recorded
    if recorded is None:
        raise RolloutError(f"{source_name}'s app records no release: {first}")
    if not DIGEST_REFERENCE.fullmatch(recorded.image):
        raise RolloutError(
            f"{source_name}'s app records {recorded.image!r}, which names no image by digest: "
            f"{again}"
        )
    if recorded.commit != commit:
        raise RolloutError(
            f"{source_name} runs commit {recorded.commit[:12]}, not {commit[:12]}, the commit "
            f"checked out: {other}"
        )
    latest = source.revision(state.latest_revision) if state.latest_revision else None
    if latest is None or not latest.active or latest.image != recorded.image:
        raise RolloutError(
            f"{source_name}'s app does not run the release it records ({recorded.image}): {again}"
        )
    return recorded


def promoted(source: ContainerAppHost, source_name: str, commit: str) -> str:
    """The image ``--from source_name`` rolls out: the one *source*'s record names, refused
    when the record is missing, names an image other than by digest or another commit than
    *commit*, or *source* does not run it."""
    return promoted_release(source, source_name, commit).image


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _random_hex() -> str:
    return secrets.token_hex(3)


@dataclass(frozen=True, slots=True)
class Clock:
    """Time as the rollout waits on it: a monotonic reading, a sleep, the UTC time and the
    random part a revision's suffix is named with."""

    now: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    utc: Callable[[], datetime] = _utc_now
    random: Callable[[], str] = _random_hex


#: The clock a rollout runs on outside tests.
CLOCK = Clock()


def revision_suffix(clock: Clock) -> str:
    """A revision suffix of a rollout's own: ``h``, the UTC time to the second and six random
    hex digits, so two rollouts in one second never share one."""
    return "h" + clock.utc().strftime("%y%m%d%H%M%S") + clock.random()


def wait_serving(
    host: ContainerAppHost, name: str, deadline: float, clock: Clock, budget: int
) -> RevisionState:
    """Wait until Azure sends the app's requests to revision *name* and reports it healthy:
    until it is the app's latest ready revision, its provisioning not failed and its running
    state neither failed nor degraded. A revision Azure calls provisioned is not serving
    yet: in single revision mode the one before it takes every request until this one is
    ready (measured: provisioned 9 seconds after the update, latest ready after 38).

    Only the *deadline* (*budget* seconds) fails the wait. A report that the revision
    failed, is degraded or failed to activate (:data:`_FAILED_RUNNING`) is not ready yet,
    never a verdict and never a pass: Azure reports a healthy revision failed for the
    seconds it restarts one of its containers, and running again after, and documents no
    such state as final. The failure names the states last read and the revision Azure
    still serves, or, for the latest ready revision still reported unhealthy, that.
    Answers the revision.

    Nothing is read once the deadline has passed, unless nothing was read yet: the host's
    bound ends with it and refuses a request asked after. A reading the bound cut short, one
    of its two reads refused or failed as the deadline passed, is left out too. Either way
    the last whole reading stands, with the states the failure is there to say.
    """
    revision: RevisionState | None = None
    serving: str | None = None
    while True:
        if revision is None or clock.now() < deadline:
            try:
                read = host.revision(name)
                sent = host.state().ready_revision
            except RolloutError:
                if revision is None or clock.now() < deadline:
                    raise
            else:
                revision, serving = read, sent
        assert revision is not None
        unhealthy = (
            revision.provisioning in _FAILED_PROVISIONING or revision.running in _FAILED_RUNNING
        )
        if clock.now() >= deadline:
            reported = f"provisioning {revision.provisioning}, running {revision.running}"
            if serving == name and unhealthy:
                raise RolloutError(
                    f"The revision {name} takes the app's requests, but Azure still reported "
                    f"it unhealthy after {budget} seconds ({reported})."
                )
            raise RolloutError(
                f"The revision {name} was not ready to take the app's requests within "
                f"{budget} seconds ({reported}): Azure still sends them to "
                f"{serving or 'no revision'}."
            )
        if serving == name and not unhealthy:
            return revision
        clock.sleep(POLL_SECONDS)


def _answered(
    get: Fetch,
    address: str,
    signed: Mapping[str, str],
    revision: str,
    deadline: float,
    clock: Clock,
    asked: str,
) -> str:
    """The release *revision* names in ``/health`` at *address*, asked signed in every
    :data:`POLL_SECONDS` until that revision answers it or the *deadline* passes: no request
    starts once it has, and one started before it may finish under its own bound. The app
    says in ``/health`` which revision it runs as: an answer from another revision says
    nothing of this one and is asked again, never taken for it. *asked* says what was."""
    health: HttpAnswer | None = None
    answering: object = None
    while True:
        if clock.now() >= deadline:
            if health is None:
                raise RolloutError(_spent(f"{asked} was not asked"))
            by = f" from the revision {answering}" if isinstance(answering, str) else ""
            # No server answered at all: the address is one this machine cannot reach.
            unreached = (
                f" The machine that runs the rollout must reach https://{address}: each "
                "revision has an address of its own under its Container Apps environment's "
                "domain, beside the app's."
                if health.status == 0
                else ""
            )
            raise RolloutError(
                f"{asked} was not answered by the revision {revision} within "
                f"{HEALTH_TIMEOUT_SECONDS} seconds (last answer: {_said(health)}{by}).{unreached}"
            )
        health = get(f"https://{address}/health", signed)
        said = _json(health) if health.status == 200 else {}
        release, answering = said.get("release"), said.get("revision")
        if isinstance(release, str) and release and answering == revision:
            return release
        clock.sleep(POLL_SECONDS)


def _spent(what: str) -> str:
    """The failure of a request the hosted check did not start, its time spent before it."""
    return f"{what}: the hosted check's {HEALTH_TIMEOUT_SECONDS} seconds were spent before it."


def _asked(
    get: Fetch,
    url: str,
    headers: Mapping[str, str],
    deadline: float,
    clock: Clock,
    unsent: str,
    what: str,
) -> HttpAnswer:
    """The app's answer to one request of the hosted check. While no server answers, or the
    answer is a 5xx, the request is asked again every :data:`POLL_SECONDS`: a host
    restarting a container answers so for a moment, which says nothing of the app, and one
    dropped request must not put a good release back. Any other answer is the app's and is
    answered as it comes, for the caller to judge, whatever came before it.

    No request starts once the *deadline* has passed. *unsent* is the failure of a request
    never sent; one sent and never answered fails naming *what* was asked and the last
    answer, as an app that gave no answer and never as one that answered wrongly.
    """
    last: HttpAnswer | None = None
    while True:
        if clock.now() >= deadline:
            if last is None:
                raise RolloutError(_spent(unsent))
            raise RolloutError(
                f"The app gave no answer to {what} within the hosted check's "
                f"{HEALTH_TIMEOUT_SECONDS} seconds (last answer: {_said(last)})."
            )
        last = get(url, headers)
        if not unanswered(last):
            return last
        clock.sleep(POLL_SECONDS)


def hosted_check(
    get: Fetch, address: str, token: str, clock: Clock = CLOCK, *, revision: RevisionState
) -> str:
    """Hold *revision* of the app at *address* to its release, then the app's address to that
    revision. Answers the release id; :class:`QuotesClosedError` when the quotes are closed
    because the store's tables do not fit the form, :class:`RolloutError` otherwise.

    Every request of the check goes to the revision's own address, where it alone answers,
    so none can be answered by the revision before it: ``/health`` answers signed in, naming
    the revision; a forged principal is refused by the host; and the signed-in app answers
    the same release with its quotes open. The app's own address, the one its underwriters
    use, is then asked until that revision answers it, since Azure's routes follow its
    switch. One deadline holds for the whole check: no request of it starts once the
    deadline has passed, and one started before it may finish under its own bound. The
    forged request and the signed one are asked again within it while they go unanswered
    (:func:`_asked`); an answer of the app's is judged at once. Quotes closed by a store
    mismatch are said only after the app's address has answered as the revision, like a
    release that passes: both stay, and both are recorded.
    """
    own = revision.address
    if own is None:
        raise RolloutError(
            f"Azure names no address for the revision {revision.name}: the hosted check asks "
            "the revision itself."
        )
    signed = {"Authorization": f"Bearer {token}"}
    deadline = clock.now() + HEALTH_TIMEOUT_SECONDS
    release = _answered(
        get, own, signed, revision.name, deadline, clock, "The revision's health check"
    )
    forged = _asked(
        get,
        f"https://{own}/api/app/release",
        forged_principal(),
        deadline,
        clock,
        "The forged principal was not sent",
        "the request that forges a signed-in principal",
    )
    if not _refused(forged, own, address):
        raise RolloutError(
            "The app answered a request that forged a signed-in principal "
            f"({_said(forged)}): its host's built-in authentication must stand in front of it."
        )
    answer = _asked(
        get,
        f"https://{own}/api/app/release",
        signed,
        deadline,
        clock,
        "The signed-in release was not asked",
        "the signed-in request for its release",
    )
    if answer.status != 200:
        raise RolloutError(
            f"Signed in as the CI service principal, the app answered {_said(answer)}: your IT "
            "team lets the service principal sign in to it through the built-in authentication."
        )
    body = _json(answer)
    if body.get("id") != release:
        raise RolloutError(
            f"The app answered release {body.get('id')!r} after its health check named {release!r}."
        )
    quotes = body.get("quotes")
    if not isinstance(quotes, dict):
        raise RolloutError("The app's release answered no state of its quotes.")
    closed: QuotesClosedError | None = None
    if quotes.get("open") is not True:
        message = str(quotes.get("message") or "no reason given")
        if quotes.get("error_code") != STORE_MISMATCH:
            raise RolloutError(f"The app's quotes are closed: {message}")
        differences = tuple(str(each) for each in quotes.get("differences") or ())
        closed = QuotesClosedError(
            f"Release {release} runs with its quotes closed: {message}"
            + "".join(f"\n  - {each}" for each in differences),
            release,
            differences,
        )
    # A release that stays, its quotes open or closed by a mismatch, is one the app's own
    # address answers as: proved before either is said.
    _answered(get, address, signed, revision.name, deadline, clock, "The app's own address")
    if closed is not None:
        raise closed
    return release


def _refused(answer: HttpAnswer, *addresses: str) -> bool:
    """Whether the host refused a request: 401, 403, or a redirect to its sign-in, one of the
    app's own *addresses* (the one asked, a revision's, or the app's; or a relative location)
    under ``/.auth/login``, or Microsoft's login host over https."""
    if answer.status in (401, 403):
        return True
    if not 300 <= answer.status < 400 or not answer.location:
        return False
    where = urllib.parse.urlsplit(answer.location)
    host = (where.hostname or "").lower()
    if host == _MICROSOFT_LOGIN:
        return where.scheme == "https"
    own = (not where.netloc and not where.scheme) or (
        where.scheme == "https" and host in {address.lower() for address in addresses}
    )
    return own and (where.path == _SIGN_IN_PATH or where.path.startswith(_SIGN_IN_PATH + "/"))


def _json(answer: HttpAnswer) -> dict[str, Any]:
    try:
        payload = json.loads(answer.body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def unanswered(answer: HttpAnswer) -> bool:
    """Whether *answer* is no answer of the app's: no server answered, or the answer is a
    5xx, which a host between gives while it starts or restarts a container. It says nothing
    of the app, so a request that must be answered is asked again; the hosted check's rule,
    and the impact's for an app's first contact."""
    return answer.status == 0 or 500 <= answer.status < 600


def _said(answer: HttpAnswer) -> str:
    if answer.status == 0:
        return f"no answer: {answer.body.decode('utf-8', 'replace')}"
    return f"HTTP {answer.status}"


def _preflight(state: AppState, environment: str, image: str) -> str:
    """Refuse an app the rollout cannot roll out and check, before anything changes; answers
    the Entra ID client ID the check's token is asked for."""
    if not state.single_revision:
        raise RolloutError(
            f"{environment}'s app keeps several revisions active: a rollout needs single "
            "revision mode, so two releases never take traffic at once."
        )
    if len(state.images) != 1:
        raise RolloutError(
            f"{environment}'s app runs {len(state.images)} containers: a rollout sets the one "
            "container the app's release runs in."
        )
    if state.address is None:
        raise RolloutError(
            f"{environment}'s app takes no requests from outside its Container Apps "
            "environment: the hosted check needs its external ingress."
        )
    if state.client_id is None:
        raise RolloutError(
            f"{environment}'s app signs no one in through Microsoft Entra ID: the app needs "
            "its built-in authentication, and the hosted check signs in through it."
        )
    if len(image) > TAG_VALUE_LIMIT:
        raise RolloutError(
            f"The image reference is {len(image)} characters, past the {TAG_VALUE_LIMIT} an "
            "Azure tag holds, so the release could not be recorded: use a shorter registry path."
        )
    if len(state.tag_names | set(RECORD_TAGS.values())) > TAG_LIMIT:
        raise RolloutError(
            f"{environment}'s app has {len(state.tag_names)} Azure tags, and the release's "
            f"record needs {len(RECORD_TAGS)} of the {TAG_LIMIT} Azure allows: remove some."
        )
    return state.client_id


@dataclass(slots=True)
class _Run:
    """One rollout: the host, the app's address, the token, the transport and the clock."""

    host: ContainerAppHost
    environment: str
    address: str
    token: str
    get: Fetch
    clock: Clock
    say: Callable[[str], None]
    steps: list[str] = field(default_factory=list)

    def check(self, revision: RevisionState) -> str:
        return hosted_check(self.get, self.address, self.token, self.clock, revision=revision)

    def record(self, ours: str | None, recorded: Recorded) -> None:
        """Record the release on the app, while *ours* is still its latest revision."""
        latest = self.host.state().latest_revision
        if latest != ours:
            raise RolloutError(
                f"Another change made {latest} the app's latest revision before the release was "
                "recorded: nothing was recorded or undone."
            )
        self.host.record(recorded)
        self.say(f"  ✓ Recorded release {recorded.release} on {self.environment}'s app")


def rollout(
    host: ContainerAppHost,
    *,
    environment: str,
    image: str,
    commit: str,
    say: Callable[[str], None],
    get: Fetch = fetch,
    clock: Clock = CLOCK,
) -> str:
    """Roll *host* to *image* for *environment*'s app, check it, and record the release that
    stays; answers its id (specs/workbench, Control flow 35)."""
    if not DIGEST_REFERENCE.fullmatch(image):
        raise RolloutError(
            f"{image!r} names no image by digest (<repository>@sha256:...): a tag can be "
            "pointed at other bytes, so a rollout takes the digest haute app build --push "
            "printed."
        )
    state = host.state()
    client_id = _preflight(state, environment, image)
    assert state.address is not None
    run = _Run(host, environment, state.address, host.token(client_id), get, clock, say)
    previous = state.latest_revision
    latest = host.revision(previous) if previous else None
    if (
        latest is not None
        and latest.active
        and latest.provisioning == PROVISIONED
        and latest.image == image
    ):
        return _recheck(run, latest, image, commit)

    # The image the app served, which a failure puts back: its serving revision's, Azure's
    # latest ready one while it is active, not its template's (which a failed update of
    # Azure's own can leave naming another) nor another active revision's on its way out.
    serving = state.ready_revision if state.ready_revision in state.active_revisions else None
    kept = host.revision(serving).image if serving is not None else None
    suffix = revision_suffix(clock)
    deadline = clock.now() + ROLLOUT_TIMEOUT_SECONDS
    host.limit(ROLLOUT_TIMEOUT_SECONDS)
    made: str | None = None
    try:
        # Nothing is stopped first: Azure keeps the revision before serving until this one
        # is ready, and starts it again when it was stopped.
        made = host.set_image(image, suffix, max(0.0, deadline - clock.now()))
        say(f"  ✓ Started the revision {made} on {image}")
        started = wait_serving(host, made, deadline, clock, ROLLOUT_TIMEOUT_SECONDS)
        say(f"  ✓ The revision {made} takes the app's requests")
        release = run.check(started)
    except QuotesClosedError as closed:
        host.limit(None)
        run.record(made, Recorded(image, closed.release, commit))
        raise
    except RolloutError as failure:
        # One recovery deadline, from here: the ownership read, the update and the wait.
        recovery = clock.now() + RECOVERY_TIMEOUT_SECONDS
        host.limit(RECOVERY_TIMEOUT_SECONDS)
        try:
            undone = roll_back(host, suffix, previous, kept, recovery, clock, say)
        finally:
            host.limit(None)
        raise RolloutError(f"{failure} {undone}") from failure
    host.limit(None)
    say(f"  ✓ Release {release} runs on {environment}, its quotes open")
    run.record(made, Recorded(image, release, commit))
    return release


def _recheck(run: _Run, latest: RevisionState, image: str, commit: str) -> str:
    """A re-run: the app's latest revision already runs *image*, so nothing is rolled; it is
    waited on as a rollout's revision is, checked and recorded, and a failure undoes
    nothing."""
    run.say(f"  ✓ {run.environment} already runs {image}: checking it, changing nothing")
    unchanged = f"Nothing was changed: {run.environment} runs as it did."
    # The wait has a rollout's deadline, and the host its bound, so no read outlasts it.
    deadline = run.clock.now() + ROLLOUT_TIMEOUT_SECONDS
    run.host.limit(ROLLOUT_TIMEOUT_SECONDS)
    try:
        serving = wait_serving(run.host, latest.name, deadline, run.clock, ROLLOUT_TIMEOUT_SECONDS)
        release = run.check(serving)
    except QuotesClosedError as closed:
        run.host.limit(None)
        run.record(latest.name, Recorded(image, closed.release, commit))
        raise
    except RolloutError as failure:
        run.host.limit(None)
        raise RolloutError(f"{failure} {unchanged}") from failure
    run.host.limit(None)
    run.record(latest.name, Recorded(image, release, commit))
    return release


def roll_back(
    host: ContainerAppHost,
    suffix: str,
    previous: str | None,
    kept: str | None,
    deadline: float,
    clock: Clock,
    say: Callable[[str], None],
) -> str:
    """Put the image the app served back on a revision of its own (the image alone: the
    template is the app's as it stands) and wait until Azure serves it, by *deadline*,
    unless another change has made a revision other than this rollout's (suffixed *suffix*)
    or the one it started from (*previous*) the app's latest; answers what was done, for the
    failure's message, a recovery that fails too named beside the app's state as last read.

    The failed revision is not stopped first: Azure sends the requests to the kept image's
    revision once it is ready and stops the failed one itself, and would start a stopped one
    again meanwhile. With no image to go back to it is stopped, which holds since no
    revision follows it. When the update made no revision the kept image is set again all
    the same: an update Azure answered late may still land.
    """
    try:
        latest = host.state().latest_revision
        ours = latest if latest is not None and latest.endswith(f"--{suffix}") else None
        if ours is None and latest != previous:
            return (
                f"Another change made {latest} the app's latest revision meanwhile, so nothing "
                "was undone."
            )
        if kept is None:
            if ours is None:
                return "No revision served before it, and none was made: nothing was changed."
            host.deactivate(ours)
            say(f"  ✓ Stopped the failed revision {ours}")
            return "No revision served before it, so nothing runs: the failed revision is stopped."
        back = host.set_image(kept, revision_suffix(clock), max(0.0, deadline - clock.now()))
        wait_serving(host, back, deadline, clock, RECOVERY_TIMEOUT_SECONDS)
    except RolloutError as failure:
        return (
            f"Putting the previous release ({kept}) back failed too: {failure} {_last_state(host)}"
        )
    say(f"  ✓ Put the previous release back on the revision {back}")
    return f"The previous release ({kept}) runs again, on the revision {back}."


def _last_state(host: ContainerAppHost) -> str:
    """The app's state after a failed recovery, read outside the spent deadline, or why it
    could not be read."""
    host.limit(None)
    try:
        last = host.state()
    except RolloutError as unread:
        return f"The app's state could not be read afterwards: {unread}"
    return (
        f"The app's latest revision is {last.latest_revision}; active: "
        f"{', '.join(last.active_revisions) or 'none'}."
    )


@contextmanager
def _azure(what: str) -> Iterator[None]:
    """An Azure SDK failure while doing *what*, said as a :class:`RolloutError`; the Azure
    CLI having no sign-in to give, which a run finds only as it asks for its first token,
    said naming both ways to sign in."""
    from azure.core.exceptions import AzureError
    from azure.identity import CredentialUnavailableError

    try:
        yield
    except CredentialUnavailableError as error:
        raise RolloutError(
            f"The run signs in to Azure through the Azure CLI, which gave it no sign-in "
            f"({error.message}): {_SIGN_IN_WAYS}."
        ) from error
    except AzureError as error:
        message = getattr(error, "message", None) or str(error)
        raise RolloutError(f"Azure could not {what}: {message}") from error


class AzureContainerApps:
    """A Container App on Azure, through ``azure-mgmt-appcontainers``, in the subscription
    *sign_in* names and signed in as it says (:func:`_credential`)."""

    def __init__(
        self,
        environment: AppEnvironment,
        sign_in: AzureSignIn,
        *,
        client: ContainerAppsAPIClient | None = None,
        credential: TokenCredential | None = None,
        now: Callable[[], float] = time.monotonic,
    ) -> None:
        if credential is None:
            credential = _credential(sign_in)
        if client is None:
            client = _client(credential, sign_in.subscription)
        self._now = now
        self._end: float | None = None
        self._credential = credential
        self._client = client
        self._group = environment.resource_group
        self._name = environment.container_app
        self._where = f"the Container App {self._name} in {self._group}"

    def limit(self, seconds: float | None) -> None:
        self._end = None if seconds is None else self._now() + seconds

    def _budget(self, what: str, end: float | None = None) -> float:
        """The SDK's ``timeout`` for a request to do *what*, its retries and their waits
        included: what is left of the bound (and of *end*), at most
        :data:`_CALL_TIMEOUT_SECONDS`; refused when nothing is left."""
        ends = [each for each in (self._end, end) if each is not None]
        left = min([each - self._now() for each in ends], default=float(_CALL_TIMEOUT_SECONDS))
        if left <= 0:
            raise RolloutError(f"The rollout's deadline passed before Azure was asked to {what}.")
        return min(left, float(_CALL_TIMEOUT_SECONDS))

    def _app(self, end: float | None = None) -> Any:
        what = f"read {self._where}"
        with _azure(what):
            app = self._client.container_apps.get(
                self._group, self._name, timeout=self._budget(what, end)
            )
        if app.properties is None or app.properties.template is None:
            raise RolloutError(f"Azure answered {self._where} with no template.")
        return app

    def state(self) -> AppState:
        app = self._app()
        properties = app.properties
        configuration = properties.configuration
        # Azure's default is single revision mode.
        mode = _named(getattr(configuration, "active_revisions_mode", None)) or "Single"
        ingress = getattr(configuration, "ingress", None)
        address = ingress.fqdn if ingress is not None and ingress.external else None
        what = f"list the revisions of {self._where}"
        with _azure(what):
            revisions = list(
                self._client.container_apps_revisions.list_revisions(
                    self._group, self._name, timeout=self._budget(what)
                )
            )
        active = tuple(
            str(each.name)
            for each in revisions
            if each.name and each.properties is not None and each.properties.active
        )
        tags = dict(app.tags or {})
        return AppState(
            single_revision=mode.lower() == "single",
            images=tuple(str(each.image) for each in properties.template.containers or ()),
            address=address or None,
            latest_revision=properties.latest_revision_name or None,
            active_revisions=active,
            client_id=self._client_id(),
            tag_names=frozenset(tags),
            recorded=_recorded(tags),
            ready_revision=properties.latest_ready_revision_name or None,
            registries=tuple(
                str(each.server).lower()
                for each in getattr(configuration, "registries", None) or ()
                if each.server
            ),
        )

    def _client_id(self) -> str | None:
        from azure.core.exceptions import ResourceNotFoundError

        what = f"read the authentication of {self._where}"
        try:
            auth = self._client.container_apps_auth_configs.get(
                self._group, self._name, "current", timeout=self._budget(what)
            )
        except ResourceNotFoundError:
            return None
        except Exception as error:
            from azure.core.exceptions import AzureError

            if isinstance(error, AzureError):
                raise RolloutError(
                    f"Azure could not read the authentication of {self._where}: {error}"
                ) from error
            raise
        providers = auth.properties.identity_providers if auth.properties else None
        entra = providers.azure_active_directory if providers is not None else None
        if entra is None or entra.enabled is False or entra.registration is None:
            return None
        return entra.registration.client_id or None

    def revision(self, name: str) -> RevisionState:
        what = f"read the revision {name} of {self._where}"
        with _azure(what):
            revision = self._client.container_apps_revisions.get_revision(
                self._group, self._name, name, timeout=self._budget(what)
            )
        properties = revision.properties
        if properties is None:
            raise RolloutError(f"Azure answered the revision {name} of {self._where} empty.")
        containers = properties.template.containers if properties.template else None
        return RevisionState(
            name=name,
            image=str(containers[0].image) if containers else None,
            active=bool(properties.active),
            provisioning=_named(properties.provisioning_state),
            running=_named(properties.running_state),
            address=properties.fqdn or None,
        )

    def deactivate(self, name: str) -> None:
        what = f"stop the revision {name} of {self._where}"
        with _azure(what):
            self._client.container_apps_revisions.deactivate_revision(
                self._group, self._name, name, timeout=self._budget(what)
            )

    def set_image(self, image: str, suffix: str, timeout: float) -> str:
        from azure.mgmt.appcontainers.models import ContainerApp, ContainerAppProperties

        # The deadline holds from here: the read and the update's start spend it too.
        end = self._now() + timeout
        if self._end is not None:
            # Never past the bound the rollout or its recovery set.
            end = min(end, self._end)
        app = self._app(end)
        template = app.properties.template
        template.containers[0].image = image
        template.revision_suffix = suffix
        envelope = ContainerApp(
            location=app.location, properties=ContainerAppProperties(template=template)
        )
        what = f"set the image of {self._where}"
        with _azure(what):
            poller = self._client.container_apps.begin_update(
                self._group,
                self._name,
                envelope,
                timeout=self._budget(what, end),
                polling=_update_poller(),
            )
            poller.wait(timeout=max(0.0, end - self._now()))
            if not poller.done():
                raise RolloutError(
                    f"Azure's update of {self._where} did not finish within {int(timeout)} seconds."
                )
            updated = poller.result()
        latest = updated.properties.latest_revision_name if updated.properties else None
        if not latest:
            raise RolloutError(f"Azure's update of {self._where} named no revision.")
        if not str(latest).endswith(f"--{suffix}"):
            # The resource Azure answers may already hold another change: never take its
            # revision for this rollout's.
            raise RolloutError(
                f"Azure's update of {self._where} answered the revision {latest}, not this "
                f"rollout's (suffixed {suffix}): another change landed meanwhile."
            )
        return str(latest)

    def record(self, recorded: Recorded) -> None:
        from azure.mgmt.appcontainers.models import ContainerApp

        app = self._app()
        tags = record_tags(app.tags or {}, recorded)
        what = f"record the release on {self._where}"
        with _azure(what):
            poller = self._client.container_apps.begin_update(
                self._group,
                self._name,
                ContainerApp(location=app.location, tags=tags),
                timeout=self._budget(what),
                polling=_update_poller(),
            )
            poller.wait(timeout=REQUEST_TIMEOUT_SECONDS * 4)
            if not poller.done():
                raise RolloutError(f"Azure did not record the release on {self._where} in time.")
            poller.result()

    def token(self, client_id: str) -> str:
        with _azure(f"give CI's sign-in a token for the app {client_id}"):
            return str(self._credential.get_token(f"{client_id}/.default").token)


def _update_poller() -> Any:
    """The poller an update's progress is read through, made here rather than by the SDK.

    ``begin_update`` sends the update with its keyword arguments, then builds its own
    ``ARMPolling`` from them as well, whose first parameter is ``timeout`` (its wait between
    polls): the request bound a rollout passes reached it twice and failed after Azure had
    taken the update, before the check or the record. One given as ``polling`` takes none of
    them, and waits between polls as Azure's ``Retry-After`` says, else the SDK's 30 seconds.
    """
    from azure.mgmt.core.polling.arm_polling import ARMPolling

    return ARMPolling()


def _client(credential: Any, subscription: str, **options: Any) -> ContainerAppsAPIClient:
    """The Container Apps client a rollout reaches Azure through: each request bounded by
    :data:`REQUEST_TIMEOUT_SECONDS`, retried at most :data:`_SDK_RETRIES` times, never waiting
    longer than :data:`_MAX_RETRY_WAIT_SECONDS` between attempts (*options*, a test's
    transport, say, passed on)."""
    from azure.mgmt.appcontainers import ContainerAppsAPIClient

    return ContainerAppsAPIClient(
        credential,
        subscription,
        connection_timeout=REQUEST_TIMEOUT_SECONDS,
        read_timeout=REQUEST_TIMEOUT_SECONDS,
        retry_policy=_retry_policy(),
        **options,
    )


def _retry_policy() -> Any:
    """azure-core's retry policy, :data:`_SDK_RETRIES` retries, its ``Retry-After`` waits capped
    at :data:`_MAX_RETRY_WAIT_SECONDS`: the policy checks a request's budget only between
    attempts, so an uncapped wait could hold a stopped app past its deadline."""
    return _bounded_retry()(retry_total=_SDK_RETRIES, retry_backoff_max=_MAX_RETRY_WAIT_SECONDS)


def _bounded_retry() -> type[Any]:
    """azure-core's retry policy class with its ``Retry-After`` waits capped at
    :data:`_MAX_RETRY_WAIT_SECONDS`, which the CI service principal's credential takes too."""
    from azure.core.pipeline.policies import RetryPolicy

    class _BoundedRetry(RetryPolicy):
        def _sleep_for_retry(self, response: Any, transport: Any) -> bool:
            retry_after = self.get_retry_after(response)
            if retry_after:
                transport.sleep(min(retry_after, _MAX_RETRY_WAIT_SECONDS))
                return True
            return False

    return _BoundedRetry


def _named(value: object) -> str:
    """A state the SDK answers, as Azure names it: an enum's value (``Provisioned``), not its
    ``str()`` (``RevisionProvisioningState.PROVISIONED``); empty for none."""
    if value is None:
        return ""
    return str(value.value) if isinstance(value, Enum) else str(value)


def _recorded(tags: Mapping[str, str]) -> Recorded | None:
    values = {key: str(tags.get(tag) or "") for key, tag in RECORD_TAGS.items()}
    if not all(values.values()):
        return None
    return Recorded(
        **values,
        smoke_passed=str(tags.get(SMOKE_TAG) or "") or None,
        checked=str(tags.get(CHECKED_TAG) or "") or None,
    )


def record_tags(tags: Mapping[str, str], recorded: Recorded) -> dict[str, str]:
    """*tags*, an app's, with *recorded* set over them: its image, release and commit, and
    each check's tag set to the image it passed, or removed when it has passed none."""
    written = {
        **tags,
        RECORD_TAGS["image"]: recorded.image,
        RECORD_TAGS["release"]: recorded.release,
        RECORD_TAGS["commit"]: recorded.commit,
    }
    for tag, passed in ((SMOKE_TAG, recorded.smoke_passed), (CHECKED_TAG, recorded.checked)):
        if passed:
            written[tag] = passed
        else:
            written.pop(tag, None)
    return written
