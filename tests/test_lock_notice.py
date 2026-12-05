"""The notice that a git action in the editor changed the project's ``requirements.lock.txt``
(specs/git-integration/low-level.md, The lock file): seen as bytes on disk before and after
every action that rewrites the files, kept until dismissed, never a comparison of what is
installed."""

from __future__ import annotations

import inspect
import re
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from haute import _lock_notice
from haute._lock_notice import LockFileSeen, look, notice_for
from tests._git_helpers import git_run as _git
from tests._git_helpers import init_repo as _init_repo
from tests._project import use_project

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

LOCK = "requirements.lock.txt"
DEV = "pricing/test-user/dev"
OTHER = "pricing/test-user/other"


@pytest.fixture(autouse=True)
def _isolated_repo(tmp_path: Path) -> Path:
    repo = _init_repo(tmp_path)
    # Bytes as written on every platform: an autocrlf checkout would rewrite them.
    (tmp_path / ".gitattributes").write_text(f"{LOCK} -text\n", encoding="utf-8")
    _git(tmp_path, "add", ".gitattributes")
    _git(tmp_path, "commit", "-q", "-m", "attributes")
    use_project(tmp_path)
    return repo


def _write_lock(root: Path, content: str) -> None:
    (root / LOCK).write_bytes(content.encode("utf-8"))


def _adopt(client: TestClient) -> None:
    res = client.post("/api/git/working-branch", json={"branch": DEV, "create": True})
    assert res.status_code == 200, res.text


def _commit_lock(root: Path, content: str) -> str:
    _write_lock(root, content)
    _git(root, "add", LOCK)
    _git(root, "commit", "-q", "-m", "lock")
    return _git(root, "rev-parse", "HEAD")


def _notice(client: TestClient) -> dict[str, object] | None:
    res = client.get("/api/git/working-branch")
    assert res.status_code == 200, res.text
    return res.json()["lock_notice"]


# ---------------------------------------------------------------------------
# What a change is
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("before", "after", "state"),
    [
        (LockFileSeen(b"a\n"), LockFileSeen(b"b\n"), "changed"),
        (LockFileSeen(None), LockFileSeen(b"a\n"), "changed"),
        (LockFileSeen(b"a\n"), LockFileSeen(None), "removed"),
        (LockFileSeen(b"a\n"), LockFileSeen(None, unreadable="IsADirectoryError"), "unreadable"),
        (LockFileSeen(None, unreadable="PermissionError"), LockFileSeen(b"a\n"), "changed"),
        (LockFileSeen(b"a\n"), LockFileSeen(b"a\n"), None),
        (LockFileSeen(None), LockFileSeen(None), None),
        (
            LockFileSeen(None, unreadable="PermissionError"),
            LockFileSeen(None, unreadable="PermissionError"),
            None,
        ),
    ],
)
def test_a_change_is_named_by_what_the_file_became(
    before: LockFileSeen, after: LockFileSeen, state: str | None
) -> None:
    notice = notice_for(before, after)
    assert (notice.state if notice is not None else None) == state


def test_look_reads_bytes_absence_and_a_path_it_cannot_read(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    assert look(root) == LockFileSeen(None)
    _write_lock(root, "a\r\n")
    assert look(root) == LockFileSeen(b"a\r\n")
    (root / LOCK).unlink()
    (root / LOCK).mkdir()
    seen = look(root)
    assert seen.content is None
    assert seen.unreadable is not None


# ---------------------------------------------------------------------------
# Through the routes
# ---------------------------------------------------------------------------


def test_a_switch_to_a_branch_whose_lock_differs_says_so_until_dismissed(
    client: TestClient, tmp_path: Path
) -> None:
    from haute._event_bus import default_bus

    _commit_lock(tmp_path, "a==1\n")  # on main, so each working branch starts with it
    _adopt(client)
    res = client.post("/api/git/working-branches", json={"name": OTHER, "switch": True})
    assert res.status_code == 200, res.text
    _commit_lock(tmp_path, "a==2\n")  # a save on the other branch
    assert _notice(client) is None

    told: list[dict[str, object]] = []
    unsubscribe = default_bus.subscribe("git.branch.changed", told.append)
    try:
        switched = client.post("/api/git/working-branch", json={"branch": DEV})
    finally:
        unsubscribe()

    assert switched.status_code == 200, switched.text
    assert (tmp_path / LOCK).read_bytes() == b"a==1\n"
    assert _notice(client) == {"state": "changed", "detail": None}
    # Every tab is told to read its readiness again (beside the switch's own telling).
    assert {"lock_notice": True} in told
    # Kept through another read, until dismissed.
    assert _notice(client) == {"state": "changed", "detail": None}
    dismissed = client.post("/api/git/lock-notice/dismiss")
    assert dismissed.status_code == 200, dismissed.text
    assert dismissed.json()["lock_notice"] is None
    assert _notice(client) is None


def test_a_switch_to_a_branch_without_the_file_says_it_was_removed(
    client: TestClient, tmp_path: Path
) -> None:
    _adopt(client)
    res = client.post("/api/git/working-branches", json={"name": OTHER, "switch": True})
    assert res.status_code == 200, res.text
    _commit_lock(tmp_path, "a==1\n")

    switched = client.post("/api/git/working-branch", json={"branch": DEV})

    assert switched.status_code == 200, switched.text
    assert not (tmp_path / LOCK).exists()
    assert _notice(client) == {"state": "removed", "detail": None}


def test_a_restore_over_an_unrecorded_edit_says_so_though_heads_blob_is_the_same(
    client: TestClient, tmp_path: Path
) -> None:
    """HEAD holds a==1 before and after; the file on disk went from a==2 to a==1."""
    _adopt(client)
    first = _commit_lock(tmp_path, "a==1\n")
    (tmp_path / "rating.py").write_text("# v2\n", encoding="utf-8")
    _git(tmp_path, "add", "rating.py")
    _git(tmp_path, "commit", "-q", "-m", "another file")
    head_before = _git(tmp_path, "rev-parse", f"HEAD:{LOCK}")
    _write_lock(tmp_path, "a==2\n")  # edited outside Haute, never recorded

    restored = client.post("/api/git/restore-version", json={"sha": first})

    assert restored.status_code == 200, restored.text
    assert (tmp_path / LOCK).read_bytes() == b"a==1\n"
    assert _git(tmp_path, "rev-parse", f"HEAD:{LOCK}") == head_before
    assert _notice(client) == {"state": "changed", "detail": None}


def test_a_restore_that_leaves_the_file_as_it_was_says_nothing(
    client: TestClient, tmp_path: Path
) -> None:
    _adopt(client)
    _commit_lock(tmp_path, "a==1\n")
    (tmp_path / "rating.py").write_text("# v1\n", encoding="utf-8")
    _git(tmp_path, "add", "rating.py")
    _git(tmp_path, "commit", "-q", "-m", "v1")
    first = _git(tmp_path, "rev-parse", "HEAD")
    (tmp_path / "rating.py").write_text("# v2\n", encoding="utf-8")
    _git(tmp_path, "add", "rating.py")
    _git(tmp_path, "commit", "-q", "-m", "v2")

    restored = client.post("/api/git/restore-version", json={"sha": first})

    assert restored.status_code == 200, restored.text
    assert _notice(client) is None


def test_a_put_back_that_lands_before_the_action_fails_says_so(
    client: TestClient, tmp_path: Path
) -> None:
    """Put back restores the recorded file, then Catch up fails (the remote has no such
    branch): the file changed, so the notice stands although the action was refused."""
    from haute._git import commit_save, set_working_branch
    from haute._git_core import _unrecorded_token

    set_working_branch(DEV, tmp_path, create=True, cwd=tmp_path)
    _write_lock(tmp_path, "a==1\n")
    commit_save([LOCK], DEV, cwd=tmp_path)
    _write_lock(tmp_path, "a==9\n")  # edited outside Haute
    nowhere = tmp_path.parent / "nowhere.git"
    _git(tmp_path.parent, "init", "--bare", str(nowhere))
    _git(tmp_path, "remote", "add", "nowhere", str(nowhere))
    settle = {"choice": "put-back", "files": [LOCK], "token": _unrecorded_token([LOCK], tmp_path)}

    failed = client.post("/api/git/fast-forward", json={"remote": "nowhere", "settle": settle})

    assert failed.status_code == 400, failed.text
    assert (tmp_path / LOCK).read_bytes() == b"a==1\n"
    assert _notice(client) == {"state": "changed", "detail": None}


def test_a_new_branch_that_changes_no_file_says_nothing(client: TestClient, tmp_path: Path) -> None:
    _commit_lock(tmp_path, "a==1\n")  # on main, so the new branch starts with it too
    _adopt(client)

    res = client.post("/api/git/working-branches", json={"name": OTHER, "switch": True})

    assert res.status_code == 200, res.text
    assert _notice(client) is None


# ---------------------------------------------------------------------------
# The one place it is seen
# ---------------------------------------------------------------------------


def _rewrite(change: object) -> None:
    """Run *change* inside ``_rewriting_tree``, as a route does."""
    from fastapi import BackgroundTasks

    from haute.routes.git import _rewriting_tree

    with _rewriting_tree(BackgroundTasks()):
        change()  # type: ignore[operator]


def test_a_file_made_unreadable_is_said_so_and_the_action_still_answers(tmp_path: Path) -> None:
    _write_lock(tmp_path, "a==1\n")

    def into_a_directory() -> None:
        (tmp_path / LOCK).unlink()
        (tmp_path / LOCK).mkdir()

    _rewrite(into_a_directory)

    notice = _lock_notice.pending(tmp_path)
    assert notice is not None
    assert notice.state == "unreadable"
    assert notice.detail


def test_a_change_that_lands_before_the_action_fails_is_kept(tmp_path: Path) -> None:
    def change_then_fail() -> None:
        _write_lock(tmp_path, "a==1\n")
        raise RuntimeError("the action failed after the file landed")

    with pytest.raises(RuntimeError):
        _rewrite(change_then_fail)

    notice = _lock_notice.pending(tmp_path)
    assert notice is not None
    assert notice.state == "changed"


def test_a_nested_project_reads_the_file_at_its_own_root(tmp_path: Path) -> None:
    """The project root, not the repository's: a change at the repository root is not the
    project's."""
    project = tmp_path / "pricing"
    project.mkdir()
    use_project(project)

    _rewrite(lambda: _write_lock(tmp_path, "a==1\n"))
    assert _lock_notice.pending(project) is None

    _rewrite(lambda: _write_lock(project, "a==1\n"))
    notice = _lock_notice.pending(project)
    assert notice is not None
    assert notice.state == "changed"


def test_a_hosted_session_records_no_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A hosted session's packages are its app's, not the project's lock file's."""
    from haute import _project_storage

    monkeypatch.setenv(_project_storage.STATE_VOLUME_ENV, "catalog.schema.volume")

    _rewrite(lambda: _write_lock(tmp_path, "a==1\n"))

    assert _lock_notice.pending(tmp_path) is None


# The git functions that rewrite the project's files; a route calling one does so inside
# `_rewriting_tree`, so it is where a change to the lock file is seen.
_REWRITES_THE_FILES = (
    "archive_working_pair",
    "bring_in",
    "catch_up_from_snapshot",
    "create_working_branch",
    "delete_working_pair",
    "open_remote_branch",
    "pull_upstream",
    "restore_version",
    "retry_interrupted",
    "set_working_branch",
    "spin_off_from_snapshot",
    "start_from_default",
)


def test_every_route_that_rewrites_the_files_runs_inside_the_one_place_that_sees_it() -> None:
    import haute.routes.git as routes

    checked = []
    for name, function in inspect.getmembers(routes, inspect.isfunction):
        if not name.startswith("git_") or function.__module__ != routes.__name__:
            continue
        source = inspect.getsource(function)
        calls = {callee for callee in _REWRITES_THE_FILES if re.search(rf"\b{callee}\(", source)}
        if calls:
            checked.append(name)
            assert "_rewriting_tree(" in source, f"{name} calls {sorted(calls)} outside it"
    assert len(checked) >= 10, checked
