"""``haute ci check-run``: whether this CI run may deploy staging (specs/deploy, One checked
release per run).

A run is bound to the one release its staging job checked and published as the artifact
``checked-release``, so the report someone approves is of the artefact production releases.
The staging job's first step asks the provider whether this run has ever published it, from
evidence the provider keeps for as long as the run: whether the staging job's publishing step
started in any earlier attempt, and then whether the run holds the artifact now. An artifact
merely absent now is no evidence: GitHub deletes one on request, and Azure DevOps' retention
keeps a run longer than its artifacts.

The check fails closed. It passes only on the exact answers that say nothing was published,
and refuses every other status, an error, a timeout, an answer it cannot read and a missing
variable, since a check that passed on a failure would let a second release into the run.
The token goes only to the provider's own API address, which the provider's variables name,
follows no redirect and is never put in a message.
"""

from __future__ import annotations

import http.client
import json
import re
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, TypeGuard
from urllib.parse import urlsplit

from haute._scaffold import CHECKED_RELEASE_ARTIFACT, PUBLISH_STEP_NAME, STAGING_JOB_NAME
from haute._typed_numbers import read_typed_whole
from haute.deploy._release_record import ci_job
from haute.errors import HauteError

__all__ = ["ALREADY_CHECKED", "CheckRunError", "Get", "check_run", "http_get"]

#: How long one request to the provider's API may take before the check refuses.
_TIMEOUT_SECONDS = 30

#: The refusal of a run that has already published its checked release.
ALREADY_CHECKED = (
    "This run has already checked a release for approval: start a new run to deploy staging again."
)

#: One GET of the URL with the headers, answered with the status and the body, an error
#: status's included. A request no answer comes to (no connection, a timeout, a body cut
#: short) raises :class:`OSError`.
Get = Callable[[str, Mapping[str, str]], tuple[int, bytes]]

#: A publishing step's ``status`` and ``conclusion`` (GitHub), or task's ``state`` and
#: ``result`` (Azure DevOps), that say it was never reached: queued and never started, or
#: skipped. Any other pair may have published.
_GITHUB_NOT_REACHED: tuple[tuple[str, str | None], ...] = (
    ("queued", None),
    ("completed", "skipped"),
)
_AZURE_DEVOPS_NOT_REACHED: tuple[tuple[str, str | None], ...] = (
    ("pending", None),
    ("completed", "skipped"),
)

_GITHUB_API_VERSION = "2022-11-28"
_AZURE_DEVOPS_API_VERSION = "7.1"
#: The most jobs GitHub lists on one page.
_JOBS_PER_PAGE = 100
#: How much of the provider's own message a refusal repeats.
_MESSAGE_LIMIT = 300

#: Each provider's token, as the generated staging job gives it to the step.
_TOKEN_SOURCES = {
    "GITHUB_TOKEN": "GITHUB_TOKEN: ${{ github.token }}",
    "SYSTEM_ACCESSTOKEN": "SYSTEM_ACCESSTOKEN: $(System.AccessToken)",
}

_DIGITS = re.compile(r"[0-9]+")
_ATTEMPT = re.compile(r"[1-9][0-9]{0,5}")
_REPOSITORY = re.compile(r"[A-Za-z0-9_-]+/(?!\.\.?$)[A-Za-z0-9_.-]+")
_GUID = re.compile(r"[0-9A-Fa-f]{8}-(?:[0-9A-Fa-f]{4}-){3}[0-9A-Fa-f]{12}")
#: A token as a header carries it: printable ASCII without a space.
_TOKEN = re.compile(r"[!-~]+")


class CheckRunError(HauteError):
    """This run may not deploy staging, or its provider did not say that it may.

    The message says which, and never holds the token.
    """


def check_run(environ: Mapping[str, str], get: Get) -> str:
    """The line saying this run may deploy staging, when its provider's own record shows the
    run has never published the checked release; otherwise :class:`CheckRunError`.

    On GitHub Actions the staging job's publishing step must not have been reached in any
    earlier attempt of the run, and the run must hold no ``checked-release`` artifact; on Azure
    DevOps the same of the staging job's earlier attempts in the build's timeline, and of the
    build. GitLab binds a release by its release code instead, and anywhere else is no run.
    """
    job = ci_job(environ)
    provider = None if job is None else job.provider
    if provider == "github":
        return _check_github(environ, get)
    if provider == "azure-devops":
        return _check_azure_devops(environ, get)
    if provider == "gitlab":
        raise CheckRunError(
            "haute ci check-run reads a run's history on GitHub Actions and Azure DevOps. On "
            "GitLab a run is bound to the release it checked by the release code its impact "
            "report shows, which the production job is given as HAUTE_RELEASE_CODE."
        )
    raise CheckRunError(
        "haute ci check-run is the first step of the generated staging job on GitHub Actions "
        "and Azure DevOps, and reads the run from the provider's own variables: this is "
        "neither."
    )


# ── Talking to the provider ───────────────────────────────────────────────


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The token goes to the provider's API alone: a redirect is an answer, never followed."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def http_get(url: str, headers: Mapping[str, str]) -> tuple[int, bytes]:
    """One GET of *url* with *headers* within ``_TIMEOUT_SECONDS``, redirects not followed:
    the status and body of whatever answered, an error status's included (:data:`Get`)."""
    request = urllib.request.Request(url, headers=dict(headers), method="GET")
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        try:
            with opener.open(request, timeout=_TIMEOUT_SECONDS) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            try:
                return error.code, error.read()
            finally:
                error.close()
    except http.client.HTTPException as error:
        # A body cut short is no answer, as a stalled one is.
        raise OSError(f"the answer ended early ({type(error).__name__})") from error


def _redacted(text: str, token: str) -> str:
    """*text* with *token* and anything credential-shaped taken out."""
    from haute._credential_security import redact_sensitive_text

    return redact_sensitive_text(text, known_secrets=(token,))


def _parsed(body: bytes) -> Any:
    """*body* as JSON, or None when it is not JSON."""
    try:
        return json.loads(body.decode("utf-8"))
    except ValueError:
        return None


def _objects(value: object) -> TypeGuard[list[dict[str, Any]]]:
    """Whether *value* is a list of JSON objects."""
    return isinstance(value, list) and all(isinstance(entry, dict) for entry in value)


def _count(value: object) -> TypeGuard[int]:
    """Whether *value* is a count: a whole JSON number, not negative (and not a boolean)."""
    return type(value) is int and value >= 0


def _shown(value: object) -> str:
    """A value of the provider's answer as a message shows it: JSON, cut short."""
    return json.dumps(value)[:40]


@dataclass(frozen=True)
class _Api:
    """One provider's API at *base*, asked with the step's token in *headers*."""

    provider: str
    base: str
    token_variable: str
    token: str
    headers: Mapping[str, str]
    get: Get

    def answer(self, path: str, what: str) -> tuple[int, Any]:
        """The status of the GET of *path* under the API, and its body as JSON (None when it
        is not JSON); no answer refuses."""
        try:
            status, body = self.get(f"{self.base}/{path}", self.headers)
        except (OSError, http.client.HTTPException) as exc:
            reason = _redacted(str(exc) or type(exc).__name__, self.token)
            raise CheckRunError(
                f"{self.provider} gave no answer to the request for {what}: {reason}"
            ) from exc
        return status, _parsed(body)

    def read(self, path: str, what: str) -> dict[str, Any]:
        """The JSON object the GET of *path* answers with 200; anything else refuses."""
        status, document = self.answer(path, what)
        if status != 200:
            raise self.refused(status, document, what)
        if not isinstance(document, dict):
            raise CheckRunError(
                f"{self.provider} answered the request for {what} with something other than a "
                "JSON object."
            )
        return document

    def refused(self, status: int, document: Any, what: str) -> CheckRunError:
        """The refusal of an answer of *status*, in the provider's own message where it gave
        one, the token taken out."""
        message = document.get("message") if isinstance(document, dict) else None
        said = "."
        if isinstance(message, str) and message.strip():
            said = f": {_redacted(message.strip(), self.token)[:_MESSAGE_LIMIT]}"
        refused = f"{self.provider} answered HTTP {status} to the request for {what}{said}"
        if status in (401, 403):
            refused += (
                f" The token the step is given ({self.token_variable}) must be able to read the "
                "run."
            )
        return CheckRunError(refused)

    def unknown(self, what: str, detail: str) -> CheckRunError:
        """The refusal of an answer whose shape the check does not know."""
        return CheckRunError(
            f"{self.provider}'s answer to the request for {what} is not one haute ci check-run "
            f"knows: {detail}."
        )


def _variable(
    environ: Mapping[str, str],
    name: str,
    provider: str,
    shape: re.Pattern[str] | None = None,
    names: str = "",
) -> str:
    """The provider's variable *name*, held to *shape* (what *names* says it names); missing
    or of another shape refuses."""
    value = environ.get(name, "")
    if not value:
        if name in _TOKEN_SOURCES:
            raise CheckRunError(
                f"{name} is not set: the generated staging job gives this step "
                f"`{_TOKEN_SOURCES[name]}`, the token haute ci check-run reads the run with."
            )
        raise CheckRunError(
            f"{name} is not set: {provider} sets it in every job, and haute ci check-run reads "
            "the run from it."
        )
    if name in _TOKEN_SOURCES and not _TOKEN.fullmatch(value):
        # Never shown: a header refused for it would put the token in the refusal.
        raise CheckRunError(f"{name} holds a space or a control character, which no token does.")
    if shape is not None and not shape.fullmatch(value):
        raise CheckRunError(f"{name} is {value!r}, which does not name {names}.")
    return value


def _address(environ: Mapping[str, str], name: str, provider: str) -> str:
    """The provider's API address in *name*, without a closing ``/``; one that is not an
    https address of its own refuses."""
    value = _variable(environ, name, provider)
    try:
        parts = urlsplit(value)
        usable = (
            parts.scheme == "https"
            and bool(parts.hostname)
            and parts.username is None
            and not parts.query
            and not parts.fragment
        )
    except ValueError:
        usable = False
    if not usable:
        shown = _redacted(value, "")
        raise CheckRunError(f"{name} is {shown!r}, which is not the https address of {provider}.")
    return value.rstrip("/")


# ── GitHub Actions ────────────────────────────────────────────────────────


def _check_github(environ: Mapping[str, str], get: Get) -> str:
    provider = "GitHub Actions"
    base = _address(environ, "GITHUB_API_URL", provider)
    repository = _variable(environ, "GITHUB_REPOSITORY", provider, _REPOSITORY, "a repository")
    run_id = _variable(environ, "GITHUB_RUN_ID", provider, _DIGITS, "a run")
    attempt_text = _variable(environ, "GITHUB_RUN_ATTEMPT", provider, _ATTEMPT, "an attempt")
    attempt = read_typed_whole(attempt_text)
    if attempt is None:
        raise CheckRunError(
            f"GITHUB_RUN_ATTEMPT is {attempt_text!r}, which does not name an attempt."
        )
    token = _variable(environ, "GITHUB_TOKEN", provider)
    api = _Api(
        provider="GitHub",
        base=base,
        token_variable="GITHUB_TOKEN",
        token=token,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": _GITHUB_API_VERSION,
        },
        get=get,
    )
    run = f"repos/{repository}/actions/runs/{run_id}"
    for earlier in range(1, attempt):
        _refuse_a_reached_github_step(api, run, earlier)
    what = f"the run's {CHECKED_RELEASE_ARTIFACT} artifacts"
    listing = api.read(f"{run}/artifacts?name={CHECKED_RELEASE_ARTIFACT}", what)
    count = listing.get("total_count")
    if not _count(count):
        raise api.unknown(what, f"total_count is {_shown(count)}")
    if count:
        raise CheckRunError(ALREADY_CHECKED)
    return (
        f"This run has not checked a release for approval (GitHub Actions run {run_id}, attempt "
        f"{attempt}): staging may be deployed."
    )


def _github_jobs(api: _Api, run: str, attempt: int) -> list[dict[str, Any]]:
    """Every job of the run's *attempt*, read page by page until GitHub's count is reached."""
    what = f"the jobs of the run's attempt {attempt}"
    jobs: list[dict[str, Any]] = []
    page = 1
    while True:
        answer = api.read(
            f"{run}/attempts/{attempt}/jobs?per_page={_JOBS_PER_PAGE}&page={page}", what
        )
        total, listed = answer.get("total_count"), answer.get("jobs")
        if not _count(total):
            raise api.unknown(what, f"total_count is {_shown(total)}")
        if not _objects(listed):
            raise api.unknown(what, "jobs is not a list of objects")
        jobs.extend(listed)
        if len(jobs) >= total:
            return jobs
        if not listed:
            raise CheckRunError(
                f"GitHub's listing of {what} ended at {len(jobs)} of the {total} jobs it counts."
            )
        page += 1


def _refuse_a_reached_github_step(api: _Api, run: str, attempt: int) -> None:
    """Refuse when the staging job of the run's *attempt* reached its publishing step."""
    for job in _github_jobs(api, run, attempt):
        if job.get("name") != STAGING_JOB_NAME:
            continue
        steps = job.get("steps")
        if not _objects(steps):
            raise api.unknown(
                f"the jobs of the run's attempt {attempt}",
                f"the {STAGING_JOB_NAME} job's steps are not a list of objects",
            )
        for step in steps:
            if step.get("name") != PUBLISH_STEP_NAME:
                continue
            status, conclusion = step.get("status"), step.get("conclusion")
            if (status, conclusion) not in _GITHUB_NOT_REACHED:
                raise CheckRunError(
                    f"Attempt {attempt} of this run may have published "
                    f"{CHECKED_RELEASE_ARTIFACT}: its {STAGING_JOB_NAME} job's step "
                    f'"{PUBLISH_STEP_NAME}" is {_shown(status)} with conclusion '
                    f"{_shown(conclusion)}, not queued or skipped. {ALREADY_CHECKED}"
                )


# ── Azure DevOps ──────────────────────────────────────────────────────────


def _check_azure_devops(environ: Mapping[str, str], get: Get) -> str:
    provider = "Azure DevOps"
    collection = _address(environ, "SYSTEM_COLLECTIONURI", provider)
    project = _variable(environ, "SYSTEM_TEAMPROJECTID", provider, _GUID, "a project")
    build = _variable(environ, "BUILD_BUILDID", provider, _DIGITS, "a build")
    token = _variable(environ, "SYSTEM_ACCESSTOKEN", provider)
    api = _Api(
        provider=provider,
        base=f"{collection}/{project}/_apis/build/builds/{build}",
        token_variable="SYSTEM_ACCESSTOKEN",
        token=token,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            # A token Azure DevOps does not accept is then answered 401, not a sign-in page.
            "X-TFS-FedAuthRedirect": "Suppress",
        },
        get=get,
    )
    version = f"api-version={_AZURE_DEVOPS_API_VERSION}"
    what = "the build's timeline"
    records = api.read(f"timeline?{version}", what).get("records")
    if not _objects(records):
        raise api.unknown(what, "records is not a list of objects")
    jobs = [
        record
        for record in records
        if record.get("type") == "Job" and record.get("name") == STAGING_JOB_NAME
    ]
    if not jobs:
        raise CheckRunError(
            f"The build's timeline holds no job named {STAGING_JOB_NAME}: haute ci check-run is "
            f"the first step of the generated staging job, named {STAGING_JOB_NAME}."
        )
    for job in jobs:
        previous = job.get("previousAttempts")
        if not _objects(previous):
            raise api.unknown(
                what, f"the {STAGING_JOB_NAME} job's previousAttempts is not a list of objects"
            )
        for earlier in previous:
            _refuse_a_reached_azure_devops_task(api, earlier, version)
    what = f"the build's {CHECKED_RELEASE_ARTIFACT} artifact"
    status, document = api.answer(
        f"artifacts?artifactName={CHECKED_RELEASE_ARTIFACT}&{version}", what
    )
    if status == 200:
        raise CheckRunError(ALREADY_CHECKED)
    not_found = (
        isinstance(document, dict) and document.get("typeKey") == "ArtifactNotFoundException"
    )
    if status != 404 or not not_found:
        raise api.refused(status, document, what)
    return (
        f"This run has not checked a release for approval (Azure DevOps build {build}): "
        "staging may be deployed."
    )


def _refuse_a_reached_azure_devops_task(api: _Api, earlier: dict[str, Any], version: str) -> None:
    """Refuse when the staging job's *earlier* attempt reached its publishing task: a task
    under the attempt's job record in the timeline the attempt names."""
    attempt = earlier.get("attempt")
    named = f"attempt {attempt}" if _count(attempt) else "an earlier attempt"
    what = f"the timeline of the {STAGING_JOB_NAME} job's {named}"
    timeline_id, record_id = earlier.get("timelineId"), earlier.get("recordId")
    if not isinstance(timeline_id, str) or not _GUID.fullmatch(timeline_id):
        raise api.unknown(
            "the build's timeline", f"a previous attempt's timelineId is {_shown(timeline_id)}"
        )
    if not isinstance(record_id, str) or not record_id:
        raise api.unknown(
            "the build's timeline", f"a previous attempt's recordId is {_shown(record_id)}"
        )
    records = api.read(f"timeline/{timeline_id}?{version}", what).get("records")
    if not _objects(records):
        raise api.unknown(what, "records is not a list of objects")
    for record in records:
        if (
            record.get("type") != "Task"
            or record.get("parentId") != record_id
            or record.get("name") != PUBLISH_STEP_NAME
        ):
            continue
        state, result = record.get("state"), record.get("result")
        if (state, result) not in _AZURE_DEVOPS_NOT_REACHED:
            raise CheckRunError(
                f"The {STAGING_JOB_NAME} job's {named} of this run may have published "
                f'{CHECKED_RELEASE_ARTIFACT}: its task "{PUBLISH_STEP_NAME}" is {_shown(state)} '
                f"with result {_shown(result)}, not pending or skipped. {ALREADY_CHECKED}"
            )
