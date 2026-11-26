"""The fetch lock and tracking snapshots (specs/git-integration "One picture of a remote",
low-level "The fetch lock and tracking snapshots"): no action reads half a fetch, a failed
fetch moves no tracking ref, and no action waits on the network while it holds the
repository lock, so a save is never kept behind a slow remote."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from haute._git import (
    commit_milestone,
    commit_save,
    prepare_open_remote_branch,
    push_working_pair,
    refresh_remotes,
    set_working_branch,
)
from haute._git_core import fetch_lock, publishing
from haute._git_lock import repository_mutation
from tests._git_helpers import git_run, init_repo
from tests._project import use_project

BRANCH = "alice-rates"
LEDGER = f"{BRANCH}-save"
# Long enough for a save that is not waiting to answer on a loaded runner; a save that is
# waiting never answers while the test holds the fetch lock.
ANSWER_WITHIN_SECONDS = 30.0


def _save(repo: Path, branch: str, text: str) -> str:
    (repo / "rates.csv").write_text(text, encoding="utf-8")
    sha = commit_save(["rates.csv"], branch, cwd=repo)
    assert sha is not None
    return sha


@pytest.fixture
def team(tmp_path: Path) -> tuple[Path, Path, Path]:
    bare = tmp_path / "origin.git"
    git_run(tmp_path, "init", "--bare", "-b", "main", str(bare))
    alice = tmp_path / "alice"
    alice.mkdir()
    init_repo(alice, user="Alice")
    git_run(alice, "remote", "add", "origin", str(bare))
    git_run(alice, "push", "origin", "main")
    set_working_branch(BRANCH, alice, create=True, cwd=alice)
    _save(alice, BRANCH, "band,rate\nA,1.0\n")
    commit_milestone("First rates", alice, cwd=alice)
    push_working_pair("origin", alice, cwd=alice)
    bob = tmp_path / "bob"
    git_run(tmp_path, "clone", str(bare), str(bob))
    git_run(bob, "config", "user.name", "Bob")
    git_run(bob, "config", "user.email", "bob@example.com")
    return bare, alice, bob


def _tracking(repo: Path, branch: str) -> str:
    return git_run(repo, "rev-parse", f"refs/remotes/origin/{branch}")


class TestTheLockOrder:
    def test_the_fetch_lock_is_refused_under_the_repository_lock(self, tmp_path: Path) -> None:
        with repository_mutation(tmp_path), pytest.raises(RuntimeError, match="never under it"):
            with fetch_lock():
                pass

    def test_push_alone_may_take_it_under_the_repository_lock(self, tmp_path: Path) -> None:
        with repository_mutation(tmp_path), publishing(), fetch_lock():
            pass
        with repository_mutation(tmp_path), pytest.raises(RuntimeError):
            with fetch_lock():
                pass


@contextmanager
def _held_fetch() -> Iterator[threading.Event]:
    """Hold the fetch lock from another thread, as a fetch waiting on the network does,
    until the event is set."""
    release, held = threading.Event(), threading.Event()

    def hold() -> None:
        with fetch_lock():
            held.set()
            release.wait(timeout=120)

    holder = threading.Thread(target=hold)
    holder.start()
    assert held.wait(timeout=30)
    try:
        yield release
    finally:
        release.set()
        holder.join(timeout=30)


def _in_thread(fn: Callable[[], object]) -> tuple[threading.Thread, dict[str, object]]:
    out: dict[str, object] = {}

    def run() -> None:
        try:
            out["value"] = fn()
        except BaseException as exc:  # handed back to the test
            out["error"] = exc

    thread = threading.Thread(target=run)
    thread.start()
    return thread, out


class TestOnePicture:
    def test_a_snapshot_waits_for_a_fetch_and_reads_both_legs_after_it(
        self, team: tuple[Path, Path, Path]
    ) -> None:
        _bare, alice, bob = team
        new_ledger = _save(alice, BRANCH, "band,rate\nA,2.0\n")
        new_working = commit_milestone("Second", alice, cwd=alice).sha
        git_run(bob, "fetch", str(alice), "+refs/heads/*:refs/remotes/alice-objects/*")
        with _held_fetch():
            # The "fetch" has moved the branch and not yet its ledger.
            git_run(bob, "update-ref", f"refs/remotes/origin/{BRANCH}", new_working)
            reader, out = _in_thread(lambda: prepare_open_remote_branch(BRANCH, "origin", cwd=bob))
            reader.join(timeout=2)
            assert reader.is_alive()  # waiting for the fetch, not reading half of it
            git_run(bob, "update-ref", f"refs/remotes/origin/{LEDGER}", new_ledger)
        reader.join(timeout=30)
        assert "error" not in out
        snapshot = out["value"]
        assert snapshot.tips == {BRANCH: new_working, LEDGER: new_ledger}  # type: ignore[attr-defined]

    def test_a_failed_fetch_moves_no_tracking_ref(self, team: tuple[Path, Path, Path]) -> None:
        _bare, alice, bob = team
        before = _tracking(bob, BRANCH), _tracking(bob, LEDGER)
        _save(alice, BRANCH, "band,rate\nA,2.0\n")
        commit_milestone("Second", alice, cwd=alice)
        _save(alice, BRANCH, "band,rate\nA,2.1\n")
        push_working_pair("origin", alice, cwd=alice)
        # Git cannot take the ledger's tracking ref: the fetch fails part-way.
        lock = bob / ".git" / "refs" / "remotes" / "origin" / f"{LEDGER}.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text("", encoding="utf-8")
        refreshed = refresh_remotes(cwd=bob)
        assert [u.remote for u in refreshed.unreachable] == ["origin"]
        assert (_tracking(bob, BRANCH), _tracking(bob, LEDGER)) == before
        lock.unlink()
        snapshot = prepare_open_remote_branch(BRANCH, "origin", cwd=bob)
        assert (snapshot.working_tip, snapshot.ledger_tip) == before


class TestNoSaveWaitsForTheNetwork:
    def test_a_save_answers_while_an_open_waits_for_a_refresh(
        self, team: tuple[Path, Path, Path]
    ) -> None:
        _bare, _alice, bob = team
        set_working_branch("bob-own", bob, create=True, cwd=bob)
        with _held_fetch():
            opener, _ = _in_thread(lambda: prepare_open_remote_branch(BRANCH, "origin", cwd=bob))
            saver, out = _in_thread(lambda: _save(bob, "bob-own", "band,rate\nB,1.0\n"))
            saver.join(timeout=ANSWER_WITHIN_SECONDS)
            assert not saver.is_alive() and "error" not in out
            assert opener.is_alive()
        opener.join(timeout=30)

    @pytest.mark.parametrize(
        ("path", "body"),
        [
            ("/api/git/remote-branches/refresh", None),
            ("/api/git/fast-forward", {"remote": "origin"}),
            ("/api/git/branch-away", {"remote": "origin"}),
            ("/api/git/working-branch", {"branch": BRANCH, "remote": "origin"}),
        ],
    )
    def test_a_save_answers_while_a_route_waits_for_a_fetch(
        self, team: tuple[Path, Path, Path], path: str, body: dict[str, object] | None
    ) -> None:
        from fastapi.testclient import TestClient

        from tests._project import FirstRequestProjectApp

        _bare, _alice, bob = team
        set_working_branch("bob-own", bob, create=True, cwd=bob)
        use_project(bob)
        (bob / "rates.csv").write_text("band,rate\nB,1.0\n", encoding="utf-8")
        waiting_client = TestClient(FirstRequestProjectApp(), raise_server_exceptions=False)
        saving_client = TestClient(FirstRequestProjectApp(), raise_server_exceptions=False)
        # Each app is built at its first request, for the project installed then: here.
        for client in (waiting_client, saving_client):
            assert client.get("/api/git/working-branches").status_code == 200
        with _held_fetch():
            waiting, answer = _in_thread(lambda: waiting_client.post(path, json=body))
            waiting.join(timeout=2)
            assert waiting.is_alive(), answer
            saver, out = _in_thread(
                lambda: saving_client.post(
                    "/api/git/capture", json={"paths": ["rates.csv"], "working_branch": "bob-own"}
                )
            )
            saver.join(timeout=ANSWER_WITHIN_SECONDS)
            assert not saver.is_alive()
            assert out["value"].status_code == 200  # type: ignore[attr-defined]
        waiting.join(timeout=60)
