"""The Azure DevOps pipeline and its pull request policy on the editor's Push.

A project pushed to Azure Repos opened a pull request that nothing checked: Azure DevOps
runs ``azure-pipelines.yml`` only once a pipeline is registered for it, and on a pull
request only through a build validation policy on the target branch, and neither is in the
repository. The Push that lands there now makes the two where they are absent and reports
what it found, never altering one that is there and never failing the push.

The remote is a local bare repository that reads as Azure Repos' ``acme/Pricing
Models/motor``. ``az`` is stubbed where its process is run and Azure DevOps at the
opener its requests go through, answering in the shapes the real service gave (captured
30 November 2026); every other process runs.
"""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlsplit

import psutil
import pytest

from haute import _ci_pipeline, _git
from haute._ci_pipeline import (
    API_TIMEOUT_SECONDS,
    AZ_TIMEOUT_SECONDS,
    AzureRepository,
    azure_repository,
)
from haute.cli import cli
from tests._git_helpers import git_run, init_repo
from tests._project import use_project

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

_WORKING = "pricing/test-user/dev"
_AZ = "/usr/bin/az"
_TOKEN = "eyJ0eXAi.entra-token-for-azure-devops.sig"
_REPOSITORY = "acme/Pricing Models/motor"
_URL = "https://acme@dev.azure.com/acme/Pricing%20Models/_git/motor"
_REPOSITORY_ID = "af92899a-31e9-475a-a518-ac30423379e2"
_BUILD_POLICY = "0609b952-1397-4640-95ec-e00a01b2c241"
_API = "/acme/Pricing%20Models/_apis/"
_REAL_WHICH = shutil.which

_NO_EDIT_POLICIES = (
    "TF401027: You need the Git 'EditPolicies' permission to perform this action. "
    "Details: identity 'analyst@acme.example', scope 'branch'."
)


class _Az:
    """``az`` as the step runs it: asked for a token, and every call.

    Whether the working branch was on the remote is noted on each call, so a test can see
    what the remote held by then. *failure* is what a failing ``az`` writes, *raises* what
    running it raises, and *token* what it answers.
    """

    def __init__(
        self,
        project: Path,
        failure: str | None = None,
        raises: Exception | None = None,
        token: str = _TOKEN,
    ) -> None:
        self.project = project
        self.failure = failure
        self.raises = raises
        self.token = token
        self.calls: list[list[str]] = []
        self.published_before: list[bool] = []

    def __call__(
        self, cmd: list[str], *, cwd: Path, env: dict[str, str], timeout: float
    ) -> subprocess.CompletedProcess[bytes]:
        assert cmd[0] == _AZ
        assert cwd == self.project
        assert timeout == AZ_TIMEOUT_SECONDS
        assert env["AZURE_CORE_ONLY_SHOW_ERRORS"] == "true"
        self.calls.append(list(cmd[1:]))
        self.published_before.append(_published(self.project))
        if self.raises is not None:
            raise self.raises
        if self.failure is not None:
            return subprocess.CompletedProcess(cmd, 1, b"", self.failure.encode())
        return subprocess.CompletedProcess(cmd, 0, f"{self.token}\r\n".encode(), b"")


class _Answer:
    """One answer of Azure DevOps', as the opener hands it back: its body, and the token
    that continues a listing cut short."""

    def __init__(self, body: bytes, more: str | None = None) -> None:
        self._body = body
        self.headers = Message()
        if more is not None:
            self.headers["x-ms-continuationtoken"] = more

    def __enter__(self) -> _Answer:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def read(self) -> bytes:
        return self._body


class _AzureDevOps:
    """Azure DevOps as the step asks it: one repository's pipelines and policies, and every
    request made of it.

    *refuse* answers a ``"METHOD resource"`` with an HTTP status and Azure DevOps' message,
    with a page that is not JSON when the message is ``None``, or with the bytes given
    for it; *answers* answers one with that JSON instead of its own; *unreachable* fails
    every request before it is answered; *raw* answers every request with those bytes.
    *page* cuts each listing into pages of that many, as Azure DevOps does a long one;
    *refuse_page* refuses a listing's pages after its first, and *endless* names the same
    next page for ever.
    """

    def __init__(
        self,
        pipelines: list[dict[str, Any]] | None = None,
        policies: list[dict[str, Any]] | None = None,
        refuse: dict[str, tuple[int, str | bytes | None]] | None = None,
        answers: dict[str, Any] | None = None,
        unreachable: bool = False,
        raw: bytes | None = None,
        page: int | None = None,
        refuse_page: str | None = None,
        endless: str | None = None,
    ) -> None:
        self.pipelines = list(pipelines or [])
        self.policies = list(policies or [])
        self.refuse = refuse or {}
        self.answers = answers or {}
        self.unreachable = unreachable
        self.raw = raw
        self.page = page
        self.refuse_page = refuse_page
        self.endless = endless
        self.requests: list[str] = []
        self.posted: dict[str, Any] = {}

    def open(self, request: Any, timeout: float) -> _Answer:
        assert timeout == API_TIMEOUT_SECONDS
        url = urlsplit(request.full_url)
        assert (url.scheme, url.hostname) == ("https", "dev.azure.com")
        assert url.path.startswith(_API), url.path
        assert request.get_header("Authorization") == f"Bearer {_TOKEN}"
        assert request.get_header("X-tfs-fedauthredirect") == "Suppress"
        resource = unquote(url.path.removeprefix(_API))
        query = {name: values[0] for name, values in parse_qs(url.query).items()}
        assert query.pop("api-version") == "7.1"
        asked = f"{request.get_method()} {resource}"
        self.requests.append(asked)
        if self.unreachable:
            raise urllib.error.URLError("[Errno 11001] getaddrinfo failed")
        refused = self.refuse.get(asked)
        if refused is None and asked == self.refuse_page and "continuationToken" in query:
            refused = (500, "TF400898: An Internal Error Occurred.")
        if refused is not None:
            status, message = refused
            body = b"<html>Service unavailable</html>"
            if isinstance(message, bytes):
                body = message
            elif message is not None:
                body = json.dumps({"$id": "1", "message": message, "errorCode": 0}).encode()
            raise urllib.error.HTTPError(
                request.full_url,
                status,
                "refused",
                hdrs=Message(),
                fp=io.BytesIO(body),
            )
        if self.raw is not None:
            return _Answer(self.raw)
        if asked in self.answers:
            return _Answer(json.dumps(self.answers[asked]).encode())
        if asked == "GET build/definitions":
            return self._listing(asked, query, self.pipelines, _PIPELINES_ASKED)
        if asked == "GET git/policy/configurations":
            return self._listing(asked, query, self.policies, _POLICIES_ASKED)
        return _Answer(json.dumps(self._answer(asked, query, request.data)).encode())

    def _listing(
        self, asked: str, query: dict[str, str], entries: list[dict[str, Any]], expected: Any
    ) -> _Answer:
        """One page of *entries*, and where the listing goes on when it is cut short."""
        token = query.pop("continuationToken", "0")
        assert query == expected
        if self.endless == asked:
            return _Answer(json.dumps({"count": 0, "value": []}).encode(), more="again")
        start = int(token)
        size = len(entries) if self.page is None else self.page
        shown = entries[start : start + size]
        more = str(start + size) if start + size < len(entries) else None
        return _Answer(json.dumps({"count": len(shown), "value": shown}).encode(), more=more)

    def _answer(self, asked: str, query: dict[str, str], data: bytes | None) -> Any:
        if asked == "GET git/repositories/motor":
            assert query == {}
            return {"id": _REPOSITORY_ID, "name": "motor", "defaultBranch": "refs/heads/main"}
        assert data is not None, asked
        body = json.loads(data)
        self.posted[asked] = body
        if asked == "POST pipelines":
            made = _pipeline(7, name=body["name"], file=body["configuration"]["path"])
            self.pipelines.append(made)
            return {"id": 7, "name": body["name"], "folder": "\\", "revision": 1}
        if asked == "POST policy/configurations":
            self.policies.append({"id": 3, "isDeleted": False, **body})
            return {"id": 3, **body}
        raise AssertionError(f"unexpected request: {asked}")

    @property
    def posts(self) -> list[str]:
        return [asked for asked in self.requests if asked.startswith("POST")]


_PIPELINES_ASKED = {
    "repositoryId": _REPOSITORY_ID,
    "repositoryType": "TfsGit",
    "includeAllProperties": "true",
}
_POLICIES_ASKED = {
    "repositoryId": _REPOSITORY_ID,
    "refName": "refs/heads/main",
    "policyType": _BUILD_POLICY,
}


def _pipeline(
    pipeline_id: int,
    *,
    name: str = "motor",
    file: str = "azure-pipelines.yml",
    status: str = "enabled",
) -> dict[str, Any]:
    """A pipeline as ``build/definitions`` lists it with all its properties."""
    return {
        "id": pipeline_id,
        "name": name,
        "path": "\\",
        "queueStatus": status,
        "process": {"yamlFilename": file, "type": 2},
        "repository": {"id": _REPOSITORY_ID, "type": "TfsGit"},
    }


def _policy(
    pipeline_id: int, *, enabled: bool = True, deleted: bool = False, by_hand: bool = False
) -> dict[str, Any]:
    """A build validation as ``git/policy/configurations`` lists it."""
    return {
        "id": 1,
        "isEnabled": enabled,
        "isBlocking": True,
        "isDeleted": deleted,
        "type": {"id": _BUILD_POLICY, "displayName": "Build"},
        "settings": {
            "buildDefinitionId": pipeline_id,
            "displayName": "Validate",
            "manualQueueOnly": by_hand,
            "queueOnSourceUpdateOnly": False,
            "validDuration": 0.0,
            "scope": [
                {
                    "matchKind": "Exact",
                    "refName": "refs/heads/main",
                    "repositoryId": _REPOSITORY_ID,
                }
            ],
        },
    }


def _point_origin_at(monkeypatch: pytest.MonkeyPatch, fetch: str, push: str | None = None) -> None:
    """``origin`` reads as fetching from *fetch* and pushing to *push* (else *fetch*);
    git itself still pushes to the bare remote."""
    real_url, real_pushes = _git.remote_url, _git.remote_push_urls

    def remote_url(name: str, cwd: Path | None = None) -> str | None:
        return fetch if name == "origin" else real_url(name, cwd)

    def remote_push_urls(name: str, cwd: Path | None = None) -> list[str]:
        return [push or fetch] if name == "origin" else real_pushes(name, cwd)

    monkeypatch.setattr(_git, "remote_url", remote_url)
    monkeypatch.setattr(_git, "remote_push_urls", remote_push_urls)


def _make_project(
    runner: Any, tmp_path: Path, client: TestClient, pipeline_file: str | None = None
) -> Path:
    """A project on Azure DevOps as ``haute init`` makes it, its pipeline file replaced by
    *pipeline_file* when given, with a working branch and an empty bare remote ``origin``."""
    project_dir = tmp_path / "motor"
    project_dir.mkdir()
    use_project(project_dir)
    result = runner.invoke(cli, ["init", "--target", "databricks", "--ci", "azure-devops"])
    assert result.exit_code == 0, result.output
    if pipeline_file is not None:
        (project_dir / "azure-pipelines.yml").write_text(
            pipeline_file, encoding="utf-8", newline="\n"
        )
    init_repo(project_dir)
    bare = tmp_path / "origin.git"
    git_run(project_dir, "init", "--bare", str(bare))
    git_run(project_dir, "remote", "add", "origin", str(bare))
    adopted = client.post("/api/git/working-branch", json={"branch": _WORKING, "create": True})
    assert adopted.status_code == 200, adopted.text
    return project_dir


@pytest.fixture
def project(runner, tmp_path: Path, client: TestClient) -> Path:
    return _make_project(runner, tmp_path, client)


@pytest.fixture
def on_azure_repos(monkeypatch: pytest.MonkeyPatch) -> None:
    """``origin`` reads as Azure Repos' ``acme/Pricing Models/motor``."""
    _point_origin_at(monkeypatch, _URL)


def _push(client: TestClient, az: _Az, devops: _AzureDevOps, *, installed: bool = True) -> Any:
    def which(name: str, *args: Any, **kwargs: Any) -> str | None:
        if name == "az":
            return _AZ if installed else None
        return _REAL_WHICH(name, *args, **kwargs)

    def build_opener(*handlers: Any) -> _AzureDevOps:
        # A redirect is never followed: the token goes to Azure DevOps alone.
        assert handlers == (_ci_pipeline._NoRedirect,)
        return devops

    with (
        patch("haute._ci_pipeline.shutil.which", side_effect=which),
        patch("haute._ci_pipeline.run_process_tree", side_effect=az),
        patch("haute._ci_pipeline.urllib.request.build_opener", side_effect=build_opener),
    ):
        return client.post("/api/git/push", json={"remote": "origin"})


def _published(project: Path) -> bool:
    return f"refs/heads/{_WORKING}" in git_run(project, "ls-remote", "origin")


# ---------------------------------------------------------------------------
# The repository a remote names
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "https://dev.azure.com/acme/Pricing%20Models/_git/motor",
        "https://acme@dev.azure.com/acme/Pricing%20Models/_git/motor/",
        "https://acme.visualstudio.com/Pricing%20Models/_git/motor",
        "https://acme.visualstudio.com/DefaultCollection/Pricing%20Models/_git/motor",
        "git@ssh.dev.azure.com:v3/acme/Pricing%20Models/motor",
        "ssh://git@ssh.dev.azure.com:22/v3/acme/Pricing%20Models/motor",
        "acme@vs-ssh.visualstudio.com:v3/acme/Pricing%20Models/motor",
    ],
)
def test_a_remote_in_azure_repos_names_its_repository(url: str) -> None:
    assert azure_repository(url) == AzureRepository("acme", "Pricing Models", "motor")


def test_a_repository_named_as_its_project_is_named_without_it() -> None:
    expected = AzureRepository("acme", "motor", "motor")
    assert azure_repository("https://dev.azure.com/acme/_git/motor") == expected
    assert azure_repository("https://acme.visualstudio.com/_git/motor") == expected


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/acme/motor.git",
        "https://devops.acme.example/tfs/DefaultCollection/Pricing/_git/motor",
        "https://dev.azure.com",
        "https://[dev.azure.com/acme/Pricing/_git/motor",
        "https://dev.azure.com/acme/Pricing/_git/%ff",
        "https://dev.azure.com/acme/Pricing/motor",
        "https://dev.azure.com/acme/Pricing/_git/motor/extra",
        "https://dev.azure.com/acme/Pricing/_git/a%2Fb",
        "https://dev.azure.com/acme/Pricing/_git/..",
        "https://dev.azure.com/ac.me/Pricing/_git/motor",
        "http://dev.azure.com/acme/Pricing/_git/motor",
        "git@ssh.dev.azure.com:acme/Pricing/motor",
        "git@github.com:v3/acme/Pricing/motor",
        "/srv/git/motor.git",
        "C:\\repos\\motor.git",
    ],
)
def test_a_remote_elsewhere_names_no_repository(url: str) -> None:
    assert azure_repository(url) is None


def test_a_file_is_read_from_its_branch_with_its_path_in_the_repository(tmp_path: Path) -> None:
    init_repo(tmp_path)
    folder = tmp_path / "pricing" / "motor"
    folder.mkdir(parents=True)
    (folder / "azure-pipelines.yml").write_text("trigger: none\n", encoding="utf-8", newline="\n")
    git_run(tmp_path, "add", ".")
    git_run(tmp_path, "commit", "-m", "A project in a folder")
    (folder / "azure-pipelines.yml").write_text("edited, not committed\n", encoding="utf-8")

    assert _git.branch_file("main", "azure-pipelines.yml", folder) == (
        "trigger: none\n",
        "pricing/motor/azure-pipelines.yml",
    )
    assert _git.branch_file("main", "azure-pipelines.yml", tmp_path) is None
    assert _git.branch_file("elsewhere", "azure-pipelines.yml", folder) is None
    # A commit answers for itself, whatever its branch has become since.
    published = git_run(tmp_path, "rev-parse", "main")
    git_run(tmp_path, "commit", "-am", "Another commit, in no push")
    assert _git.commit_file(published, "azure-pipelines.yml", folder) == (
        "trigger: none\n",
        "pricing/motor/azure-pipelines.yml",
    )
    assert _git.commit_file(published, "absent.yml", folder) is None


# ---------------------------------------------------------------------------
# The Push
# ---------------------------------------------------------------------------


@pytest.mark.usefixtures("on_azure_repos")
def test_a_push_makes_the_pipeline_and_its_policy_once_it_has_landed(
    client: TestClient, project: Path
) -> None:
    az, devops = _Az(project), _AzureDevOps()

    res = _push(client, az, devops)

    assert res.status_code == 200, res.text
    assert res.json()["ci_pipeline"] == {
        "repository": _REPOSITORY,
        "state": "ready",
        "missing": [],
        "created": ["pipeline", "policy"],
        "problem": None,
    }
    assert az.calls == [
        [
            "account",
            "get-access-token",
            "--resource",
            "499b84ac-1321-427f-aa17-267ca6975798",
            "--query",
            "accessToken",
            "--output",
            "tsv",
        ]
    ]
    # Azure DevOps is asked only once the branch is there for it to run.
    assert az.published_before == [True]
    assert devops.requests == [
        "GET git/repositories/motor",
        "GET build/definitions",
        "POST pipelines",
        "GET git/policy/configurations",
        "POST policy/configurations",
    ]
    assert devops.posted["POST pipelines"] == {
        "name": "motor",
        "folder": "\\",
        "configuration": {
            "type": "yaml",
            "path": "azure-pipelines.yml",
            "repository": {"id": _REPOSITORY_ID, "type": "azureReposGit"},
        },
    }
    # The policy runs the pipeline it was just given on pull requests into main, and holds
    # none back.
    assert devops.posted["POST policy/configurations"] == {
        "isEnabled": True,
        "isBlocking": False,
        "type": {"id": _BUILD_POLICY},
        "settings": {
            "buildDefinitionId": 7,
            "displayName": "Validate",
            "manualQueueOnly": False,
            "queueOnSourceUpdateOnly": False,
            "validDuration": 0,
            "scope": [
                {
                    "repositoryId": _REPOSITORY_ID,
                    "refName": "refs/heads/main",
                    "matchKind": "Exact",
                }
            ],
        },
    }


@pytest.mark.usefixtures("on_azure_repos")
def test_the_next_push_finds_both_and_makes_nothing(client: TestClient, project: Path) -> None:
    az, devops = _Az(project), _AzureDevOps()
    assert _push(client, az, devops).json()["ci_pipeline"]["created"] == ["pipeline", "policy"]
    devops.requests.clear()

    res = _push(client, az, devops)

    assert res.status_code == 200, res.text
    assert res.json()["ci_pipeline"] == {
        "repository": _REPOSITORY,
        "state": "ready",
        "missing": [],
        "created": [],
        "problem": None,
    }
    assert devops.posts == []
    assert len(devops.pipelines) == len(devops.policies) == 1


@pytest.mark.usefixtures("on_azure_repos")
def test_a_pipeline_and_a_policy_someone_made_are_left_as_they_are(
    client: TestClient, project: Path
) -> None:
    # Made in Azure DevOps' own pages, which record the file with its leading slash, and
    # beside a pipeline of another file with a policy that runs it, a pipeline that is no
    # YAML file's, and a policy of no pipeline's.
    classic = {**_pipeline(3, name="classic"), "process": {"type": 1}}
    devops = _AzureDevOps(
        pipelines=[
            _pipeline(2, name="nightly", file="/ci/nightly.yml"),
            classic,
            _pipeline(5, file="/azure-pipelines.yml"),
        ],
        policies=[
            _policy(2),
            {**_policy(9), "settings": None},
            {**_policy(9), "settings": {"buildDefinitionId": "5"}},
            _policy(5),
        ],
    )
    before = json.dumps([devops.pipelines, devops.policies])

    res = _push(client, _Az(project), devops)

    assert res.json()["ci_pipeline"]["state"] == "ready"
    assert res.json()["ci_pipeline"]["created"] == []
    assert devops.posts == []
    assert json.dumps([devops.pipelines, devops.policies]) == before


@pytest.mark.usefixtures("on_azure_repos")
def test_a_policy_for_another_pipeline_does_not_check_this_one(
    client: TestClient, project: Path
) -> None:
    devops = _AzureDevOps(pipelines=[_pipeline(5)], policies=[_policy(2), _policy(5, deleted=True)])

    res = _push(client, _Az(project), devops)

    assert res.json()["ci_pipeline"]["created"] == ["policy"]
    assert devops.posted["POST policy/configurations"]["settings"]["buildDefinitionId"] == 5


@pytest.mark.usefixtures("on_azure_repos")
def test_a_refused_policy_is_reported_and_the_pipeline_and_the_push_stay(
    client: TestClient, project: Path
) -> None:
    devops = _AzureDevOps(refuse={"POST policy/configurations": (403, _NO_EDIT_POLICIES)})

    res = _push(client, _Az(project), devops)

    assert res.status_code == 200, res.text
    assert _published(project)
    assert res.json()["ci_pipeline"] == {
        "repository": _REPOSITORY,
        "state": "missing",
        "missing": ["policy"],
        "created": ["pipeline"],
        "problem": (
            f"Pull requests into main are not checked on {_REPOSITORY}: the policy that runs "
            f"motor on them could not be made: Azure DevOps answered HTTP 403: "
            f"{_NO_EDIT_POLICIES}"
        ),
    }
    assert len(devops.pipelines) == 1
    assert devops.policies == []


@pytest.mark.usefixtures("on_azure_repos")
def test_a_refused_pipeline_is_reported_and_no_policy_is_asked_for(
    client: TestClient, project: Path
) -> None:
    refusal = "Access denied. analyst@acme.example needs Create build pipeline permissions."
    devops = _AzureDevOps(refuse={"POST pipelines": (403, refusal)})

    res = _push(client, _Az(project), devops)

    assert res.status_code == 200, res.text
    assert _published(project)
    assert res.json()["ci_pipeline"] == {
        "repository": _REPOSITORY,
        "state": "missing",
        "missing": ["pipeline", "policy"],
        "created": [],
        "problem": (
            f"No pipeline runs azure-pipelines.yml on {_REPOSITORY}, and one could not be "
            f"made: Azure DevOps answered HTTP 403: {refusal}"
        ),
    }
    assert devops.requests == [
        "GET git/repositories/motor",
        "GET build/definitions",
        "POST pipelines",
    ]


@pytest.mark.usefixtures("on_azure_repos")
def test_a_disabled_policy_is_left_disabled_and_said(client: TestClient, project: Path) -> None:
    devops = _AzureDevOps(pipelines=[_pipeline(5)], policies=[_policy(5, enabled=False)])

    res = _push(client, _Az(project), devops)

    assert res.json()["ci_pipeline"] == {
        "repository": _REPOSITORY,
        "state": "missing",
        "missing": ["policy"],
        "created": [],
        "problem": (
            f"Pull requests into main are not checked on {_REPOSITORY}: the policy that runs "
            "motor on them is disabled."
        ),
    }
    assert devops.posts == []
    assert devops.policies == [_policy(5, enabled=False)]


@pytest.mark.usefixtures("on_azure_repos")
def test_no_azure_cli_is_reported_and_the_push_lands(client: TestClient, project: Path) -> None:
    az, devops = _Az(project), _AzureDevOps()

    res = _push(client, az, devops, installed=False)

    assert res.status_code == 200, res.text
    assert _published(project)
    report = res.json()["ci_pipeline"]
    assert (report["state"], report["missing"], report["created"]) == ("unknown", [], [])
    assert report["problem"].startswith("The Azure CLI (az) is not installed")
    assert az.calls == []
    assert devops.requests == []


@pytest.mark.usefixtures("on_azure_repos")
def test_an_azure_cli_with_no_sign_in_is_reported_in_its_own_words(
    client: TestClient, project: Path
) -> None:
    az = _Az(project, failure="ERROR: Please run 'az login' to setup account.")
    devops = _AzureDevOps()

    res = _push(client, az, devops)

    assert res.status_code == 200, res.text
    assert res.json()["ci_pipeline"] == {
        "repository": _REPOSITORY,
        "state": "unknown",
        "missing": [],
        "created": [],
        "problem": (
            "`az account get-access-token` failed: ERROR: Please run 'az login' to setup account."
        ),
    }
    assert devops.requests == []


@pytest.mark.usefixtures("on_azure_repos")
@pytest.mark.parametrize(
    ("az_options", "problem"),
    [
        (
            {"raises": subprocess.TimeoutExpired(_AZ, AZ_TIMEOUT_SECONDS)},
            "`az account get-access-token` did not finish within 30 seconds.",
        ),
        (
            {"raises": OSError("Access is denied")},
            "`az account get-access-token` could not run: Access is denied",
        ),
        (
            {"token": ""},
            "`az account get-access-token` answered with no token: run `az login`.",
        ),
    ],
)
def test_an_azure_cli_that_answers_no_token_is_reported(
    client: TestClient, project: Path, az_options: dict[str, Any], problem: str
) -> None:
    devops = _AzureDevOps()

    res = _push(client, _Az(project, **az_options), devops)

    assert res.status_code == 200, res.text
    assert _published(project)
    report = res.json()["ci_pipeline"]
    assert (report["state"], report["problem"]) == ("unknown", problem)
    assert devops.requests == []


@pytest.mark.usefixtures("on_azure_repos")
@pytest.mark.parametrize("status", [401, 302])
def test_a_sign_in_azure_devops_does_not_accept_is_reported(
    client: TestClient, project: Path, status: int
) -> None:
    devops = _AzureDevOps(refuse={"GET git/repositories/motor": (status, "")})

    res = _push(client, _Az(project), devops)

    assert res.status_code == 200, res.text
    report = res.json()["ci_pipeline"]
    assert report["state"] == "unknown"
    assert report["problem"] == (
        "Azure DevOps did not accept the Azure CLI's sign-in for acme: run `az login` as an "
        "account of that organization."
    )
    assert devops.posts == []


@pytest.mark.usefixtures("on_azure_repos")
def test_an_azure_devops_that_cannot_be_reached_is_reported(
    client: TestClient, project: Path
) -> None:
    res = _push(client, _Az(project), _AzureDevOps(unreachable=True))

    assert res.status_code == 200, res.text
    assert _published(project)
    report = res.json()["ci_pipeline"]
    assert report["state"] == "unknown"
    assert report["problem"] == (
        "Azure DevOps could not be reached: [Errno 11001] getaddrinfo failed"
    )


@pytest.mark.usefixtures("on_azure_repos")
@pytest.mark.parametrize(
    ("raw", "problem"),
    [
        (b"<html>Sign in</html>", "Azure DevOps answered with something other than JSON."),
        (b'{"id": 7}', "Azure DevOps answered with something other than the repository."),
    ],
)
def test_an_answer_that_is_not_azure_devops_is_reported(
    client: TestClient, project: Path, raw: bytes, problem: str
) -> None:
    devops = _AzureDevOps(raw=raw)

    res = _push(client, _Az(project), devops)

    assert res.status_code == 200, res.text
    report = res.json()["ci_pipeline"]
    assert (report["state"], report["problem"]) == ("unknown", problem)
    assert devops.posts == []


@pytest.mark.usefixtures("on_azure_repos")
def test_the_token_never_reaches_the_report(client: TestClient, project: Path) -> None:
    devops = _AzureDevOps(
        refuse={"GET build/definitions": (500, f"Bearer {_TOKEN} could not be validated")}
    )

    res = _push(client, _Az(project), devops)

    assert res.json()["ci_pipeline"]["state"] == "unknown"
    assert "could not be validated" in res.json()["ci_pipeline"]["problem"]
    assert _TOKEN not in res.text


@pytest.mark.usefixtures("on_azure_repos")
@pytest.mark.parametrize("said", [None, b'{"errorCode": 0}', b'{"message": "  "}'])
def test_a_refusal_that_says_nothing_is_reported_by_its_status(
    client: TestClient, project: Path, said: bytes | None
) -> None:
    devops = _AzureDevOps(refuse={"GET build/definitions": (503, said)})

    res = _push(client, _Az(project), devops)

    report = res.json()["ci_pipeline"]
    assert (report["state"], report["problem"]) == ("unknown", "Azure DevOps answered HTTP 503.")
    assert devops.posts == []


def test_a_redirect_is_answered_and_never_followed() -> None:
    """The token must reach Azure DevOps alone: the opener every request goes through
    hands a redirect back as the answer it is, so nothing is sent to where it points."""
    asked: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            asked.append(self.path)
            self.send_response(302)
            self.send_header("Location", "/sign-in")
            self.end_headers()

        def log_message(self, *args: Any) -> None:
            return None

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        serving = threading.Thread(target=server.serve_forever, daemon=True)
        serving.start()
        try:
            opener = urllib.request.build_opener(_ci_pipeline._NoRedirect)
            with pytest.raises(urllib.error.HTTPError) as refused:
                opener.open(f"http://127.0.0.1:{server.server_port}/api", timeout=10)
        finally:
            server.shutdown()
            serving.join()

    assert refused.value.code == 302
    assert asked == ["/api"]


@pytest.mark.usefixtures("on_azure_repos")
@pytest.mark.parametrize(
    ("asked", "answer", "problem"),
    [
        (
            "GET build/definitions",
            {"count": 1, "value": "one"},
            "Azure DevOps answered with something other than the repository's pipelines.",
        ),
        (
            "GET build/definitions",
            {
                "count": 1,
                "value": [{"name": "motor", "process": {"yamlFilename": "azure-pipelines.yml"}}],
            },
            "Azure DevOps answered with something other than a pipeline.",
        ),
        (
            # A pipeline listed without the status that says whether it starts runs.
            "GET build/definitions",
            {
                "count": 1,
                "value": [
                    {"id": 5, "name": "motor", "process": {"yamlFilename": "azure-pipelines.yml"}}
                ],
            },
            "Azure DevOps answered with something other than a pipeline.",
        ),
    ],
)
def test_pipelines_that_cannot_be_read_are_reported_and_nothing_is_made(
    client: TestClient, project: Path, asked: str, answer: Any, problem: str
) -> None:
    devops = _AzureDevOps(answers={asked: answer})

    res = _push(client, _Az(project), devops)

    assert res.status_code == 200, res.text
    report = res.json()["ci_pipeline"]
    assert (report["state"], report["created"], report["problem"]) == ("unknown", [], problem)
    assert devops.posts == []


@pytest.mark.usefixtures("on_azure_repos")
def test_a_pipeline_azure_devops_does_not_answer_with_is_reported_missing(
    client: TestClient, project: Path
) -> None:
    devops = _AzureDevOps(answers={"POST pipelines": ["made"]})

    res = _push(client, _Az(project), devops)

    report = res.json()["ci_pipeline"]
    assert (report["state"], report["missing"]) == ("missing", ["pipeline", "policy"])
    assert report["problem"] == (
        f"No pipeline runs azure-pipelines.yml on {_REPOSITORY}, and one could not be made: "
        "Azure DevOps answered with something other than a pipeline."
    )
    assert devops.posts == ["POST pipelines"]


@pytest.mark.usefixtures("on_azure_repos")
def test_policies_that_cannot_be_read_are_reported_with_the_pipeline_made(
    client: TestClient, project: Path
) -> None:
    refusal = "TF400898: An Internal Error Occurred."
    devops = _AzureDevOps(refuse={"GET git/policy/configurations": (500, refusal)})

    res = _push(client, _Az(project), devops)

    assert res.status_code == 200, res.text
    assert res.json()["ci_pipeline"] == {
        "repository": _REPOSITORY,
        "state": "unknown",
        "missing": [],
        "created": ["pipeline"],
        "problem": f"Azure DevOps answered HTTP 500: {refusal}",
    }
    assert devops.posts == ["POST pipelines"]


# ---------------------------------------------------------------------------
# What someone has set aside
# ---------------------------------------------------------------------------


@pytest.mark.usefixtures("on_azure_repos")
def test_a_policy_queued_only_by_hand_is_left_so_and_said(
    client: TestClient, project: Path
) -> None:
    devops = _AzureDevOps(pipelines=[_pipeline(5)], policies=[_policy(5, by_hand=True)])

    res = _push(client, _Az(project), devops)

    assert res.json()["ci_pipeline"] == {
        "repository": _REPOSITORY,
        "state": "missing",
        "missing": ["policy"],
        "created": [],
        "problem": (
            f"Pull requests into main are not checked on {_REPOSITORY}: the policy that runs "
            "motor on them queues it only by hand."
        ),
    }
    assert devops.posts == []
    assert devops.policies == [_policy(5, by_hand=True)]


@pytest.mark.usefixtures("on_azure_repos")
@pytest.mark.parametrize("status", ["disabled", "paused"])
def test_a_pipeline_that_starts_no_run_is_left_so_and_given_no_policy(
    client: TestClient, project: Path, status: str
) -> None:
    devops = _AzureDevOps(pipelines=[_pipeline(5, status=status)])

    res = _push(client, _Az(project), devops)

    assert res.json()["ci_pipeline"] == {
        "repository": _REPOSITORY,
        "state": "missing",
        "missing": ["pipeline"],
        "created": [],
        "problem": (
            f"Pull requests into main are not checked on {_REPOSITORY}: the pipeline motor "
            f"is {status}."
        ),
    }
    assert devops.posts == []
    assert devops.policies == []


@pytest.mark.usefixtures("on_azure_repos")
def test_an_enabled_policy_of_a_paused_pipeline_does_not_check_pull_requests(
    client: TestClient, project: Path
) -> None:
    devops = _AzureDevOps(pipelines=[_pipeline(5, status="paused")], policies=[_policy(5)])

    res = _push(client, _Az(project), devops)

    report = res.json()["ci_pipeline"]
    assert (report["state"], report["missing"]) == ("missing", ["pipeline"])
    assert report["problem"] == (
        f"Pull requests into main are not checked on {_REPOSITORY}: the pipeline motor is paused."
    )
    assert devops.posts == []


@pytest.mark.usefixtures("on_azure_repos")
def test_the_policy_is_made_for_the_first_pipeline_that_starts_runs(
    client: TestClient, project: Path
) -> None:
    devops = _AzureDevOps(pipelines=[_pipeline(8, name="motor-2"), _pipeline(5, status="disabled")])

    res = _push(client, _Az(project), devops)

    assert res.json()["ci_pipeline"]["state"] == "ready"
    assert res.json()["ci_pipeline"]["created"] == ["policy"]
    assert devops.posted["POST policy/configurations"]["settings"]["buildDefinitionId"] == 8


@pytest.mark.usefixtures("on_azure_repos")
def test_a_working_policy_of_any_of_the_files_pipelines_checks_pull_requests(
    client: TestClient, project: Path
) -> None:
    # Two pipelines run the file; the policy someone made runs the second.
    devops = _AzureDevOps(
        pipelines=[_pipeline(5), _pipeline(8, name="motor-2")], policies=[_policy(8)]
    )

    res = _push(client, _Az(project), devops)

    assert res.json()["ci_pipeline"]["state"] == "ready"
    assert res.json()["ci_pipeline"]["created"] == []
    assert devops.posts == []


# ---------------------------------------------------------------------------
# A listing Azure DevOps cuts short
# ---------------------------------------------------------------------------


@pytest.mark.usefixtures("on_azure_repos")
def test_a_pipeline_and_a_policy_past_the_first_page_are_found_and_nothing_is_made(
    client: TestClient, project: Path
) -> None:
    devops = _AzureDevOps(
        pipelines=[_pipeline(2, name="nightly", file="ci/nightly.yml"), _pipeline(5)],
        policies=[_policy(2), _policy(5, enabled=False)],
        page=1,
    )

    res = _push(client, _Az(project), devops)

    # The disabled policy on the second page is someone's decision, and is kept.
    report = res.json()["ci_pipeline"]
    assert (report["state"], report["missing"], report["created"]) == ("missing", ["policy"], [])
    assert report["problem"].endswith("the policy that runs motor on them is disabled.")
    assert devops.requests == [
        "GET git/repositories/motor",
        "GET build/definitions",
        "GET build/definitions",
        "GET git/policy/configurations",
        "GET git/policy/configurations",
    ]


@pytest.mark.usefixtures("on_azure_repos")
@pytest.mark.parametrize(
    ("listing", "created"),
    [("GET build/definitions", []), ("GET git/policy/configurations", ["pipeline"])],
)
def test_a_later_page_that_cannot_be_read_is_no_absence(
    client: TestClient, project: Path, listing: str, created: list[str]
) -> None:
    devops = _AzureDevOps(
        pipelines=[_pipeline(2, name="nightly", file="ci/nightly.yml")] * 2,
        policies=[_policy(2)] * 2,
        page=1,
        refuse_page=listing,
    )

    res = _push(client, _Az(project), devops)

    assert res.status_code == 200, res.text
    report = res.json()["ci_pipeline"]
    assert (report["state"], report["created"]) == ("unknown", created)
    assert report["problem"] == (
        "Azure DevOps answered HTTP 500: TF400898: An Internal Error Occurred."
    )
    # Nothing is made on the strength of the pages that were read.
    assert [asked for asked in devops.posts if asked != "POST pipelines"] == []
    assert ("POST pipelines" in devops.posts) is bool(created)


@pytest.mark.usefixtures("on_azure_repos")
def test_a_listing_that_never_ends_is_reported(client: TestClient, project: Path) -> None:
    devops = _AzureDevOps(endless="GET build/definitions")

    res = _push(client, _Az(project), devops)

    report = res.json()["ci_pipeline"]
    assert (report["state"], report["problem"]) == (
        "unknown",
        "Azure DevOps' listing of the repository's pipelines did not end.",
    )
    assert devops.requests.count("GET build/definitions") == 2
    assert devops.posts == []


# ---------------------------------------------------------------------------
# az's own processes
# ---------------------------------------------------------------------------


def _alive(pid: int) -> bool:
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


def test_an_az_that_hangs_is_ended_with_the_process_it_started(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``az`` is a batch file that starts Python, on Windows: ending the batch file alone
    leaves its child holding the output pipes, and the wait for them has no deadline. A
    real ``az`` that starts a child which never answers is ended, child and all, within
    the timeout and the time its pipes are drained for."""
    pid_file = tmp_path / "child.pid"
    child = tmp_path / "child.py"
    child.write_text(
        "import os, sys, time\n"
        "with open(sys.argv[1], 'w', encoding='utf-8') as out:\n"
        "    out.write(str(os.getpid()))\n"
        "time.sleep(120)\n",
        encoding="utf-8",
        newline="\n",
    )
    if sys.platform == "win32":
        az = tmp_path / "az.cmd"
        az.write_text(f'@"{sys.executable}" "{child}" "{pid_file}"\r\n', encoding="utf-8")
    else:
        az = tmp_path / "az"
        az.write_text(
            f'#!/bin/sh\n"{sys.executable}" "{child}" "{pid_file}"\n',
            encoding="utf-8",
            newline="\n",
        )
        az.chmod(0o755)
    monkeypatch.setattr(_ci_pipeline, "AZ_TIMEOUT_SECONDS", 3)

    started = time.monotonic()
    with pytest.raises(_ci_pipeline.CiPipelineError) as stopped:
        _ci_pipeline.access_token(str(az), tmp_path)
    elapsed = time.monotonic() - started

    assert str(stopped.value) == "`az account get-access-token` did not finish within 3 seconds."
    # The timeout, then at most the drain of pipes nothing holds any more.
    assert elapsed < 3 + 5 + 2
    started_child = int(pid_file.read_text(encoding="utf-8"))
    gone_by = time.monotonic() + 5
    while _alive(started_child) and time.monotonic() < gone_by:
        time.sleep(0.05)
    assert not _alive(started_child), "az's child outlived its deadline"


# ---------------------------------------------------------------------------
# Where no pipeline applies
# ---------------------------------------------------------------------------


def test_a_remote_outside_azure_repos_gets_no_report_and_az_never_runs(
    client: TestClient, project: Path
) -> None:
    az, devops = _Az(project), _AzureDevOps()

    res = _push(client, az, devops)

    assert res.status_code == 200, res.text
    assert res.json()["ci_pipeline"] is None
    assert az.calls == []
    assert devops.requests == []


def test_a_remote_that_pushes_to_another_repository_gets_no_report(
    client: TestClient, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _point_origin_at(
        monkeypatch, _URL, push="https://dev.azure.com/acme/Pricing%20Models/_git/fork"
    )
    az = _Az(project)

    res = _push(client, az, _AzureDevOps())

    assert res.status_code == 200, res.text
    assert res.json()["ci_pipeline"] is None
    assert az.calls == []


@pytest.mark.usefixtures("on_azure_repos")
def test_a_pipeline_file_of_the_teams_own_gets_no_report(
    runner, tmp_path: Path, client: TestClient
) -> None:
    # The team's own file at Haute's path: what runs it is theirs to set up.
    project = _make_project(
        runner, tmp_path, client, pipeline_file="trigger: none\nsteps:\n  - script: make\n"
    )
    az = _Az(project)

    res = _push(client, az, _AzureDevOps())

    assert res.status_code == 200, res.text
    assert res.json()["ci_pipeline"] is None
    assert az.calls == []
