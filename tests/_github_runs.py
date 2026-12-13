"""GitHub's API as the generated Package lock workflow's runs leave it, and the sign-in Git
holds, stood in at their seams for ``haute._ci_lock_run`` (specs/git-integration, The lock a
CI run kept). Nothing here reaches the network or a credential of this computer: the opener
urllib builds is this module's, and ``git credential fill`` is answered before git runs."""

from __future__ import annotations

import base64
import io
import json
import re
import subprocess
import urllib.error
import zipfile
from collections.abc import Callable, Mapping, Sequence
from email.message import Message
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from haute import _ci_lock_run, _git_core, _git_remote
from haute._ci_pipeline import API_TIMEOUT_SECONDS, _NoRedirect

REPOSITORY = "acme/motor"
#: Where the project's remote reads as being, for the lock's reader alone.
URL = f"https://github.com/{REPOSITORY}.git"
USER = "analyst"
TOKEN = "gho_" + "T0k3n" * 7 + "x"
#: The credential as it goes over the wire, which no message may hold either.
PAIR = base64.b64encode(f"{USER}:{TOKEN}".encode()).decode("ascii")
#: GitHub's storage, where an artifact's zip is redirected.
STORAGE = "results-receiver.actions.githubusercontent.example"
LOCK_WORKFLOW = ".github/workflows/lock.yml"


def lock_zip(
    key: str,
    files: Mapping[str, bytes],
    *,
    members: Sequence[tuple[str, bytes]] | None = None,
    compression: int = zipfile.ZIP_DEFLATED,
) -> bytes:
    """The artifact ``haute ci lock``'s folder makes: the two files and ``key`` at its root,
    or *members* in their place."""
    held = members if members is not None else [*files.items(), ("key", f"{key}\n".encode())]
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression) as archive:
        for name, data in held:
            archive.writestr(name, data)
    return out.getvalue()


def run(
    run_id: int,
    commit: str,
    *,
    branch: str,
    event: str = "push",
    path: str = LOCK_WORKFLOW,
    repository: str = REPOSITORY,
    created: str | None = None,
    status: str = "completed",
    conclusion: str | None = "failure",
) -> dict[str, Any]:
    """A workflow run as ``actions/workflows/lock.yml/runs`` lists it: by default one that
    finished failing, as a run that kept a lock does; ``conclusion`` is null while it runs."""
    return {
        "id": run_id,
        "name": "Package lock",
        "event": event,
        "path": path,
        "head_branch": branch,
        "head_sha": commit,
        "head_repository": {"id": 11, "full_name": repository},
        "repository": {"id": 10, "full_name": REPOSITORY},
        "created_at": created or f"2026-12-13T10:{run_id % 60:02d}:00Z",
        "run_attempt": 1,
        "status": status,
        "conclusion": conclusion,
        "pull_requests": [],
    }


def artifact(artifact_id: int, name: str, *, expired: bool = False) -> dict[str, Any]:
    """An artifact as ``runs/{id}/artifacts`` lists it."""
    return {"id": artifact_id, "name": name, "expired": expired, "size_in_bytes": 512}


class _Answer:
    """What urllib's opener answers a request with: a body read once."""

    def __init__(self, body: bytes) -> None:
        self._body = io.BytesIO(body)

    def read(self, size: int = -1) -> bytes:
        return self._body.read(size)

    def __enter__(self) -> _Answer:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


def refusal(url: str, status: int, body: bytes = b"", location: str | None = None) -> Exception:
    headers = Message()
    if location is not None:
        headers["Location"] = location
    return urllib.error.HTTPError(url, status, "refused", hdrs=headers, fp=io.BytesIO(body))


class GitHub:
    """GitHub's API for :data:`REPOSITORY` at the seam urllib builds openers at: the Package
    lock runs it lists (whatever their event, so the reader's own rules are what keep one
    out), their artifacts, each artifact's zip behind a redirect to GitHub's storage, and
    the refusals a test asks for. Every request is recorded with its host and the
    credential it carried."""

    def __init__(self) -> None:
        self.runs: list[dict[str, Any]] = []
        self.artifacts: dict[int, list[dict[str, Any]]] = {}
        self.zips: dict[int, bytes] = {}
        #: A path's prefix, answered with this status and body.
        self.refuse: dict[str, tuple[int, bytes]] = {}
        #: An artifact's redirect sent elsewhere.
        self.redirect: dict[int, str] = {}
        #: GitHub's storage redirecting again, to this address.
        self.again: str | None = None
        self.unreachable = False
        #: Entries a page of a listing holds; GitHub's is what the reader asks for.
        self.page: int | None = None
        #: A listing's total_count in place of its length.
        self.total: int | None = None
        self.requests: list[tuple[str | None, str, str | None]] = []
        #: The branch each listing of runs asked for.
        self.branches: list[str] = []

    def open(self, request: Any, timeout: float) -> _Answer:
        assert timeout == API_TIMEOUT_SECONDS
        url = urlsplit(request.full_url)
        credential = request.get_header("Authorization")
        self.requests.append((url.hostname, url.path, credential))
        if self.unreachable:
            raise urllib.error.URLError(f"[Errno 11001] getaddrinfo failed for {TOKEN}")
        query = {name: values[0] for name, values in parse_qs(url.query).items()}
        if url.hostname == STORAGE:
            assert url.scheme == "https" and credential is None, "the token left GitHub's API"
            if self.again is not None:
                raise refusal(request.full_url, 302, location=self.again)
            return _Answer(self.zips[int(query["artifact"])])
        assert (url.scheme, url.hostname) == ("https", "api.github.com"), request.full_url
        assert credential == f"Basic {PAIR}"
        for prefix, (status, body) in self.refuse.items():
            if url.path.startswith(prefix):
                raise refusal(request.full_url, status, body)
        listed = re.fullmatch(rf"/repos/{REPOSITORY}/actions/workflows/lock\.yml/runs", url.path)
        if listed is not None:
            assert query.pop("event") == "push"
            self.branches.append(query.pop("branch"))
            return self._page(self.runs, query, "workflow_runs")
        kept = re.fullmatch(rf"/repos/{REPOSITORY}/actions/runs/(\d+)/artifacts", url.path)
        if kept is not None:
            return self._page(self.artifacts.get(int(kept[1]), []), query, "artifacts")
        zipped = re.fullmatch(rf"/repos/{REPOSITORY}/actions/artifacts/(\d+)/zip", url.path)
        if zipped is not None:
            artifact_id = int(zipped[1])
            where = self.redirect.get(
                artifact_id, f"https://{STORAGE}/zip?artifact={artifact_id}&sig=signed"
            )
            raise refusal(request.full_url, 302, location=where)
        raise AssertionError(f"unexpected request: {request.full_url}")

    def _page(self, entries: list[dict[str, Any]], query: dict[str, str], field: str) -> _Answer:
        size = self.page or int(query.pop("per_page"))
        number = int(query.pop("page"))
        shown = entries[(number - 1) * size : number * size]
        total = len(entries) if self.total is None else self.total
        return _Answer(json.dumps({"total_count": total, field: shown}).encode())

    def keeps(
        self, run_entry: dict[str, Any], artifact_id: int, data: bytes, name: str = "haute-lock-1"
    ) -> None:
        """*run_entry* listed, keeping the artifact *name* whose zip is *data*."""
        self.runs.append(run_entry)
        self.artifacts.setdefault(run_entry["id"], []).append(artifact(artifact_id, name))
        self.zips[artifact_id] = data

    @property
    def hosts(self) -> list[str | None]:
        return [host for host, _, _ in self.requests]


class SignIn:
    """The sign-in Git holds, answered where ``git credential fill`` would run: every other
    git command runs as it does. *code* and *answer* are the fill's."""

    def __init__(self) -> None:
        self.code = 0
        self.answer = f"protocol=https\nhost=github.com\nusername={USER}\npassword={TOKEN}\n"
        self.asked: list[str] = []
        self.commands: list[list[str]] = []


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> GitHub:
    """GitHub's API, stood in where urllib builds the reader's opener."""
    stand_in = GitHub()

    def build_opener(*handlers: object) -> GitHub:
        # A redirect is never followed by urllib: the reader judges each hop.
        assert handlers == (_NoRedirect,)
        return stand_in

    monkeypatch.setattr(_ci_lock_run.urllib.request, "build_opener", build_opener)
    return stand_in


@pytest.fixture
def sign_in(monkeypatch: pytest.MonkeyPatch) -> SignIn:
    """The sign-in Git holds for github.com, answered in place of ``git credential fill``."""
    held = SignIn()
    real: Callable[..., subprocess.CompletedProcess[bytes]] = _git_core._run_process_group

    def launch(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        if cmd[1:2] != ["credential"]:
            return real(cmd, **kwargs)
        held.commands.append(cmd)
        env = kwargs["env"]
        # Nothing may ask the analyst: no terminal prompt, Git Credential Manager silent.
        assert env["GIT_TERMINAL_PROMPT"] == "0" and env["GCM_INTERACTIVE"] == "never"
        assert kwargs["timeout"] == API_TIMEOUT_SECONDS
        held.asked.append(kwargs["input"].decode("utf-8"))
        return subprocess.CompletedProcess(cmd, held.code, held.answer.encode("utf-8"), b"")

    monkeypatch.setattr(_git_core, "_run_process_group", launch)
    return held


def on_github(monkeypatch: pytest.MonkeyPatch, url: str = URL) -> None:
    """The project's ``origin`` reads as *url* to the lock's reader, while git itself still
    fetches from and pushes to the bare repository the test made."""
    real = _git_remote.remote_url

    def remote_url(name: str, cwd: Path | None = None) -> str | None:
        return url if name == "origin" else real(name, cwd)

    monkeypatch.setattr(_git_remote, "remote_url", remote_url)
