"""``haute ci check-run`` and ``haute ci release-tag`` (specs/deploy, One checked release per
run; specs/cli low-level, ``test_ci_run.py``).

``check-run`` is asked against a stand-in of each provider's API, answering each request the
check makes as the provider does: it passes only on the answers that say this run never
published its checked release, and refuses every other answer, error and timeout, with the
token sent to the provider's own address alone and never printed. ``release-tag`` prints the
tag the production job pushes from the production step's record, or from the checkout.
"""

from __future__ import annotations

import http.server
import json
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from haute import _ci_run
from haute._ci_run import ALREADY_CHECKED, CheckRunError, check_run, http_get
from haute._project_context import context_thread
from haute.cli import cli
from haute.deploy._release_record import (
    AppImage,
    ModelVersion,
    ReleaseRecord,
    passed,
    released,
    staged,
    write_record,
)
from tests._git_helpers import git_run, init_repo

# ── A provider's API, as the check asks it ────────────────────────────────

Answer = tuple[int, Any] | BaseException


class _Provider:
    """Each URL's answer, a status and a JSON body (bytes as they are) or an exception the
    request raises, and every request the check made."""

    def __init__(self, answers: Mapping[str, Answer]) -> None:
        self.answers = dict(answers)
        self.requests: list[tuple[str, dict[str, str]]] = []

    def __call__(self, url: str, headers: Mapping[str, str]) -> tuple[int, bytes]:
        self.requests.append((url, dict(headers)))
        if url not in self.answers:
            raise AssertionError(f"check-run asked what the provider was not asked here: {url}")
        answer = self.answers[url]
        if isinstance(answer, BaseException):
            raise answer
        status, body = answer
        return status, body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")

    @property
    def urls(self) -> list[str]:
        return [url for url, _headers in self.requests]


def _refused(environ: Mapping[str, str], provider: _Provider) -> str:
    with pytest.raises(CheckRunError) as refused:
        check_run(environ, provider)
    return str(refused.value)


# ── GitHub Actions ────────────────────────────────────────────────────────

GITHUB_TOKEN = "ghs_0a1b2c3d4e5f6a7b8c9d"
API = "https://api.github.com"
RUN = f"{API}/repos/pricing/motor/actions/runs/77"
ARTIFACTS = f"{RUN}/artifacts?name=checked-release"
NO_ARTIFACT = (200, {"total_count": 0, "artifacts": []})


def _github_env(attempt: int = 1) -> dict[str, str]:
    return {
        "GITHUB_ACTIONS": "true",
        "GITHUB_API_URL": API,
        "GITHUB_REPOSITORY": "pricing/motor",
        "GITHUB_RUN_ID": "77",
        "GITHUB_RUN_ATTEMPT": str(attempt),
        "GITHUB_TOKEN": GITHUB_TOKEN,
    }


def _jobs_url(attempt: int, page: int = 1) -> str:
    return f"{RUN}/attempts/{attempt}/jobs?per_page=100&page={page}"


def _staging_job(status: str, conclusion: str | None) -> dict[str, Any]:
    """The staging job of an attempt, its publishing step *status* with *conclusion*."""
    return {
        "name": "Staging",
        "status": "completed",
        "steps": [
            {
                "name": "Run uv run haute ci check-run",
                "status": "completed",
                "conclusion": "success",
            },
            {"name": "Deploy to staging", "status": "completed", "conclusion": "failure"},
            {"name": "Publish the checked release", "status": status, "conclusion": conclusion},
        ],
    }


def _jobs(*jobs: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    validate = {"name": "Validate", "steps": [{"name": "Lint", "status": "completed"}]}
    listed = [validate, *jobs]
    return 200, {"total_count": len(listed), "jobs": listed}


def _second_attempt(
    status: str, conclusion: str | None, artifacts: Answer = NO_ARTIFACT
) -> _Provider:
    """A run's second attempt, after one whose publishing step was *status*/*conclusion*."""
    return _Provider({_jobs_url(1): _jobs(_staging_job(status, conclusion)), ARTIFACTS: artifacts})


def test_github_passes_a_first_attempt_with_no_artifact() -> None:
    provider = _Provider({ARTIFACTS: NO_ARTIFACT})

    said = check_run(_github_env(), provider)

    assert "staging may be deployed" in said
    assert provider.urls == [ARTIFACTS]


@pytest.mark.parametrize(
    ("status", "conclusion"),
    [("completed", "skipped"), ("queued", None)],
    ids=["skipped", "queued"],
)
def test_github_passes_after_an_attempt_that_failed_before_publishing(
    status: str, conclusion: str | None
) -> None:
    provider = _second_attempt(status, conclusion)

    assert "staging may be deployed" in check_run(_github_env(attempt=2), provider)
    assert provider.urls == [_jobs_url(1), ARTIFACTS]


def test_github_refuses_an_attempt_that_published_though_the_artifact_was_deleted() -> None:
    message = _refused(_github_env(attempt=2), _second_attempt("completed", "success"))

    assert message.startswith("Attempt 1 of this run may have published checked-release")
    assert message.endswith(ALREADY_CHECKED)


@pytest.mark.parametrize(
    ("status", "conclusion"),
    [
        ("completed", "failure"),
        ("completed", "cancelled"),
        ("in_progress", None),
        ("completed", "a-conclusion-the-check-does-not-know"),
    ],
    ids=["failure", "cancelled", "in_progress", "unknown"],
)
def test_github_refuses_an_attempt_whose_publishing_step_started(
    status: str, conclusion: str | None
) -> None:
    message = _refused(_github_env(attempt=2), _second_attempt(status, conclusion))

    assert f'is "{status}" with conclusion {json.dumps(conclusion)}' in message
    assert message.endswith(ALREADY_CHECKED)


@pytest.mark.parametrize(
    "jobs",
    [
        _jobs(),
        _jobs({"name": "Staging", "steps": [{"name": "Deploy to staging", "status": "completed"}]}),
    ],
    ids=["no-staging-job", "no-publishing-step"],
)
def test_github_passes_after_an_attempt_that_never_reached_the_step(
    jobs: tuple[int, dict[str, Any]],
) -> None:
    provider = _Provider({_jobs_url(1): jobs, ARTIFACTS: NO_ARTIFACT})

    assert "staging may be deployed" in check_run(_github_env(attempt=2), provider)


def test_github_reads_every_earlier_attempt() -> None:
    provider = _Provider(
        {
            _jobs_url(1): _jobs(_staging_job("completed", "skipped")),
            _jobs_url(2): _jobs(_staging_job("completed", "success")),
        }
    )

    assert _refused(_github_env(attempt=3), provider).startswith("Attempt 2 of this run")


def test_github_refuses_the_artifact_found() -> None:
    found = (200, {"total_count": 1, "artifacts": [{"name": "checked-release", "expired": True}]})

    assert _refused(_github_env(), _Provider({ARTIFACTS: found})) == ALREADY_CHECKED


def test_github_reads_the_second_page_of_jobs_holding_the_step() -> None:
    others = [{"name": f"Matrix {n}", "steps": []} for n in range(100)]
    provider = _Provider(
        {
            _jobs_url(1, page=1): (200, {"total_count": 101, "jobs": others}),
            _jobs_url(1, page=2): (
                200,
                {"total_count": 101, "jobs": [_staging_job("completed", "success")]},
            ),
        }
    )

    message = _refused(_github_env(attempt=2), provider)

    assert message.endswith(ALREADY_CHECKED)
    assert provider.urls == [_jobs_url(1, page=1), _jobs_url(1, page=2)]


def test_github_refuses_a_listing_that_ends_before_its_count() -> None:
    provider = _Provider(
        {
            _jobs_url(1, page=1): (200, {"total_count": 3, "jobs": [{"name": "Validate"}]}),
            _jobs_url(1, page=2): (200, {"total_count": 3, "jobs": []}),
        }
    )

    assert "ended at 1 of the 3 jobs" in _refused(_github_env(attempt=2), provider)


@pytest.mark.parametrize(
    ("answer", "said"),
    [
        ((401, {"message": "Bad credentials"}), "HTTP 401 to the request for the run's"),
        ((403, {"message": "Resource not accessible by integration"}), "HTTP 403"),
        ((500, b"Internal Server Error"), "HTTP 500"),
        (TimeoutError("timed out"), "gave no answer to the request for the run's"),
        ((200, b"<html>Sign in</html>"), "something other than a JSON object"),
        ((200, {"total_count": False, "artifacts": []}), "total_count is false"),
        ((302, b""), "HTTP 302"),
    ],
    ids=["401", "403", "500", "timeout", "not-json", "not-a-count", "redirect"],
)
def test_github_refuses_any_other_answer(answer: Answer, said: str) -> None:
    message = _refused(_github_env(), _Provider({ARTIFACTS: answer}))

    assert said in message
    assert ALREADY_CHECKED not in message


def test_github_refuses_a_jobs_request_refused() -> None:
    provider = _Provider({_jobs_url(1): (403, {"message": "Resource not accessible"})})

    message = _refused(_github_env(attempt=2), provider)

    assert "HTTP 403 to the request for the jobs of the run's attempt 1" in message
    assert "GITHUB_TOKEN" in message


@pytest.mark.parametrize(
    ("name", "value", "said"),
    [
        ("GITHUB_TOKEN", "", "GITHUB_TOKEN is not set: the generated staging job gives this step"),
        ("GITHUB_RUN_ATTEMPT", "", "GITHUB_RUN_ATTEMPT is not set"),
        ("GITHUB_RUN_ATTEMPT", "0", "does not name an attempt"),
        ("GITHUB_REPOSITORY", "pricing/../../x", "does not name a repository"),
        ("GITHUB_API_URL", "http://api.github.com", "is not the https address of GitHub Actions"),
    ],
    ids=["no-token", "no-attempt", "attempt-0", "repository", "not-https"],
)
def test_github_refuses_a_variable_missing_or_malformed(name: str, value: str, said: str) -> None:
    provider = _Provider({})
    environ = {**_github_env(), name: value}

    assert said in _refused(environ, provider)
    assert provider.requests == []


def test_a_token_no_header_can_carry_is_refused_unshown() -> None:
    # A header http.client refuses would name its value, the token, in the error.
    environ = {**_github_env(), "GITHUB_TOKEN": f"{GITHUB_TOKEN}\nX-Injected: 1"}

    message = _refused(environ, _Provider({}))

    assert "GITHUB_TOKEN holds a space or a control character" in message
    assert GITHUB_TOKEN not in message


# ── Azure DevOps ──────────────────────────────────────────────────────────

ADO_TOKEN = "eyJ0eXAiOiJKV1QiLCJhbGciOiJSUzI1NiJ9.system-access-token"
COLLECTION = "https://dev.azure.com/pricing-frontier/"
PROJECT = "4b7e2a51-0c6d-4f1e-9a3b-2d8c6e0f1a27"
BUILD = f"{COLLECTION}{PROJECT}/_apis/build/builds/67"
TIMELINE = f"{BUILD}/timeline?api-version=7.1"
ARTIFACT = f"{BUILD}/artifacts?artifactName=checked-release&api-version=7.1"
EARLIER_TIMELINE = "041ac462-5b1e-4c7d-8e2f-9a0b1c2d3e4f"
EARLIER_JOB = "2d6c1cf4-7a8b-4c9d-0e1f-2a3b4c5d6e7f"
EARLIER = f"{BUILD}/timeline/{EARLIER_TIMELINE}?api-version=7.1"
NOT_FOUND = (
    404,
    {
        "$id": "1",
        "innerException": None,
        "message": "Artifact checked-release was not found for build 67.",
        "typeName": (
            "Microsoft.TeamFoundation.Build.WebApi.ArtifactNotFoundException, "
            "Microsoft.TeamFoundation.Build2.WebApi"
        ),
        "typeKey": "ArtifactNotFoundException",
        "errorCode": 0,
        "eventId": 3000,
    },
)


def _azure_env() -> dict[str, str]:
    return {
        "TF_BUILD": "True",
        "SYSTEM_COLLECTIONURI": COLLECTION,
        "SYSTEM_TEAMPROJECTID": PROJECT,
        "BUILD_BUILDID": "67",
        "SYSTEM_ACCESSTOKEN": ADO_TOKEN,
    }


def _timeline(*, earlier: bool, job: str = "Staging") -> tuple[int, dict[str, Any]]:
    """The build's timeline now: the staging stage and its job, in its second attempt after a
    first when *earlier*."""
    previous = [{"attempt": 1, "timelineId": EARLIER_TIMELINE, "recordId": EARLIER_JOB}]
    records = [
        {"id": "a1", "type": "Stage", "name": "Staging", "state": "inProgress", "result": None},
        {"id": "b2", "parentId": "a1", "type": "Phase", "name": "staging", "state": "inProgress"},
        {
            "id": "c3",
            "parentId": "b2",
            "type": "Job",
            "name": job,
            "state": "inProgress",
            "result": None,
            "attempt": 2 if earlier else 1,
            "previousAttempts": previous if earlier else [],
        },
        {"id": "d4", "parentId": "c3", "type": "Task", "name": "haute ci check-run"},
    ]
    return 200, {"id": "current", "records": records}


def _earlier(state: str, result: str | None) -> tuple[int, dict[str, Any]]:
    """The timeline of the staging job's first attempt, its publishing task *state*/*result*."""
    records = [
        {"id": EARLIER_JOB, "type": "Job", "name": "Staging", "state": "completed"},
        {
            "type": "Task",
            "name": "Deploy to staging",
            "state": "completed",
            "result": "failed",
            "parentId": EARLIER_JOB,
        },
        {
            "type": "Task",
            "name": "Publish the checked release",
            "state": state,
            "result": result,
            "parentId": EARLIER_JOB,
        },
    ]
    return 200, {"id": EARLIER_TIMELINE, "records": records}


def _after_an_attempt(state: str, result: str | None, artifact: Answer = NOT_FOUND) -> _Provider:
    return _Provider(
        {TIMELINE: _timeline(earlier=True), EARLIER: _earlier(state, result), ARTIFACT: artifact}
    )


def test_azure_devops_passes_a_first_attempt_on_the_artifact_not_found() -> None:
    provider = _Provider({TIMELINE: _timeline(earlier=False), ARTIFACT: NOT_FOUND})

    assert "Azure DevOps build 67): staging may be deployed" in check_run(_azure_env(), provider)
    assert provider.urls == [TIMELINE, ARTIFACT]


@pytest.mark.parametrize(
    ("state", "result"), [("pending", None), ("completed", "skipped")], ids=["pending", "skipped"]
)
def test_azure_devops_passes_after_an_attempt_that_failed_before_publishing(
    state: str, result: str | None
) -> None:
    provider = _after_an_attempt(state, result)

    assert "staging may be deployed" in check_run(_azure_env(), provider)
    assert provider.urls == [TIMELINE, EARLIER, ARTIFACT]


@pytest.mark.parametrize(
    ("state", "result"),
    [
        ("completed", "succeeded"),
        ("completed", "failed"),
        ("completed", "canceled"),
        ("inProgress", None),
        ("completed", "aResultTheCheckDoesNotKnow"),
    ],
    ids=["succeeded", "failed", "canceled", "inProgress", "unknown"],
)
def test_azure_devops_refuses_an_attempt_whose_publishing_task_started(
    state: str, result: str | None
) -> None:
    # The artifact is gone (the 404 answered): the attempt's history still refuses.
    message = _refused(_azure_env(), _after_an_attempt(state, result))

    assert message.startswith("The Staging job's attempt 1 of this run may have published")
    assert f'is "{state}" with result {json.dumps(result)}' in message
    assert message.endswith(ALREADY_CHECKED)


def test_azure_devops_passes_after_an_attempt_without_the_publishing_task() -> None:
    earlier = (200, {"records": [{"id": EARLIER_JOB, "type": "Job", "name": "Staging"}]})
    provider = _Provider({TIMELINE: _timeline(earlier=True), EARLIER: earlier, ARTIFACT: NOT_FOUND})

    assert "staging may be deployed" in check_run(_azure_env(), provider)


def test_azure_devops_refuses_a_timeline_without_the_staging_job() -> None:
    provider = _Provider({TIMELINE: _timeline(earlier=False, job="Deploy")})

    assert "holds no job named Staging" in _refused(_azure_env(), provider)


def test_azure_devops_refuses_the_artifact_found() -> None:
    found = (200, {"id": 9, "name": "checked-release", "resource": {"type": "PipelineArtifact"}})
    provider = _Provider({TIMELINE: _timeline(earlier=False), ARTIFACT: found})

    assert _refused(_azure_env(), provider) == ALREADY_CHECKED


@pytest.mark.parametrize(
    ("artifact", "said"),
    [
        (
            (404, {"message": "Build 67 was not found.", "typeKey": "BuildNotFoundException"}),
            "HTTP 404 to the request for the build's checked-release artifact",
        ),
        ((404, b"Not Found"), "HTTP 404"),
        ((401, b""), "HTTP 401"),
        (TimeoutError("timed out"), "gave no answer to the request for the build's"),
    ],
    ids=["404-of-another-kind", "404-not-json", "401", "timeout"],
)
def test_azure_devops_refuses_any_other_artifact_answer(artifact: Answer, said: str) -> None:
    provider = _Provider({TIMELINE: _timeline(earlier=False), ARTIFACT: artifact})

    message = _refused(_azure_env(), provider)

    assert said in message
    assert ALREADY_CHECKED not in message


@pytest.mark.parametrize(
    ("answer", "said"),
    [
        ((401, b""), "HTTP 401 to the request for the build's timeline"),
        (TimeoutError("timed out"), "gave no answer to the request for the build's timeline"),
        ((203, b"<html>Sign in</html>"), "HTTP 203"),
    ],
    ids=["401", "timeout", "sign-in-page"],
)
def test_azure_devops_refuses_a_timeline_not_answered(answer: Answer, said: str) -> None:
    assert said in _refused(_azure_env(), _Provider({TIMELINE: answer}))


def test_azure_devops_refuses_an_earlier_attempts_timeline_not_answered() -> None:
    provider = _Provider({TIMELINE: _timeline(earlier=True), EARLIER: (500, b"")})

    message = _refused(_azure_env(), provider)

    assert "HTTP 500 to the request for the timeline of the Staging job's attempt 1" in message


def test_azure_devops_refuses_a_missing_token() -> None:
    environ = {**_azure_env(), "SYSTEM_ACCESSTOKEN": ""}

    message = _refused(environ, _Provider({}))

    assert "SYSTEM_ACCESSTOKEN: $(System.AccessToken)" in message


# ── Elsewhere ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "environ", [{"GITLAB_CI": "true"}, {}, {"CI": "true"}], ids=["gitlab", "no-ci", "other-ci"]
)
def test_gitlab_and_anywhere_else_are_refused_naming_the_two_providers(
    environ: dict[str, str],
) -> None:
    provider = _Provider({})

    message = _refused(environ, provider)

    assert "GitHub Actions" in message and "Azure DevOps" in message
    assert ("release code" in message) == ("GITLAB_CI" in environ)
    assert provider.requests == []


# ── The token ─────────────────────────────────────────────────────────────


def _echoing(token: str) -> dict[str, str]:
    """A refusal whose message repeats the token it was sent."""
    return {"message": f"The token {token} is not accepted."}


def _last_line(output: str) -> str:
    """The command's own line: the job reads the last, since a log line may come first (on
    Windows, the CPU QoS line every command logs)."""
    assert output.endswith("\n"), output
    return output.splitlines()[-1]


def _in_ci(monkeypatch: pytest.MonkeyPatch, environ: Mapping[str, str]) -> None:
    """Run the command in *environ*'s CI alone, whatever CI the tests themselves run in."""
    for name in ("GITHUB_ACTIONS", "TF_BUILD", "GITLAB_CI"):
        monkeypatch.delenv(name, raising=False)
    for name, value in environ.items():
        monkeypatch.setenv(name, value)


@pytest.mark.parametrize(
    ("environ", "provider", "token", "address", "code"),
    [
        (
            _github_env(attempt=2),
            _second_attempt("completed", "skipped"),
            GITHUB_TOKEN,
            API + "/",
            0,
        ),
        (
            _github_env(),
            _Provider({ARTIFACTS: (401, _echoing(GITHUB_TOKEN))}),
            GITHUB_TOKEN,
            API + "/",
            1,
        ),
        (_azure_env(), _after_an_attempt("completed", "skipped"), ADO_TOKEN, COLLECTION, 0),
        (
            _azure_env(),
            _Provider({TIMELINE: _timeline(earlier=False), ARTIFACT: (403, _echoing(ADO_TOKEN))}),
            ADO_TOKEN,
            COLLECTION,
            1,
        ),
    ],
    ids=["github-pass", "github-refusal", "azure-devops-pass", "azure-devops-refusal"],
)
def test_the_token_goes_to_the_providers_own_address_alone_and_is_never_printed(
    runner: CliRunner,
    monkeypatch: pytest.MonkeyPatch,
    environ: dict[str, str],
    provider: _Provider,
    token: str,
    address: str,
    code: int,
) -> None:
    _in_ci(monkeypatch, environ)
    monkeypatch.setattr(_ci_run, "http_get", provider)

    result = runner.invoke(cli, ["ci", "check-run"])

    assert result.exit_code == code, result.output
    assert provider.requests
    for url, headers in provider.requests:
        assert url.startswith(address), url
        assert headers["Authorization"] == f"Bearer {token}"
    assert token not in result.output
    if code == 0:
        assert "staging may be deployed" in _last_line(result.output)
    else:
        assert "is not accepted" in result.output


def test_check_run_outside_ci_exits_1(runner: CliRunner, monkeypatch: pytest.MonkeyPatch) -> None:
    _in_ci(monkeypatch, {})
    monkeypatch.setattr(_ci_run, "http_get", _Provider({}))

    result = runner.invoke(cli, ["ci", "check-run"])

    assert result.exit_code == 1
    assert "GitHub Actions and Azure DevOps" in result.output


# ── The real request ──────────────────────────────────────────────────────


@pytest.fixture
def server() -> Iterator[tuple[str, list[str]]]:
    """A server on loopback: ``/moved`` redirects to ``/elsewhere``, ``/missing`` answers 404
    with a body; every path asked is recorded."""
    asked: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            return None

        def do_GET(self) -> None:
            asked.append(self.path)
            if self.path == "/moved":
                self.send_response(302)
                self.send_header("Location", "/elsewhere")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body = b'{"typeKey": "ArtifactNotFoundException"}'
            self.send_response(404 if self.path == "/missing" else 200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = context_thread(httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", asked
    httpd.shutdown()
    httpd.server_close()


def test_the_request_follows_no_redirect(server: tuple[str, list[str]]) -> None:
    address, asked = server

    assert http_get(f"{address}/moved", {"Authorization": "Bearer t"})[0] == 302
    assert asked == ["/moved"]


def test_the_request_answers_an_error_status_with_its_body(server: tuple[str, list[str]]) -> None:
    address, _asked = server

    assert http_get(f"{address}/missing", {}) == (404, b'{"typeKey": "ArtifactNotFoundException"}')


# ── haute ci release-tag ──────────────────────────────────────────────────

COMMIT = "0123456789abcdef0123456789abcdef01234567"
CI = {"GITHUB_ACTIONS": "true", "GITHUB_RUN_ID": "77", "GITHUB_RUN_ATTEMPT": "1"}
IMAGE = "registry.example/pricing@sha256:" + "a" * 64


def _checked(staging: ModelVersion | AppImage) -> ReleaseRecord:
    target = "databricks" if isinstance(staging, ModelVersion) else "azure-container-apps"
    first = staged(target=target, model="pricing", commit=COMMIT, artefact=staging, environ=CI)
    return passed(passed(first, "smoked", environ=CI), "checked", environ=CI)


def _version(endpoint: str, version: str) -> ModelVersion:
    return ModelVersion(
        endpoint=endpoint,
        model=f"main.pricing.{endpoint}",
        version=version,
        version_id="5b0c7f0e-1d1e-4f3a-9a52-6f9d0f3b8c11",
        metastore_id="0f6a6a52-2d0b-4a0f-8f1d-6b1c4e2a9d77",
    )


def _image(app: str) -> AppImage:
    return AppImage(app=app, image=IMAGE, version="1.4.0", revision=f"{app}--r1")


@pytest.mark.parametrize(
    ("staging", "production", "tag"),
    [
        (_version("pricing-staging", "12"), _version("pricing", "3"), "deploy/v3"),
        (_image("pricing-staging"), _image("pricing"), "deploy/0123456"),
    ],
    ids=["databricks", "app"],
)
def test_release_tag_prints_the_tag_of_the_production_steps_record(
    runner: CliRunner,
    tmp_path: Path,
    staging: ModelVersion | AppImage,
    production: ModelVersion | AppImage,
    tag: str,
) -> None:
    receipt = tmp_path / "released.json"
    write_record(receipt, released(_checked(staging), production, environ=CI))

    result = runner.invoke(cli, ["ci", "release-tag", str(receipt)])

    assert result.exit_code == 0, result.output
    assert _last_line(result.output) == tag


def test_release_tag_refuses_another_steps_record(runner: CliRunner, tmp_path: Path) -> None:
    record = tmp_path / "checked.json"
    write_record(record, _checked(_image("pricing-staging")))

    result = runner.invoke(cli, ["ci", "release-tag", str(record)])

    assert result.exit_code == 1
    assert "is the impact analysis's record: the release tag takes the production step's" in (
        result.output
    )


def test_release_tag_without_a_record_tags_the_commit_checked_out(
    runner: CliRunner, tmp_path: Path
) -> None:
    init_repo(tmp_path)
    head = git_run(tmp_path, "rev-parse", "HEAD")

    result = runner.invoke(cli, ["ci", "release-tag"])

    assert result.exit_code == 0, result.output
    assert _last_line(result.output) == f"deploy/{head[:7]}"


def test_release_tag_without_a_record_or_a_commit_exits_1(
    runner: CliRunner, tmp_path: Path
) -> None:
    git_run(tmp_path, "init", "-b", "main")

    result = runner.invoke(cli, ["ci", "release-tag"])

    assert result.exit_code == 1
    assert "git names no commit checked out" in result.output
