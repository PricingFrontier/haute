"""Signing in to a remote (specs/git-integration, "Signing in to a remote").

Against a local HTTP server that asks for Basic credentials and serves a bare repository
through ``git http-backend`` once they are given. The credential helper and the askpass
programs are stand-ins that record each run: the helper answers as Git Credential Manager
does, with a credential it holds, with one the analyst signs in for when it may ask
(``GCM_INTERACTIVE`` other than ``never``), or by failing at once.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

import haute._git_core as git_core
import haute._git_sign_in as git_sign_in
from haute._git_core import (
    GitDomainError,
    GitRemoteUnavailableError,
    GitSignInRequiredError,
    remote_failure,
)
from haute._git_sign_in import remote_access, sign_in
from haute.hosted import DATABRICKS_APP_ENV_VARS
from tests._git_helpers import git_run as _git
from tests._git_helpers import init_repo
from tests._project import use_project

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

_USER = "analyst"
_TOKEN = "s3cret-token"
_AUTHORISED = "Basic " + base64.b64encode(f"{_USER}:{_TOKEN}".encode()).decode()


class _GitOverHttp(BaseHTTPRequestHandler):
    """Smart HTTP for the bare repositories under ``server.root``, behind Basic credentials."""

    server: _Server

    def log_message(self, format: str, *args: object) -> None:
        return

    def _serve(self) -> None:
        if self.headers.get("Authorization") != _AUTHORISED:
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="haute-test"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        path, _, query = self.path.partition("?")
        env = {
            **os.environ,
            "GIT_PROJECT_ROOT": str(self.server.root),
            "GIT_HTTP_EXPORT_ALL": "1",
            "PATH_INFO": path,
            "QUERY_STRING": query,
            "REQUEST_METHOD": self.command,
            "CONTENT_TYPE": self.headers.get("Content-Type", ""),
            "CONTENT_LENGTH": str(len(body)),
            "REMOTE_USER": _USER,
            "REMOTE_ADDR": "127.0.0.1",
        }
        if protocol := self.headers.get("Git-Protocol"):
            env["GIT_PROTOCOL"] = protocol
        if encoding := self.headers.get("Content-Encoding"):
            env["HTTP_CONTENT_ENCODING"] = encoding
        out = subprocess.run(
            ["git", "http-backend"], input=body, capture_output=True, env=env, check=False
        ).stdout
        head, separator, payload = out.partition(b"\r\n\r\n")
        if not separator:
            head, _, payload = out.partition(b"\n\n")
        status, headers = 200, []
        for line in head.decode("latin-1").splitlines():
            name, _, value = line.partition(":")
            if name.strip().lower() == "status":
                status = int(value.split()[0])
            elif name.strip():
                headers.append((name.strip(), value.strip()))
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:
        self._serve()

    def do_POST(self) -> None:
        self._serve()


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, root: Path) -> None:
        super().__init__(("127.0.0.1", 0), _GitOverHttp)
        self.root = root


_HELPER = """\
import json, os, sys
from pathlib import Path

# git appends the action after the helper's own arguments.
state, user, token, action = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[-1]
sys.stdin.read()
interactive = os.environ.get("GCM_INTERACTIVE")
with (state / "helper.log").open("a", encoding="utf-8") as log:
    log.write(json.dumps({"action": action, "GCM_INTERACTIVE": interactive}) + "\\n")
held = state / "held"
if action == "get":
    if held.exists() or (interactive != "never" and (state / "signs-in").exists()):
        print("username=%s\\npassword=%s" % (user, token))
    elif interactive == "never":
        sys.stderr.write("fatal: Cannot prompt because user interactivity has been disabled.\\n")
elif action == "store":
    held.write_text("held", encoding="utf-8")
elif action == "erase":
    held.unlink(missing_ok=True)
"""

_ASKPASS = """#!/bin/sh
echo "$1" >> '{log}'
case "$1" in
  Username*) printf '%s' '{user}' ;;
  *) printf '%s' '{token}' ;;
esac
"""


class _Helper:
    """The stand-in credential helper's state: what it holds, whether the analyst would
    finish signing in, and every run's action and ``GCM_INTERACTIVE``."""

    def __init__(self, state: Path) -> None:
        self.state = state

    def holds(self) -> None:
        (self.state / "held").write_text("held", encoding="utf-8")

    def signs_in(self) -> None:
        (self.state / "signs-in").write_text("yes", encoding="utf-8")

    def forget(self) -> None:
        """Hold nothing and forget every run, as before the analyst ever signed in."""
        for name in ("held", "helper.log"):
            (self.state / name).unlink(missing_ok=True)

    @property
    def held(self) -> bool:
        return (self.state / "held").exists()

    def runs(self, action: str = "get") -> list[str | None]:
        log = self.state / "helper.log"
        if not log.exists():
            return []
        entries = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        return [entry["GCM_INTERACTIVE"] for entry in entries if entry["action"] == action]


def _askpass(folder: Path, name: str) -> tuple[Path, Path]:
    """An askpass program that records each prompt in its log and answers it correctly."""
    log = folder / f"{name}.log"
    script = folder / f"{name}.sh"
    script.write_text(
        _ASKPASS.format(log=log.as_posix(), user=_USER, token=_TOKEN),
        encoding="utf-8",
        newline="\n",
    )
    script.chmod(0o755)
    return script, log


@pytest.fixture
def served(tmp_path: Path) -> Iterator[str]:
    """The URL of a repository served over HTTP behind Basic credentials."""
    root = tmp_path / "served"
    root.mkdir()
    source = tmp_path / "source"
    source.mkdir()
    init_repo(source)
    _git(tmp_path, "clone", "--bare", "-q", str(source), str(root / "project.git"))
    server = _Server(root)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/project.git"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, served: str) -> Path:
    """A clone-to-be with ``origin`` at the served repository, git's own settings set aside
    (no Git Credential Manager of the machine's), and no askpass or interaction setting
    inherited from the test run."""
    empty = tmp_path / "empty-gitconfig"
    empty.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in ("GIT_ASKPASS", "SSH_ASKPASS", "GCM_INTERACTIVE", *DATABRICKS_APP_ENV_VARS):
        monkeypatch.delenv(name, raising=False)
    root = tmp_path / "project"
    root.mkdir()
    init_repo(root)
    _git(root, "remote", "add", "origin", served)
    use_project(root)
    return root


@pytest.fixture
def helper(repo: Path, tmp_path: Path) -> _Helper:
    """The stand-in Git Credential Manager as the repository's one credential helper."""
    state = tmp_path / "helper"
    state.mkdir()
    script = state / "helper.py"
    script.write_text(_HELPER, encoding="utf-8")
    python = Path(sys.executable).as_posix()
    command = f"!'{python}' '{script.as_posix()}' '{state.as_posix()}' '{_USER}' '{_TOKEN}'"
    _git(repo, "config", "credential.helper", command)
    return _Helper(state)


class TestPromptFreeRemoteCommands:
    def test_a_remote_that_needs_a_sign_in_fails_at_once_and_runs_no_askpass(
        self, repo: Path, helper: _Helper, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        inherited, inherited_log = _askpass(tmp_path, "inherited-askpass")
        configured, configured_log = _askpass(tmp_path, "configured-askpass")
        ssh, ssh_log = _askpass(tmp_path, "ssh-askpass")
        # Control: git as an editor's terminal runs it would ask the inherited askpass.
        control = subprocess.run(
            ["git", "ls-remote", "origin"],
            cwd=repo,
            capture_output=True,
            env={**os.environ, "GIT_ASKPASS": str(inherited), "GCM_INTERACTIVE": "never"},
            check=False,
        )
        assert control.returncode == 0, control.stderr
        assert inherited_log.exists()
        inherited_log.unlink()
        helper.forget()  # git stored what the askpass answered
        monkeypatch.setenv("GIT_ASKPASS", str(inherited))
        monkeypatch.setenv("SSH_ASKPASS", str(ssh))
        _git(repo, "config", "core.askPass", str(configured))

        started = time.monotonic()
        access = remote_access("origin", cwd=repo)

        assert time.monotonic() - started < git_sign_in._ACCESS_TIMEOUT_SECONDS / 2
        assert access.state == "sign_in"
        assert access.host == "127.0.0.1"
        assert access.message == "Sign in to 127.0.0.1 to reach 'origin', then try again."
        assert not inherited_log.exists()
        assert not configured_log.exists()
        assert not ssh_log.exists()
        assert helper.runs() == ["never"]

    def test_a_token_in_the_remote_s_address_reaches_no_log_and_no_answer(
        self, repo: Path, helper: _Helper, served: str
    ) -> None:
        import structlog.testing

        from haute._git_remote import remote_is_empty

        token = "ghp_FAKE0TOKEN0IN0THE0ADDRESS"
        _git(repo, "remote", "set-url", "origin", served.replace("://", f"://{token}@"))

        with structlog.testing.capture_logs() as logged:
            access = remote_access("origin", cwd=repo)
            with pytest.raises(GitSignInRequiredError) as refused:
                remote_is_empty("origin", cwd=repo)

        said = [str(entry["stderr"]) for entry in logged if "stderr" in entry]
        # Git names the address it could not read a password for, its username included.
        assert any("could not read Password for" in stderr for stderr in said), logged
        assert token not in json.dumps(logged, default=str)
        assert token not in access.model_dump_json()
        assert token not in str(refused.value)
        assert access.state == "sign_in"
        assert access.host == "127.0.0.1"

    def test_git_set_never_to_ask_is_a_sign_in_too(self, repo: Path, helper: _Helper) -> None:
        """``credential.interactive=false`` is Git's own switch. With it Git says only that
        it could not get a password, and names no address."""
        _git(repo, "config", "credential.interactive", "false")

        assert remote_access("origin", cwd=repo).state == "sign_in"
        said = GitRemoteUnavailableError("Could not refresh 'origin'.")
        failure = remote_failure(
            "origin", "fatal: unable to get password from user\n", said, cwd=repo
        )
        assert isinstance(failure, GitSignInRequiredError)

    def test_a_credential_the_helper_holds_answers_every_command(
        self, repo: Path, helper: _Helper
    ) -> None:
        helper.holds()

        assert remote_access("origin", cwd=repo).state == "ready"
        with git_core.fetch_lock():
            assert git_core._fetch_refs("origin", cwd=repo) is None
        assert helper.runs() == ["never", "never"]

    def test_haute_s_own_askpass_still_answers_as_hosted_storage_s_token(
        self, repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from haute._project_storage import configure_git_credentials

        monkeypatch.setenv("HAUTE_GIT_TOKEN", _TOKEN)
        monkeypatch.setenv("HAUTE_GIT_USERNAME", _USER)
        monkeypatch.setenv("GIT_ASKPASS", "")
        monkeypatch.setenv("GIT_TERMINAL_PROMPT", "0")
        assert remote_access("origin", cwd=repo).state == "sign_in"

        configure_git_credentials(tmp_path / "runtime")

        assert remote_access("origin", cwd=repo).state == "ready"
        with git_core.fetch_lock():
            assert git_core._fetch_refs("origin", cwd=repo) is None

    def test_a_remote_nobody_answers_is_unreachable(self, repo: Path) -> None:
        _git(repo, "remote", "set-url", "origin", "http://127.0.0.1:9/project.git")

        access = remote_access("origin", cwd=repo)

        assert access.state == "unreachable"
        assert access.message == (
            "Could not refresh 'origin'. Check your connection or credentials and try again."
        )

    def test_every_strict_remote_action_says_the_sign_in(self, repo: Path, helper: _Helper) -> None:
        from haute._git_remote import prepare_remote_pair, refresh_remotes, remote_is_empty

        with pytest.raises(GitSignInRequiredError, match="Sign in to 127.0.0.1"):
            remote_is_empty("origin", cwd=repo)
        with git_core.fetch_lock():
            failure = git_core._fetch_refs("origin", cwd=repo)
        assert isinstance(failure, GitSignInRequiredError)
        (unreachable,) = refresh_remotes(cwd=repo).unreachable
        assert unreachable.message == "Sign in to 127.0.0.1 to reach 'origin', then try again."
        from haute._git_setup import set_working_branch

        set_working_branch("pricing/dev", repo, create=True, cwd=repo)
        with pytest.raises(GitSignInRequiredError):
            prepare_remote_pair("origin", repo, cwd=repo)


def test_an_ssh_key_refused_is_not_a_sign_in(tmp_path: Path) -> None:
    said = GitRemoteUnavailableError("Could not refresh 'origin'.")
    stderr = (
        "git@example.com: Permission denied (publickey).\n"
        "fatal: Could not read from remote repository.\n"
    )
    assert remote_failure("origin", stderr, said, cwd=tmp_path) is said


class TestSignIn:
    def test_sign_in_lets_the_helper_ask_and_later_commands_find_the_credential(
        self, repo: Path, helper: _Helper
    ) -> None:
        helper.signs_in()

        access = sign_in("origin", cwd=repo)

        assert access.state == "ready"
        assert access.host == "127.0.0.1"
        assert helper.runs() == [None]
        assert helper.held
        assert remote_access("origin", cwd=repo).state == "ready"
        assert helper.runs() == [None, "never"]

    def test_a_sign_in_that_does_not_finish_says_how_else_to_sign_in(
        self, repo: Path, helper: _Helper
    ) -> None:
        access = sign_in("origin", cwd=repo)

        assert access.state == "sign_in"
        assert access.message == (
            "Signing in to 127.0.0.1 did not finish. If no sign-in window opened, sign in "
            "once from a terminal in the project folder: git ls-remote origin"
        )
        assert not helper.held

    def test_a_second_sign_in_is_refused_while_one_runs(self, repo: Path, helper: _Helper) -> None:
        with git_sign_in._signing_in, pytest.raises(GitDomainError, match="already signing in"):
            sign_in("origin", cwd=repo)
        assert helper.runs() == []

    def test_hosted_haute_refuses_to_sign_in(
        self, repo: Path, helper: _Helper, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for name in DATABRICKS_APP_ENV_VARS:
            value = "https://example.cloud.databricks.com" if "URL" in name else "x"
            monkeypatch.setenv(name, value)

        with pytest.raises(GitDomainError, match="deployment's token"):
            sign_in("origin", cwd=repo)
        assert helper.runs() == []


class TestRoutes:
    def test_the_panel_checks_access_and_signs_in(
        self, repo: Path, helper: _Helper, client: TestClient
    ) -> None:
        checked = client.get("/api/git/remote-access", params={"remote": "origin"})
        assert checked.status_code == 200, checked.text
        assert checked.json() == {
            "remote": "origin",
            "host": "127.0.0.1",
            "state": "sign_in",
            "message": "Sign in to 127.0.0.1 to reach 'origin', then try again.",
        }
        helper.signs_in()

        signed = client.post("/api/git/sign-in", json={"remote": "origin"})

        assert signed.status_code == 200, signed.text
        assert signed.json()["state"] == "ready"

    def test_a_push_that_needs_a_sign_in_answers_sign_in_required(
        self, repo: Path, helper: _Helper, client: TestClient
    ) -> None:
        from haute._git_setup import set_working_branch

        set_working_branch("pricing/dev", repo, create=True, cwd=repo)

        pushed = client.post("/api/git/push", json={"remote": "origin"})

        assert pushed.status_code == 400, pushed.text
        detail = pushed.json()["detail"]
        assert detail["error_code"] == "sign_in_required"
        assert detail["host"] == "127.0.0.1"
        assert detail["remote"] == "origin"
        assert helper.runs() == ["never"]

    def test_an_unknown_remote_is_refused(self, repo: Path, client: TestClient) -> None:
        checked = client.get("/api/git/remote-access", params={"remote": "upstream"})
        assert checked.status_code == 400
        assert "No remote named 'upstream'" in checked.text
