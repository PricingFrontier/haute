"""The notice that a git action in the editor changed the project's ``requirements.lock.txt``
(specs/git-integration/low-level.md, The lock file): seen as bytes on disk before and after
every action that rewrites the files, kept until dismissed, never a comparison of what is
installed."""

from __future__ import annotations

import ast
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
    told.clear()
    unsubscribe = default_bus.subscribe("git.branch.changed", told.append)
    try:
        dismissed = client.post("/api/git/lock-notice/dismiss")
    finally:
        unsubscribe()
    assert dismissed.status_code == 200, dismissed.text
    assert dismissed.json()["lock_notice"] is None
    assert _notice(client) is None
    # The other tabs are told too, so the notice leaves every one.
    assert told == [{"lock_notice": True}]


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


# What the git routes call from haute._git, each named as able to rewrite the project's files
# or not, so that a function the routes newly call is classed before the guard passes.
_REWRITES_THE_FILES = frozenset(
    {
        "archive_working_pair",  # the active pair switches away first
        "bring_in",
        "catch_up_from_snapshot",
        "create_working_branch",
        "delete_working_pair",  # the active pair switches away first
        "open_remote_branch",
        "restore_version",
        "retry_interrupted",
        "set_working_branch",
        "settle_unrecorded",  # Put back; called by the wrapper itself
        "spin_off_from_snapshot",
        "start_from_default",
    }
)
_LEAVES_THE_FILES = frozenset(
    {
        "check_bring_in",
        "commit_context",
        "commit_milestone",  # its hook rewrites staged Python, never the lock file
        "get_prefs",
        "graph_topology",
        "list_remotes",
        "milestone_saves",
        "pending_ledger_saves",
        "prepare_bring_in",
        "prepare_from_default",
        "prepare_open_remote_branch",
        "prepare_remote_pair",
        "refresh_remotes",
        "remote_access",
        "repair_working_pair",  # refs only
        "restore_working_pair",  # unarchive: refs only
        "same_as_checked",
        "set_identity",
        "set_prefs",
        "sign_in",
        "snapshot_for_bring_in",
        "undelete_working_pair",  # refs only, no checkout
        "version_labels",
        "working_branch_status",
        "working_branches",
        "working_milestones",
    }
)
# Called from outside haute._git: the hosted session's upstream pull
# (_project_storage.pull_upstream), and Have CI make the package lock (haute._ci_lock_offer).
_OTHER_REWRITES = frozenset({"pull_upstream", "turn_on_ci_lock"})


def _routes_source() -> str:
    import haute.routes.git as routes

    return Path(routes.__file__).read_text(encoding="utf-8")


def _callee(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return None


def _is_the_wrapper(expression: ast.expr) -> bool:
    return isinstance(expression, ast.Call) and _callee(expression) == "_rewriting_tree"


def _outside_the_wrapper(source: str, rewriting: frozenset[str]) -> tuple[list[str], set[str]]:
    """Each call to a *rewriting* function in *source*'s functions that does not run in the
    body of a ``with _rewriting_tree(...)``, and the functions that make such calls. The
    wrapper's own items run before it is entered, so a call there is outside it."""
    outside: list[str] = []
    calling: set[str] = set()

    def visit(node: ast.AST, inside: bool, function: str) -> None:
        if isinstance(node, ast.With) and any(_is_the_wrapper(i.context_expr) for i in node.items):
            for item in node.items:
                visit(item, inside, function)
            for statement in node.body:
                visit(statement, True, function)
            return
        if isinstance(node, ast.Call) and _callee(node) in rewriting:
            calling.add(function)
            if not inside:
                outside.append(f"{function} calls {_callee(node)} outside _rewriting_tree")
        for child in ast.iter_child_nodes(node):
            visit(child, inside, function)

    for node in ast.parse(source).body:
        # The wrapper is where the files are seen: its own settlement is inside it.
        if isinstance(node, ast.FunctionDef) and node.name != "_rewriting_tree":
            visit(node, False, node.name)
    return outside, calling


def test_every_git_function_the_routes_call_is_classed() -> None:
    imported = {
        alias.name
        for node in ast.parse(_routes_source()).body
        if isinstance(node, ast.ImportFrom) and node.module == "haute._git"
        for alias in node.names
        if alias.name[0].islower()
    }
    assert not _REWRITES_THE_FILES & _LEAVES_THE_FILES
    assert imported == _REWRITES_THE_FILES | _LEAVES_THE_FILES


def test_every_call_that_rewrites_the_files_runs_inside_the_one_place_that_sees_it() -> None:
    outside, calling = _outside_the_wrapper(_routes_source(), _REWRITES_THE_FILES | _OTHER_REWRITES)
    assert outside == []
    assert len({name for name in calling if name.startswith("git_")}) >= 10, calling


def test_the_guard_finds_a_call_moved_out_of_the_wrapper_or_into_its_items() -> None:
    moved = (
        "def git_bring_in(body, background):\n"
        "    with _rewriting_tree(background):\n"
        "        check_bring_in(body)\n"
        "    return bring_in(body)\n"
        "\n"
        "def git_spin_off(background):\n"
        "    with _rewriting_tree(background, spin_off_from_snapshot(None)):\n"
        "        pass\n"
        "\n"
        "def _helper(root):\n"
        "    _project_storage.pull_upstream(root)\n"
    )
    outside, _calling = _outside_the_wrapper(moved, _REWRITES_THE_FILES | _OTHER_REWRITES)
    assert outside == [
        "git_bring_in calls bring_in outside _rewriting_tree",
        "git_spin_off calls spin_off_from_snapshot outside _rewriting_tree",
        "_helper calls pull_upstream outside _rewriting_tree",
    ]


# ---------------------------------------------------------------------------
# Every route that rewrites the files, as it is used
# ---------------------------------------------------------------------------

TEAMMATE = "pricing/teammate/dev"


@pytest.fixture
def teammate(client: TestClient, tmp_path: Path) -> Path:
    """A bare remote holding main, whose lock file is a==1, and my working branch, pushed;
    returns a teammate's clone of it."""
    _commit_lock(tmp_path, "a==1\n")
    bare = tmp_path.parent / f"{tmp_path.name}-origin.git"
    _git(tmp_path.parent, "init", "-q", "--bare", "-b", "main", str(bare))
    _git(tmp_path, "remote", "add", "origin", str(bare))
    _git(tmp_path, "push", "-q", "origin", "main")
    _adopt(client)
    pushed = client.post("/api/git/push", json={"remote": "origin"})
    assert pushed.status_code == 200, pushed.text
    clone = tmp_path.parent / f"{tmp_path.name}-teammate"
    _git(tmp_path.parent, "clone", "-q", str(bare), str(clone))
    _git(clone, "config", "user.name", "Teammate")
    _git(clone, "config", "user.email", "teammate@example.com")
    return clone


def _teammate_records(clone: Path, branch: str, lock: str, *, create: bool = False) -> None:
    """The teammate records *lock* on *branch* as a milestone and pushes the pair."""
    from haute._git import (
        commit_milestone,
        commit_save,
        push_working_pair,
        resolve_ledger,
        set_working_branch,
    )
    from haute._git_state import write_working_branch

    if create:
        set_working_branch(branch, clone, create=True, cwd=clone)
    else:
        _git(clone, "checkout", "-q", branch)
        write_working_branch(clone, branch)
        resolve_ledger(branch, cwd=clone)
    _write_lock(clone, lock)
    assert commit_save([LOCK], branch, cwd=clone)
    commit_milestone("teammate's lock", clone, cwd=clone)
    push_working_pair("origin", clone, cwd=clone)


def _changed_to(client: TestClient, root: Path, content: str) -> None:
    assert (root / LOCK).read_bytes() == content.encode("utf-8")
    assert _notice(client) == {"state": "changed", "detail": None}


def test_catch_up_says_so(client: TestClient, tmp_path: Path, teammate: Path) -> None:
    _teammate_records(teammate, DEV, "a==2\n")

    res = client.post("/api/git/fast-forward", json={"remote": "origin"})

    assert res.status_code == 200, res.text
    _changed_to(client, tmp_path, "a==2\n")


def test_spin_off_says_so(client: TestClient, tmp_path: Path, teammate: Path) -> None:
    from haute._git import commit_milestone, commit_save

    _teammate_records(teammate, DEV, "a==2\n")
    (tmp_path / "local.py").write_text("x = 1\n", encoding="utf-8")
    assert commit_save(["local.py"], DEV, cwd=tmp_path)
    commit_milestone("mine", tmp_path, cwd=tmp_path, allow_fork=True)

    res = client.post("/api/git/branch-away", json={"remote": "origin"})

    assert res.status_code == 200, res.text
    _changed_to(client, tmp_path, "a==2\n")


def test_opening_a_teammates_branch_says_so(
    client: TestClient, tmp_path: Path, teammate: Path
) -> None:
    _teammate_records(teammate, TEAMMATE, "a==2\n", create=True)
    # As in the branch manager, which lists the branch from a Refresh.
    assert client.post("/api/git/remote-branches/refresh").status_code == 200

    res = client.post("/api/git/working-branch", json={"branch": TEAMMATE, "remote": "origin"})

    assert res.status_code == 200, res.text
    _changed_to(client, tmp_path, "a==2\n")


def test_bring_in_says_so(client: TestClient, tmp_path: Path, teammate: Path) -> None:
    # The host merges a pull request that changed the lock file.
    _write_lock(teammate, "a==2\n")
    _git(teammate, "add", LOCK)
    _git(teammate, "commit", "-q", "-m", "a pull request's lock")
    _git(teammate, "push", "-q", "origin", "main")
    check = client.post("/api/git/bring-in/check", json={"remote": "origin"})
    assert check.status_code == 200, check.text
    body = check.json()
    assert body["conflicts"] == []

    res = client.post(
        "/api/git/bring-in",
        json={
            "remote": "origin",
            "working_branch": body["working_branch"],
            "default_branch": body["default_branch"],
            "default_sha": body["default_sha"],
            "working_sha": body["working_sha"],
            "choices": [],
        },
    )

    assert res.status_code == 200, res.text
    _changed_to(client, tmp_path, "a==2\n")


def _recorded_on_dev(client: TestClient, root: Path, lock: str) -> None:
    from haute._git import commit_save

    _commit_lock(root, "a==1\n")  # on main
    _adopt(client)
    _write_lock(root, lock)
    assert commit_save([LOCK], DEV, cwd=root)


def test_archiving_the_active_branch_says_so(client: TestClient, tmp_path: Path) -> None:
    _recorded_on_dev(client, tmp_path, "a==2\n")

    res = client.post("/api/git/archive", json={"branch": DEV})

    assert res.status_code == 200, res.text
    _changed_to(client, tmp_path, "a==1\n")


def test_deleting_the_active_branch_says_so(client: TestClient, tmp_path: Path) -> None:
    _recorded_on_dev(client, tmp_path, "a==2\n")
    listed = client.get("/api/git/working-branches").json()["branches"]
    row = next(branch for branch in listed if branch["name"] == DEV)
    seen = {key: row[key] for key in ("tip", "ledger_tip", "is_current", "is_checked_out")}

    res = client.request(
        "DELETE", "/api/git/branches", json={"branch": DEV, "confirm": True, "seen": seen}
    )

    assert res.status_code == 200, res.text
    _changed_to(client, tmp_path, "a==1\n")


class _Stopped(BaseException):
    """A stop that is not an error, as a killed process makes: nothing catches it."""


def test_retry_says_so(client: TestClient, tmp_path: Path) -> None:
    """A restore stopped after moving the ledger, before writing the files: Retry writes
    them."""
    from haute import _git_operation as git_operation
    from haute._git import commit_save, restore_version

    _recorded_on_dev(client, tmp_path, "a==2\n")
    first = _git(tmp_path, "rev-parse", "HEAD")
    _write_lock(tmp_path, "a==3\n")
    assert commit_save([LOCK], DEV, cwd=tmp_path)
    real = git_operation._perform

    def stop_after_the_first_step(*args: object) -> None:
        real(*args)  # type: ignore[arg-type]
        raise _Stopped

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(git_operation, "_perform", stop_after_the_first_step)
        with pytest.raises(_Stopped):
            restore_version(first, tmp_path, cwd=tmp_path)
    assert (tmp_path / LOCK).read_bytes() == b"a==3\n"
    assert _notice(client) is None

    res = client.post("/api/git/interrupted/retry")

    assert res.status_code == 200, res.text
    _changed_to(client, tmp_path, "a==2\n")


# ---------------------------------------------------------------------------
# Push bringing in the package lock CI made
# ---------------------------------------------------------------------------


def test_push_brings_in_the_lock_ci_made_sends_it_and_raises_the_notice(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A project whose computers bar uv (specs/git-integration, The package lock CI made):
    CI's Package lock run of the pushed commit kept a lock, and the next Push brings it in,
    commits it on its own and sends it, the pip laptop told its lock file changed."""
    from haute import _ci_lock_run
    from tests.test_package_lock import _ci_keeps, _kept_run_lock

    monkeypatch.setattr(_ci_lock_run, "run_lock", _kept_run_lock)
    (tmp_path / "haute.toml").write_bytes(
        b'[project]\nname = "pricing"\n\n[ci]\nprovider = "github"\nrequirements_lock = true\n'
    )
    (tmp_path / "pyproject.toml").write_bytes(
        b'[project]\nname = "pricing"\nversion = "0.1.0"\ndependencies = ["haute"]\n'
    )
    _git(tmp_path, "add", "haute.toml", "pyproject.toml")
    _git(tmp_path, "commit", "-q", "-m", "a project made with pip")
    _adopt(client)
    origin = tmp_path.parent / f"{tmp_path.name}-origin.git"
    _git(tmp_path, "init", "--bare", str(origin))
    _git(tmp_path, "remote", "add", "origin", str(origin))
    first = client.post("/api/git/push", json={"remote": "origin"})
    assert first.status_code == 200, first.text
    assert first.json()["package_lock"] is None
    # CI's Package lock run of what was pushed.
    _ci_keeps(tmp_path, origin, {"uv.lock": b"version = 1\n", LOCK: b"haute==0.8.6\n"}, branch=DEV)

    second = client.post("/api/git/push", json={"remote": "origin"})

    assert second.status_code == 200, second.text
    assert second.json()["package_lock"] == {"state": "committed", "reason": None}
    assert (tmp_path / LOCK).read_bytes() == b"haute==0.8.6\n"
    assert _git(tmp_path, "show", f"origin/{DEV}:{LOCK}") == "haute==0.8.6"
    assert _notice(client) == {"state": "changed", "detail": None}


@pytest.mark.parametrize("hosted", [True, False], ids=["hosted session", "lock unreadable"])
def test_a_lock_that_is_not_taken_never_stops_the_push(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, hosted: bool
) -> None:
    """A hosted session takes none, its packages being its app's; a lock that could not be
    read is said, logged, and the push goes ahead."""
    from haute._ci_lock_run import CiLockNotTakenError

    unread = "GitHub could not be reached, so the package lock CI made was not read."

    def refuses(*args: object, **kwargs: object) -> object:
        if hosted:
            raise AssertionError("a hosted session reads no run's lock")
        raise CiLockNotTakenError(unread)

    monkeypatch.setattr("haute.routes.git.prepare_ci_lock", refuses)
    monkeypatch.setattr("haute.routes.git._project_storage.state_volume_configured", lambda: hosted)
    _adopt(client)
    origin = tmp_path.parent / f"{tmp_path.name}-origin.git"
    _git(tmp_path, "init", "--bare", str(origin))
    _git(tmp_path, "remote", "add", "origin", str(origin))

    pushed = client.post("/api/git/push", json={"remote": "origin"})

    assert pushed.status_code == 200, pushed.text
    expected = None if hosted else {"state": "not-taken", "reason": unread}
    assert pushed.json()["package_lock"] == expected
    assert DEV in pushed.json()["pushed_refs"]
