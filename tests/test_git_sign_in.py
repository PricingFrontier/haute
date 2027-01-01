"""Signing in to a remote (specs/git-integration, "Signing in to a remote").

Against a local HTTP server that asks for Basic credentials and serves a bare repository
through ``git http-backend`` once they are given. It can also let anyone read and ask only
for a push, or answer a push 403, as hosts do. The credential helper and the askpass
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
import haute._sign_in_waits as sign_in_waits
from haute._git_core import (
    GitDomainError,
    GitError,
    GitRemoteUnavailableError,
    GitSignInRequiredError,
    push_forbidden,
    remote_failure,
)
from haute._git_sign_in import remote_access, sign_in
from haute.hosted import DATABRICKS_APP_ENV_VARS
from tests._git_helpers import git_run as _git
from tests._git_helpers import init_repo, install_hook
from tests._project import use_project

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

_USER = "analyst"
_TOKEN = "s3cret-token"
_AUTHORISED = "Basic " + base64.b64encode(f"{_USER}:{_TOKEN}".encode()).decode()


class _GitOverHttp(BaseHTTPRequestHandler):
    """Smart HTTP for the bare repositories under ``server.root``, behind Basic credentials:
    for everything, or with ``server.anyone_reads`` for a push alone, which
    ``server.refuses_pushes`` answers 403 whoever asks."""

    server: _Server

    def log_message(self, format: str, *args: object) -> None:
        return

    def _refuse(self, status: int) -> None:
        self.send_response(status)
        if status == 401:
            self.send_header("WWW-Authenticate", 'Basic realm="haute-test"')
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _serve(self) -> None:
        self.server.seen.append(f"{self.command} {self.path}")
        pushing = "git-receive-pack" in self.path
        signed_in = self.headers.get("Authorization") == _AUTHORISED
        if not signed_in and (pushing or not self.server.anyone_reads):
            return self._refuse(401)
        if pushing and self.server.refuses_pushes:
            return self._refuse(403)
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
        self.anyone_reads = False
        self.refuses_pushes = False
        self.seen: list[str] = []


_HELPER = """\
import json, os, sys, time
from pathlib import Path

# git appends the action after the helper's own arguments.
state, user, token, action = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[-1]
sys.stdin.read()
interactive = os.environ.get("GCM_INTERACTIVE")
parent = os.environ.get("GCM_MODAL_PARENTHWND")
with (state / "helper.log").open("a", encoding="utf-8") as log:
    ran = {"action": action, "GCM_INTERACTIVE": interactive, "GCM_MODAL_PARENTHWND": parent}
    log.write(json.dumps(ran) + "\\n")
held = state / "held"
if action == "get" and (state / "stalls").exists():
    time.sleep(120)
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
    finish signing in, and every run's action, ``GCM_INTERACTIVE`` and the window it was
    given as its own window's parent (``GCM_MODAL_PARENTHWND``)."""

    def __init__(self, state: Path) -> None:
        self.state = state

    def holds(self) -> None:
        (self.state / "held").write_text("held", encoding="utf-8")

    def signs_in(self) -> None:
        (self.state / "signs-in").write_text("yes", encoding="utf-8")

    def stalls(self) -> None:
        """Wait on a sign-in nobody finishes, as a window left open does."""
        (self.state / "stalls").write_text("yes", encoding="utf-8")

    def forget(self) -> None:
        """Hold nothing and forget every run, as before the analyst ever signed in."""
        for name in ("held", "helper.log"):
            (self.state / name).unlink(missing_ok=True)

    @property
    def held(self) -> bool:
        return (self.state / "held").exists()

    def runs(self, action: str = "get") -> list[str | None]:
        return self._said("GCM_INTERACTIVE", action)

    def parents(self, action: str = "get") -> list[str | None]:
        return self._said("GCM_MODAL_PARENTHWND", action)

    def _said(self, name: str, action: str) -> list[str | None]:
        log = self.state / "helper.log"
        if not log.exists():
            return []
        entries = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        return [entry[name] for entry in entries if entry["action"] == action]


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
def server(tmp_path: Path) -> Iterator[_Server]:
    """The HTTP server, with a repository that holds a commit (``project.git``) and one
    that holds nothing (``empty.git``)."""
    root = tmp_path / "served"
    root.mkdir()
    source = tmp_path / "source"
    source.mkdir()
    init_repo(source)
    _git(tmp_path, "clone", "--bare", "-q", str(source), str(root / "project.git"))
    _git(tmp_path, "init", "--bare", "-q", str(root / "empty.git"))
    server = _Server(root)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def served(server: _Server) -> str:
    """The URL of a repository served over HTTP behind Basic credentials."""
    return f"http://127.0.0.1:{server.server_address[1]}/project.git"


@pytest.fixture
def offered_branch_held(server: _Server, tmp_path: Path) -> None:
    """The served repository holds a branch of the name the check's dry run offers, at a
    commit no clone has, so git refuses to send the offered ref.

    A branch at the repository's first commit would not do: two repositories made in the
    same second hold the same first commit, and the offered ref is then up to date."""
    source = tmp_path / "source"
    (tmp_path / "source" / "only-on-the-remote.txt").write_text("held\n", encoding="utf-8")
    _git(source, "add", "only-on-the-remote.txt")
    _git(source, "commit", "-q", "-m", "Only on the remote")
    held = str(server.root / "project.git")
    _git(source, "push", "-q", held, "HEAD:refs/heads/haute-sign-in-check")


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, served: str) -> Path:
    """A clone-to-be with ``origin`` at the served repository, git's own settings set aside
    (no Git Credential Manager of the machine's), and no askpass, interaction setting or
    parent window inherited from the test run."""
    empty = tmp_path / "empty-gitconfig"
    empty.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    inherited = ("GIT_ASKPASS", "SSH_ASKPASS", "GCM_INTERACTIVE", "GCM_MODAL_PARENTHWND")
    for name in (*inherited, *DATABRICKS_APP_ENV_VARS):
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
        # The check's read and its dry run of a push, then the fetch.
        assert helper.runs() == ["never", "never", "never"]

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

    def test_a_check_out_of_time_runs_nothing_more_and_is_unreachable(
        self, repo: Path, helper: _Helper, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(git_sign_in, "_ACCESS_TIMEOUT_SECONDS", 0.0)

        access = remote_access("origin", cwd=repo)

        assert access.state == "unreachable"
        assert access.message == (
            "Could not refresh 'origin'. Check your connection or credentials and try again."
        )
        assert helper.runs() == []

    def test_git_that_cannot_be_started_is_unreachable(
        self, repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def cannot_start(*args: object, **kwargs: object) -> None:
            raise OSError("git is not there")

        monkeypatch.setattr(git_sign_in, "_run_git_process", cannot_start)

        assert remote_access("origin", cwd=repo).state == "unreachable"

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


class TestEveryRemoteCommandIsPromptFreeAndBounded:
    """``_git_argv``, which builds every git command, refuses one that talks to a remote
    without the remote environment and a deadline."""

    @pytest.mark.parametrize("subcommand", sorted(git_core._REMOTE_SUBCOMMANDS))
    def test_no_runner_starts_one_outside_the_remote_environment(
        self, repo: Path, subcommand: str
    ) -> None:
        refusal = f"git {subcommand} talks to a remote"
        unbounded = (
            git_core._run_git,
            git_core._run_git_ok,
            git_core._run_git_rc,
            git_core._run_git_capture,
            git_core._rewrite_tree,
        )
        for run in unbounded:
            with pytest.raises(GitError, match=refusal):
                run(subcommand, "origin", cwd=repo)
        # An environment that only looks the part, as hosted mode's own does.
        alike = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": ""}
        alike["GCM_INTERACTIVE"] = "never"
        with pytest.raises(GitError, match=refusal):
            git_core._run_git_process(subcommand, "origin", cwd=repo, env=alike, timeout=5)
        with pytest.raises(GitError, match=refusal):
            git_core._run_git_process(subcommand, "origin", cwd=repo, env=git_core._remote_env())

    def test_the_remote_environment_and_a_deadline_let_one_run(
        self, repo: Path, helper: _Helper
    ) -> None:
        helper.holds()

        listed = git_core._run_git_process(
            "ls-remote", "origin", cwd=repo, env=git_core._remote_env(repo), timeout=30
        )

        assert listed.returncode == 0, listed.stderr
        assert "refs/heads/main" in listed.stdout

    def test_a_ci_command_keeps_the_askpass_its_runner_set(
        self, repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``haute impact`` reads origin's release tags in a CI job, where the runner's
        askpass is how the job's credential reaches Git. The editor's commands run none."""
        from haute.cli._impact import _production_released

        runner_s, asked = _askpass(tmp_path, "runner-askpass")
        monkeypatch.setenv("GIT_ASKPASS", str(runner_s))

        assert _production_released(repo) is False

        assert asked.exists()
        asked.unlink()
        assert remote_access("origin", cwd=repo).state == "sign_in"
        assert not asked.exists()


class TestTheCheckAsksThePushService:
    """A host may guard its push service apart from its reads, and at another address."""

    def test_a_repository_anyone_may_read_needs_a_sign_in_to_push(
        self, repo: Path, helper: _Helper, server: _Server
    ) -> None:
        server.anyone_reads = True

        access = remote_access("origin", cwd=repo)

        assert access.state == "sign_in"
        assert access.host == "127.0.0.1"
        # The read asked for no credential: the dry run of a push did.
        assert helper.runs() == ["never"]

    def test_sign_in_signs_in_for_the_push_and_the_push_then_lands(
        self, repo: Path, helper: _Helper, server: _Server, served: str, client: TestClient
    ) -> None:
        from haute._git_setup import set_working_branch

        server.anyone_reads = True
        _git(repo, "remote", "set-url", "origin", served.replace("project.git", "empty.git"))
        set_working_branch("pricing/dev", repo, create=True, cwd=repo)
        refused = client.post("/api/git/push", json={"remote": "origin"})
        assert refused.status_code == 400, refused.text
        assert refused.json()["detail"]["error_code"] == "sign_in_required"
        helper.signs_in()

        signed = client.post("/api/git/sign-in", json={"remote": "origin"})

        assert signed.json()["state"] == "ready"
        assert helper.held
        pushed = client.post("/api/git/push", json={"remote": "origin"})
        assert pushed.status_code == 200, pushed.text
        assert "refs/heads/pricing/dev" in _git(server.root / "empty.git", "for-each-ref")

    def test_a_sign_in_the_push_needs_names_the_command_that_asks_for_it(
        self, repo: Path, helper: _Helper, server: _Server
    ) -> None:
        server.anyone_reads = True

        access = sign_in("origin", cwd=repo)

        assert access.state == "sign_in"
        assert access.message == (
            "Signing in to 127.0.0.1 did not finish. If no sign-in window opened, sign in "
            "once from a terminal in the project folder: git push --dry-run origin HEAD"
        )

    def test_a_push_address_of_its_own_is_the_one_signed_in_to(
        self, repo: Path, helper: _Helper, server: _Server, served: str
    ) -> None:
        """``remote.<name>.pushurl``: the read goes to a folder, a push to the server."""
        _git(repo, "remote", "set-url", "origin", str(server.root / "project.git"))
        _git(repo, "remote", "set-url", "--push", "origin", served)

        access = remote_access("origin", cwd=repo)

        assert access.state == "sign_in"
        assert access.host == "127.0.0.1"
        assert access.message == "Sign in to 127.0.0.1 to reach 'origin', then try again."
        helper.signs_in()
        assert sign_in("origin", cwd=repo).state == "ready"
        assert helper.held
        assert remote_access("origin", cwd=repo).state == "ready"

    def test_a_push_address_nobody_answers_is_unreachable_and_no_sign_in_made(
        self, repo: Path, helper: _Helper, server: _Server
    ) -> None:
        """The read answers, from a folder, and the push address does not: a connection
        refused there is no credential asked for, and no sign-in made."""
        _git(repo, "remote", "set-url", "origin", str(server.root / "project.git"))
        _git(repo, "remote", "set-url", "--push", "origin", "http://127.0.0.1:9/absent.git")
        said = "Could not reach 'origin' for a push. Check your connection or credentials and"

        checked = remote_access("origin", cwd=repo)

        assert checked.state == "unreachable"
        assert checked.message == f"{said} try again."
        helper.signs_in()
        assert sign_in("origin", cwd=repo) == checked
        assert not helper.held
        assert helper.runs() == []

    @pytest.mark.usefixtures("offered_branch_held")
    def test_a_branch_of_the_offered_name_on_the_remote_is_still_an_answer(
        self, repo: Path, helper: _Helper
    ) -> None:
        """Git refuses to send the offered ref once it has compared it with what the push
        service advertised: the service answered, which is all the dry run asks."""
        helper.holds()
        offered = subprocess.run(
            ["git", "push", "--dry-run", "origin", "HEAD:refs/heads/haute-sign-in-check"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        # Git ran to the end: its status for refs it did not send, and no fatal error.
        assert offered.returncode == 1, offered.stderr
        assert "[rejected]" in offered.stderr

        assert remote_access("origin", cwd=repo).state == "ready"

    @pytest.mark.usefixtures("offered_branch_held")
    def test_a_rejection_at_one_push_address_hides_no_other_that_does_not_answer(
        self, repo: Path, helper: _Helper, served: str
    ) -> None:
        """Two push addresses: the first refuses the offered ref, the second refuses the
        connection. Git says both and ends with a fatal error's status."""
        helper.holds()
        _git(repo, "remote", "set-url", "--push", "origin", served)
        absent = "http://127.0.0.1:9/absent.git"
        _git(repo, "remote", "set-url", "--add", "--push", "origin", absent)
        offered = subprocess.run(
            ["git", "push", "--dry-run", "origin", "HEAD:refs/heads/haute-sign-in-check"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        assert offered.returncode == 128, offered.stderr
        assert "[rejected]" in offered.stderr
        assert "fatal: unable to access" in offered.stderr

        checked = remote_access("origin", cwd=repo)

        assert checked.state == "unreachable"
        assert checked.message is not None
        assert checked.message.startswith("Could not reach 'origin' for a push.")
        assert sign_in("origin", cwd=repo) == checked

    def test_the_check_sends_nothing_and_runs_no_hook(
        self, repo: Path, helper: _Helper, server: _Server, tmp_path: Path
    ) -> None:
        helper.holds()
        ran = tmp_path / "pre-push-ran"
        install_hook(repo, "pre-push", f"#!/bin/sh\ntouch '{ran.as_posix()}'\n")
        # Control: git's own dry run of a push runs the project's hook.
        _git(repo, "push", "--dry-run", "origin", "HEAD:refs/heads/control")
        assert ran.exists()
        ran.unlink()
        server.seen.clear()

        assert remote_access("origin", cwd=repo).state == "ready"

        assert not ran.exists()
        assert any("service=git-receive-pack" in request for request in server.seen)
        sent = [seen for seen in server.seen if seen.startswith("POST") and "receive" in seen]
        assert sent == []
        assert _git(server.root / "project.git", "for-each-ref", "refs/heads/haute-*") == ""

    def test_a_clone_with_no_commit_is_checked_by_its_read_alone(
        self, repo: Path, server: _Server, served: str, tmp_path: Path
    ) -> None:
        server.anyone_reads = True
        unborn = tmp_path / "unborn"
        unborn.mkdir()
        _git(unborn, "init", "-q")
        _git(unborn, "remote", "add", "origin", served)

        assert remote_access("origin", cwd=unborn).state == "ready"

        assert not any("receive-pack" in request for request in server.seen)

    def test_a_host_that_refuses_permission_to_push_is_said_and_is_no_sign_in(
        self, repo: Path, helper: _Helper, server: _Server, served: str, client: TestClient
    ) -> None:
        from haute._git_setup import set_working_branch

        helper.holds()
        server.refuses_pushes = True
        _git(repo, "remote", "set-url", "origin", served.replace("project.git", "empty.git"))
        refusal = "127.0.0.1 refused permission to push to 'origin' (HTTP 403)"

        checked = remote_access("origin", cwd=repo)

        assert checked.state == "ready"
        assert checked.message == f"{refusal}, so a Push will be refused."
        assert sign_in("origin", cwd=repo) == checked
        # Git keeps the credential a 403 answered, so signing in again would change nothing.
        assert helper.held
        set_working_branch("pricing/dev", repo, create=True, cwd=repo)
        pushed = client.post("/api/git/push", json={"remote": "origin"})
        assert pushed.status_code == 400, pushed.text
        detail = pushed.json()["detail"]
        assert detail.startswith(
            f"{refusal}, so nothing was published and your work is unchanged. Git's own "
            "message is recorded under incident "
        )
        assert _git(server.root / "empty.git", "for-each-ref") == ""


def test_a_403_names_the_remote_when_its_push_address_names_no_host(tmp_path: Path) -> None:
    init_repo(tmp_path)
    _git(tmp_path, "remote", "add", "origin", str(tmp_path / "elsewhere.git"))
    forbidden = "fatal: unable to access 'x': The requested URL returned error: 403\n"
    unresolved = "fatal: unable to access 'x': Could not resolve host: x\n"

    assert push_forbidden("origin", forbidden, cwd=tmp_path) == (
        "'origin' refused permission to push to it (HTTP 403)"
    )
    assert push_forbidden("origin", unresolved, cwd=tmp_path) is None


def test_an_ssh_key_refused_is_not_a_sign_in(tmp_path: Path) -> None:
    said = GitRemoteUnavailableError("Could not refresh 'origin'.")
    stderr = (
        "git@example.com: Permission denied (publickey).\n"
        "fatal: Could not read from remote repository.\n"
    )
    assert remote_failure("origin", stderr, said, cwd=tmp_path) is said


def test_the_window_at_the_front_is_named_on_windows_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    front = git_core._front_window()
    if sys.platform != "win32":
        assert front is None
        return
    import ctypes
    from types import SimpleNamespace

    # Windows' own answer, which a test run may find with no window at the front.
    assert front is None or ctypes.windll.user32.IsWindow(front)
    # Windows answers a null handle, which ctypes reads as None, when none is at the front.
    at_the_front: list[int | None] = [None]
    asked = SimpleNamespace(GetForegroundWindow=lambda: at_the_front[0])
    monkeypatch.setattr(git_core, "_user32", asked)
    assert git_core._front_window() is None
    at_the_front[0] = 133978
    assert git_core._front_window() == 133978


class TestSignIn:
    def test_sign_in_lets_the_helper_ask_and_later_commands_find_the_credential(
        self, repo: Path, helper: _Helper
    ) -> None:
        helper.signs_in()

        access = sign_in("origin", cwd=repo)

        assert access.state == "ready"
        assert access.host == "127.0.0.1"
        assert access.message is None
        assert helper.runs() == [None, None]
        assert helper.held
        assert remote_access("origin", cwd=repo).state == "ready"
        assert helper.runs() == [None, None, "never", "never"]

    def test_sign_in_opens_the_helper_s_window_over_the_window_at_the_front(
        self, repo: Path, helper: _Helper, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Git Credential Manager makes ``GCM_MODAL_PARENTHWND`` its sign-in window's owner.
        Given none, it takes the console of the terminal Haute was started from, which an
        editor's terminal hides: the window then opens behind the browser with no taskbar
        button (30 November 2026)."""
        monkeypatch.setattr(git_core, "_front_window", lambda: 133978)

        assert remote_access("origin", cwd=repo).state == "sign_in"
        # The check can open no window, so it names no parent for one.
        assert helper.parents() == [None]
        helper.forget()
        helper.signs_in()

        assert sign_in("origin", cwd=repo).state == "ready"
        assert helper.parents() == ["133978", "133978"]

    def test_with_no_window_at_the_front_sign_in_names_no_parent(
        self, repo: Path, helper: _Helper, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A machine that is not Windows, or a session with no desktop: the helper keeps
        the parent the process inherited, if the program that started Haute named one."""
        monkeypatch.setattr(git_core, "_front_window", lambda: None)
        helper.signs_in()

        assert sign_in("origin", cwd=repo).state == "ready"
        assert helper.parents() == [None, None]
        helper.forget()
        monkeypatch.setenv("GCM_MODAL_PARENTHWND", "4242")
        assert sign_in("origin", cwd=repo).state == "ready"
        assert helper.parents() == ["4242", "4242"]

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

    def test_a_sign_in_nobody_finishes_stops_at_its_deadline(
        self, repo: Path, helper: _Helper, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        helper.stalls()
        monkeypatch.setattr(git_sign_in, "_SIGN_IN_TIMEOUT_SECONDS", 3.0)

        started = time.monotonic()
        access = sign_in("origin", cwd=repo)

        # The helper would have waited two minutes: its whole process tree was ended.
        assert time.monotonic() - started < 60
        assert access.state == "sign_in"
        assert access.message is not None
        assert access.message.startswith("Signing in to 127.0.0.1 took longer than ")
        assert access.message.endswith("so Haute stopped waiting. Press Sign in to try again.")
        assert not helper.held
        # The next sign-in is free to run.
        assert git_sign_in._signing_in.acquire(blocking=False)
        git_sign_in._signing_in.release()

    def test_a_sign_in_nobody_finishes_stops_as_the_server_does(
        self, repo: Path, helper: _Helper, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Left alone it would hold the server for five minutes, and git and the helper's
        window would outlive a Haute that only stopped waiting for them."""
        helper.stalls()
        told: list[float] = []

        def stop_once_it_waits() -> None:
            deadline = time.monotonic() + 60
            while not helper.runs() and time.monotonic() < deadline:
                time.sleep(0.05)
            told.append(time.monotonic())
            monkeypatch.setattr(sign_in_waits, "_stopping", True)

        monkeypatch.setattr(sign_in_waits, "_stopping", False)
        stopper = threading.Thread(target=stop_once_it_waits)
        stopper.start()
        with pytest.raises(GitDomainError, match="Haute is stopping"):
            sign_in("origin", cwd=repo)

        # The helper would have waited two minutes: its whole process tree was ended.
        assert time.monotonic() - told[0] < 10
        stopper.join()
        assert git_sign_in._signing_in.acquire(blocking=False)
        git_sign_in._signing_in.release()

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
