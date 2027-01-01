"""Ctrl+C while a sign-in waits for somebody (specs/server-api, "Stopping during a sign-in").

Haute went on running at a terminal that did not answer, even after a second Ctrl+C: uvicorn
waits for the open request, and Python for its thread, and both waited for the sign-in.
"""

from __future__ import annotations

import asyncio
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from haute import _sign_in_waits
from haute._quote_store import _providers
from haute._sign_in_waits import SignInStoppedError, wait_for_sign_in
from tests._project import project_app, use_project

# The editor's server, told to stop once a sign-in waits. Only the library's page is stood in
# for: it waits as the library does, in a socket's ``select`` no signal to another thread ends.
_SERVER = """
import select, signal, socket, sys, threading, time, urllib.request
import azure.identity
import uvicorn

waiting = threading.Event()

class NobodyFinishes:
    def __init__(self, **options): pass
    def authenticate(self, **options):
        listening = socket.create_server(("127.0.0.1", 0))
        waiting.set()
        select.select([listening], [], [], 300)
    def get_token(self, *scopes): self.authenticate()

azure.identity.InteractiveBrowserCredential = NobodyFinishes

from haute import _azure_devops_sign_in
from haute._project_context import ProjectContext
from haute._quote_store import SignIn
from haute.server import create_app
from pathlib import Path

SIGN_INS = {
    "pipelines": lambda: _azure_devops_sign_in.sign_in("acme", None, lambda token: None),
    "database": lambda: SignIn("entra").credential().get_token("scope"),
}

if __name__ == "__main__":
    app = create_app(ProjectContext.at(Path(sys.argv[1])))
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))

    def sign_in():
        SIGN_INS[sys.argv[2]]()

    # A plain route of its own: the two sign-ins' own need a remote and a database.
    app.router.add_route("/sign-in", lambda request: sign_in())
    app.router.routes.insert(0, app.router.routes.pop())

    def press():
        while not server.started: time.sleep(0.05)
        def ask():
            try: urllib.request.urlopen(f"http://127.0.0.1:{port}/sign-in", timeout=300)
            except OSError: pass
        threading.Thread(target=ask, daemon=True).start()
        assert waiting.wait(60)
        print("stopping", flush=True)
        signal.raise_signal(signal.SIGINT)

    threading.Thread(target=press, daemon=True).start()
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    print("stopped", flush=True)
"""


@pytest.fixture(autouse=True)
def _not_stopping(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_sign_in_waits, "_stopping", False)


@pytest.mark.parametrize("which", ["pipelines", "database"])
def test_one_ctrl_c_ends_the_server_while_a_sign_in_waits(tmp_path: Path, which: str) -> None:
    script = tmp_path / "serve_it.py"
    script.write_text(_SERVER, encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    server = subprocess.Popen(
        [sys.executable, str(script), str(project), which],
        cwd=project,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
    )
    lines: list[str] = []
    told = threading.Event()

    def read() -> None:
        assert server.stdout is not None
        for line in server.stdout:
            lines.append(line)
            if line.strip() == "stopping":
                told.set()

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    try:
        assert told.wait(90), "".join(lines)
        # The sign-in waits five minutes; stopping the background jobs may take ten seconds.
        server.wait(timeout=30)
        reader.join(timeout=10)
    finally:
        server.kill()
        server.wait()
    assert lines[-1].strip() == "stopped", "".join(lines)


def told_to_stop_while_serving(app: Any) -> list[int]:
    """What the handler before *app*'s was told when the signal came while it served."""
    told: list[int] = []
    before = signal.signal(signal.SIGINT, lambda number, _frame: told.append(number))
    ours = signal.getsignal(signal.SIGINT)
    try:

        async def serve() -> None:
            async with app.router.lifespan_context(app):
                assert not _sign_in_waits.server_stopping()
                signal.raise_signal(signal.SIGINT)
                assert _sign_in_waits.server_stopping()

        asyncio.run(serve())
        assert signal.getsignal(signal.SIGINT) is ours  # Each handler is put back.
    finally:
        signal.signal(signal.SIGINT, before)
    return told


def test_the_editor_hears_it_is_stopping_and_so_does_what_heard_before(tmp_path: Path) -> None:
    use_project(tmp_path)
    assert told_to_stop_while_serving(project_app()) == [signal.SIGINT]


def test_a_wait_answers_what_the_sign_in_did() -> None:
    assert wait_for_sign_in(lambda: "token") == "token"

    def refused() -> None:
        raise TimeoutError("nobody came")

    with pytest.raises(TimeoutError, match="nobody came"):
        wait_for_sign_in(refused)


def _stops_while(ask: Callable[[], object], monkeypatch: pytest.MonkeyPatch) -> float:
    """How long *ask* went on once the server was told to stop, half a second in."""
    told: list[float] = []

    def stop() -> None:
        told.append(time.monotonic())
        monkeypatch.setattr(_sign_in_waits, "_stopping", True)

    timer = threading.Timer(0.5, stop)
    timer.start()
    ask()
    timer.join()
    return time.monotonic() - told[0]


def test_a_database_sign_in_it_ends_is_one_the_database_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """In the sign-in library's own error, which the quote store already says in words."""
    from azure.core.exceptions import ClientAuthenticationError

    left = threading.Event()

    class NobodyFinishes:
        def get_token(self, *_scopes: str) -> None:
            left.wait(120)

    import azure.identity

    monkeypatch.setattr(azure.identity, "InteractiveBrowserCredential", NobodyFinishes)
    _providers._analyst_credential.cache_clear()

    def ask() -> None:
        with pytest.raises(ClientAuthenticationError, match="Haute is stopping"):
            _providers.SignIn("entra").credential().get_token("scope")

    try:
        assert _stops_while(ask, monkeypatch) < 10
    finally:
        left.set()
        _providers._analyst_credential.cache_clear()


def test_a_wait_ended_says_why(monkeypatch: pytest.MonkeyPatch) -> None:
    left = threading.Event()

    def ask() -> None:
        with pytest.raises(SignInStoppedError) as ended:
            wait_for_sign_in(lambda: left.wait(120))
        assert str(ended.value) == ("Haute is stopping, so it no longer waits for the sign-in.")

    try:
        assert _stops_while(ask, monkeypatch) < 10
    finally:
        left.set()
