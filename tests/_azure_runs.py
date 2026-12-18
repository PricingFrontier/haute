"""Azure DevOps' REST API as the generated pipeline's Package lock runs leave it, and the two
sign-ins a computer may hold, stood in at their seams for ``haute._azure_lock_run``
(specs/git-integration, The package lock CI made). Nothing here reaches the network or a
credential of this computer: the opener urllib builds is this module's, ``git credential
fill`` is answered before git runs (``tests/_github_runs.py``'s ``sign_in``), and ``az``
where its process is run. The answers are in the shapes the real service gave (captured
17 December 2026, and again on the 18th from runs the editor's Push started)."""

from __future__ import annotations

import base64
import io
import json
import re
import shutil
import subprocess
import urllib.error
import zipfile
from collections.abc import Mapping, Sequence
from email.message import Message
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from haute import _ci_pipeline, _git, _git_remote
from haute._ci_pipeline import API_TIMEOUT_SECONDS, _NoRedirect
from tests._github_runs import SignIn, refusal

REPOSITORY = "acme/Pricing Models/motor"
#: Where the project's remote reads as being, for the lock's reader and the run's starter.
URL = "https://acme@dev.azure.com/acme/Pricing%20Models/_git/motor"
REPOSITORY_ID = "af92899a-31e9-475a-a518-ac30423379e2"
PIPELINE_ID = 7
_API = "/acme/Pricing%20Models/_apis/"
#: The sign-in Git holds, and the pair it goes over the wire as, which no message may hold.
GIT_USER = "analyst@acme.example"
GIT_TOKEN = "eyJ0eXAi.gits-own-sign-in-for-azure-repos.sig"
GIT_PAIR = base64.b64encode(f"{GIT_USER}:{GIT_TOKEN}".encode()).decode("ascii")
GIT = f"Basic {GIT_PAIR}"
#: The Azure CLI's.
AZ_PATH = "/usr/bin/az"
AZ_TOKEN = "eyJ0eXAi.the-azure-clis-token-for-azure-devops.sig"
AZ = f"Bearer {AZ_TOKEN}"
SECRETS = (GIT_TOKEN, GIT_PAIR, AZ_TOKEN)
#: The host Azure DevOps sends an artifact's download to.
ARTIFACT_HOST = "artproduks1.artifacts.visualstudio.com"
_REAL_WHICH = shutil.which


def lock_zip(
    key: str,
    files: Mapping[str, bytes],
    *,
    name: str = "haute-lock-1",
    members: Sequence[tuple[str, bytes]] | None = None,
) -> bytes:
    """The zip Azure DevOps makes of the artifact ``haute ci lock``'s folder was kept as: the
    two files and ``key`` in a folder of the artifact's *name*, or *members* as given."""
    held = members
    if held is None:
        made = [*files.items(), ("key", f"{key}\n".encode())]
        held = [(f"{name}/{member}", data) for member, data in made]
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for member, data in held:
            archive.writestr(member, data)
    return out.getvalue()


def build(
    run_id: int,
    commit: str,
    *,
    branch: str,
    status: str = "completed",
    result: str | None = "failed",
    parameters: dict[str, str] | None = None,
    definition: int = PIPELINE_ID,
    repository: str = REPOSITORY_ID,
) -> dict[str, Any]:
    """A run as ``build/builds`` lists it: by default a Package lock run that finished
    failing, as one that kept a lock does. One still under way has no ``result``."""
    listed: dict[str, Any] = {
        "id": run_id,
        "buildNumber": f"20261217.{run_id}",
        "status": status,
        "reason": "manual",
        "sourceBranch": f"refs/heads/{branch}",
        "sourceVersion": commit,
        "queueTime": f"2026-12-17T10:{run_id % 60:02d}:00.0000000Z",
        "definition": {"id": definition, "name": "motor"},
        "repository": {"id": repository, "type": "TfsGit"},
        # As the service lists a run the editor started of a workbench's pipeline: every
        # parameter, the ones left at their defaults too.
        "templateParameters": (
            {"deployToDev": "False", "packageLock": "true"} if parameters is None else parameters
        ),
    }
    if result is not None:
        listed["result"] = result
    return listed


def pipeline(pipeline_id: int = PIPELINE_ID, *, status: str = "enabled") -> dict[str, Any]:
    """A pipeline of ``azure-pipelines.yml`` as ``build/definitions`` lists it."""
    return {
        "id": pipeline_id,
        "name": "motor",
        "path": "\\",
        "queueStatus": status,
        "process": {"yamlFilename": "azure-pipelines.yml", "type": 2},
        "repository": {"id": REPOSITORY_ID, "type": "TfsGit"},
    }


class _Answer:
    """What urllib's opener answers a request with: a body, and headers that name no next
    page."""

    def __init__(self, body: bytes) -> None:
        self._body = io.BytesIO(body)
        self.headers = Message()

    def read(self, size: int = -1) -> bytes:
        return self._body.read(size)

    def __enter__(self) -> _Answer:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


class AzureDevOps:
    """Azure DevOps' API for :data:`REPOSITORY` at the seam urllib builds openers at: the
    repository's pipelines, the runs it lists (whatever their kind, so the reader's own rules
    are what keep one out), their artifacts, each artifact's zip behind a redirect to the
    artifact host, the runs it is asked to start, and the refusals a test asks for. Every
    request is recorded with its host and the credential it carried."""

    def __init__(self) -> None:
        self.pipelines: list[dict[str, Any]] = [pipeline()]
        self.builds: list[dict[str, Any]] = []
        self.artifacts: dict[int, list[str]] = {}
        self.zips: dict[tuple[int, str], bytes] = {}
        #: The sign-ins the pipeline's runs may be read and started with: Git Credential
        #: Manager's own token is for code alone, as it is until told to sign in another way.
        self.runs_take: set[str] = {GIT, AZ}
        #: Those the artifact host gives a zip to, where they are not the same.
        self.zip_takes: set[str] | None = None
        #: A ``"METHOD resource"``, answered with this status and Azure DevOps' message.
        self.refuse: dict[str, tuple[int, str]] = {}
        #: An artifact's redirect sent elsewhere.
        self.redirect: dict[tuple[int, str], str] = {}
        #: The artifact host redirecting again, to this address.
        self.again: str | None = None
        #: The artifact host's own refusal.
        self.host_refuses: int | None = None
        #: The artifact host out of reach.
        self.host_unreachable = False
        #: Azure DevOps answering an artifact's zip itself, with no redirect.
        self.direct = False
        self.unreachable = False
        self.requests: list[tuple[str | None, str, str | None]] = []
        #: What each listing of runs asked for.
        self.listings: list[dict[str, str]] = []
        self.started: list[dict[str, Any]] = []

    def open(self, request: Any, timeout: float) -> _Answer:
        assert timeout == API_TIMEOUT_SECONDS
        url = urlsplit(request.full_url)
        credential = request.get_header("Authorization")
        query = {name: values[0] for name, values in parse_qs(url.query).items()}
        if url.hostname == ARTIFACT_HOST:
            self.requests.append((url.hostname, "GET the zip", credential))
            assert url.scheme == "https"
            if self.host_unreachable:
                raise urllib.error.URLError(f"[Errno 10054] reset while sending {credential}")
            if self.host_refuses is not None:
                raise refusal(request.full_url, self.host_refuses)
            taken = self.runs_take if self.zip_takes is None else self.zip_takes
            if credential not in taken:
                raise refusal(request.full_url, 401)
            if self.again is not None:
                raise refusal(request.full_url, 302, location=self.again)
            return _Answer(self.zips[int(query["run"]), query["name"]])
        assert (url.scheme, url.hostname) == ("https", "dev.azure.com"), request.full_url
        assert url.path.startswith(_API), url.path
        assert request.get_header("X-tfs-fedauthredirect") == "Suppress"
        assert query.pop("api-version") == "7.1"
        resource = unquote(url.path.removeprefix(_API))
        asked = f"{request.get_method()} {resource}"
        self.requests.append((url.hostname, asked, credential))
        if self.unreachable:
            raise urllib.error.URLError(f"[Errno 11001] getaddrinfo failed for {credential}")
        if credential not in (GIT, AZ):
            raise refusal(request.full_url, 401)
        if resource.startswith("build/") and credential not in self.runs_take:
            raise refusal(request.full_url, 401)
        if asked in self.refuse:
            status, message = self.refuse[asked]
            body = json.dumps({"$id": "1", "message": message, "errorCode": 0}).encode()
            raise refusal(request.full_url, status, body)
        return self._answer(request, asked, resource, query)

    def _answer(self, request: Any, asked: str, resource: str, query: dict[str, str]) -> _Answer:
        if asked == "GET git/repositories/motor":
            return _json({"id": REPOSITORY_ID, "name": "motor"})
        if asked == "GET build/definitions":
            return _json({"count": len(self.pipelines), "value": self.pipelines})
        if asked == "GET build/builds":
            self.listings.append(query)
            return _json({"count": len(self.builds), "value": self.builds})
        if asked == "POST build/builds":
            body = json.loads(request.data)
            self.started.append(body)
            run_id = 100 + len(self.started)
            self.builds.append(
                build(
                    run_id,
                    body["sourceVersion"],
                    branch=body["sourceBranch"].removeprefix("refs/heads/"),
                    status="notStarted",
                    result=None,
                    parameters=body["templateParameters"],
                    definition=body["definition"]["id"],
                )
            )
            return _json({"id": run_id, "status": "notStarted"})
        kept = re.fullmatch(r"GET build/builds/(\d+)/artifacts", asked)
        assert kept is not None, f"unexpected request: {request.full_url}"
        run_id = int(kept[1])
        if "artifactName" not in query:
            names = self.artifacts.get(run_id, [])
            listed = [{"id": n, "name": name} for n, name in enumerate(names, start=1)]
            return _json({"count": len(listed), "value": listed})
        assert query.pop("$format") == "zip"
        name = query.pop("artifactName")
        if self.direct:
            return _Answer(self.zips[run_id, name])
        where = self.redirect.get(
            (run_id, name), f"https://{ARTIFACT_HOST}/Aabc/_apis/content?run={run_id}&name={name}"
        )
        raise refusal(request.full_url, 302, location=where)

    def keeps(self, listed: dict[str, Any], data: bytes, name: str = "haute-lock-1") -> None:
        """*listed*, a run, among the runs, keeping the artifact *name* whose zip is *data*."""
        if listed not in self.builds:
            self.builds.append(listed)
        self.artifacts.setdefault(listed["id"], []).append(name)
        self.zips[listed["id"], name] = data

    @property
    def hosts(self) -> list[str | None]:
        return [host for host, _, _ in self.requests]

    @property
    def asked(self) -> list[str]:
        return [what for _, what, _ in self.requests]


def _json(answer: Any) -> _Answer:
    return _Answer(json.dumps(answer).encode())


class Az:
    """The Azure CLI as the sign-in asks it for a token: *installed*, and *failure*, what a
    failing ``az`` writes, as with no sign-in."""

    def __init__(self) -> None:
        self.installed = True
        self.failure: str | None = None
        self.calls = 0

    def __call__(self, cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        assert cmd[0] == AZ_PATH
        self.calls += 1
        if self.failure is not None:
            return subprocess.CompletedProcess(cmd, 1, b"", self.failure.encode())
        return subprocess.CompletedProcess(cmd, 0, f"{AZ_TOKEN}\r\n".encode(), b"")


@pytest.fixture
def devops(monkeypatch: pytest.MonkeyPatch) -> AzureDevOps:
    """Azure DevOps' API, stood in where urllib builds an opener."""
    stand_in = AzureDevOps()

    def build_opener(*handlers: object) -> AzureDevOps:
        # A redirect is never followed by urllib: each hop is judged before it is taken.
        assert handlers == (_NoRedirect,)
        return stand_in

    monkeypatch.setattr(_ci_pipeline.urllib.request, "build_opener", build_opener)
    return stand_in


@pytest.fixture
def az(monkeypatch: pytest.MonkeyPatch) -> Az:
    """The Azure CLI, stood in where it is found and where its process is run."""
    stand_in = Az()

    def which(name: str, *args: Any, **kwargs: Any) -> str | None:
        if name == "az":
            return AZ_PATH if stand_in.installed else None
        return _REAL_WHICH(name, *args, **kwargs)

    monkeypatch.setattr(_ci_pipeline.shutil, "which", which)
    monkeypatch.setattr(_ci_pipeline, "run_process_tree", stand_in)
    return stand_in


def gits_sign_in(sign_in: SignIn) -> None:
    """Git holds :data:`GIT_USER`'s sign-in for Azure Repos."""
    sign_in.answer = (
        f"protocol=https\nhost=dev.azure.com\nusername={GIT_USER}\npassword={GIT_TOKEN}\n"
    )


def on_azure_repos(monkeypatch: pytest.MonkeyPatch, url: str = URL) -> None:
    """The project's ``origin`` reads as *url*, for fetching and pushing alike, to the lock's
    reader and the run's starter, while git itself still fetches from and pushes to the bare
    repository the test made."""
    real_url, real_pushes = _git_remote.remote_url, _git_remote.remote_push_urls

    def remote_url(name: str, cwd: Path | None = None) -> str | None:
        return url if name == "origin" else real_url(name, cwd)

    def remote_push_urls(name: str, cwd: Path | None = None) -> list[str]:
        return [url] if name == "origin" else real_pushes(name, cwd)

    for module in (_git, _git_remote):
        monkeypatch.setattr(module, "remote_url", remote_url)
        monkeypatch.setattr(module, "remote_push_urls", remote_push_urls)
