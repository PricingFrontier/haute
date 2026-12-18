"""CI keeps the package lock of a project whose computers bar uv (specs/pipeline-config, `[ci]
requirements_lock`; specs/git-integration, The package lock CI made).

Only uv writes ``uv.lock``, and in such a project the one place uv runs is CI. Ralph
(2026-12-12): "There shouldn't be any files users have to make manually outside the editor,
nor any additional terminal commands." So CI's Package lock workflow makes ``uv.lock`` and
``requirements.lock.txt`` on a push and keeps them with the run, and the editor's Push reads
them from a run of a commit the analyst has (second branch review P04-1) and brings them in.

CI's half runs the real uv, offline, on a project with one dependency from a wheel made for
it. The editor's half needs no uv and no GitHub: the run's lock is kept beside the bare
remote (:func:`_ci_keeps`) and read there by a stand-in of ``_ci_lock_run.run_lock``
(:func:`_kept_run_lock`), whose own reading of GitHub ``tests/test_ci_lock_run.py`` holds.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from haute import _azure_lock_run, _ci_lock_run
from haute import _git_package_lock as lock
from haute._ci_lock_run import CiLockNotTakenError, RunLock
from haute._git_core import GitError, _is_ancestor
from haute._package_lock import CI_LOCK_FOLDER, KEY_FILE, PackageLockError, check_lock
from tests._git_engine_helpers import LEDGER, WORKING, _git, repo  # noqa: F401 - the fixture
from tests._github_runs import (  # noqa: F401 - the fixtures
    GitHub,
    SignIn,
    github,
    on_github,
    sign_in,
)
from tests._project import use_project

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

_PYPROJECT = (
    '[project]\nname = "pricing"\nversion = "0.1.0"\nrequires-python = ">=3.11"\n'
    'dependencies = ["tinydep"]\n\n[tool.uv]\nno-index = true\nfind-links = ["wheels"]\n'
)
_MADE = {
    "uv.lock": b'version = 1\n[[package]]\nname = "tinydep"\nversion = "1.0"\n',
    "requirements.lock.txt": b"tinydep==1.0 \\\n    --hash=sha256:00\n",
}
#: Beside the bare remote: the lock its stood-in Package lock run kept.
_KEPT = "kept-run-lock.json"
#: The reader of GitHub's runs, which every test but the tag's stands in for.
_REAL_RUN_LOCK = _ci_lock_run.run_lock


def _wheel(folder: Path) -> None:
    """``tinydep`` 1.0, the project's one dependency, as a wheel no index is needed for."""
    files = {
        "tinydep/__init__.py": b"",
        "tinydep-1.0.dist-info/METADATA": b"Metadata-Version: 2.1\nName: tinydep\nVersion: 1.0\n",
        "tinydep-1.0.dist-info/WHEEL": (
            b"Wheel-Version: 1.0\nGenerator: haute-tests\nRoot-Is-Purelib: true\n"
            b"Tag: py3-none-any\n"
        ),
    }
    record = [
        f"{path},sha256="
        + base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        + f",{len(data)}"
        for path, data in files.items()
    ]
    files["tinydep-1.0.dist-info/RECORD"] = (
        "\n".join([*record, "tinydep-1.0.dist-info/RECORD,,"]) + "\n"
    ).encode()
    folder.mkdir(parents=True)
    with zipfile.ZipFile(folder / "tinydep-1.0-py3-none-any.whl", "w") as wheel:
        for path, data in files.items():
            wheel.writestr(path, data)


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """CI's checkout of a project made with pip: ``pyproject.toml`` and no lock, its
    ``origin`` a bare repository holding the same commit."""
    monkeypatch.setenv("UV_OFFLINE", "1")
    root = tmp_path / "checkout"
    root.mkdir()
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.name", "Test Actuary")
    _git(root, "config", "user.email", "test@example.com")
    _wheel(root / "wheels")
    (root / "pyproject.toml").write_bytes(_PYPROJECT.encode())
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "a project made with pip")
    origin = tmp_path / "origin.git"
    _git(root, "init", "--bare", str(origin))
    _git(root, "remote", "add", "origin", str(origin))
    _git(root, "push", "-q", "origin", "main")
    return root


def _check(checkout: Path, provider: str = "github") -> tuple[bool, str]:
    said: list[str] = []
    passed = check_lock(checkout, said.append, provider=provider)
    return passed, "\n".join(said)


def _kept_folder(checkout: Path) -> dict[str, bytes]:
    folder = checkout / CI_LOCK_FOLDER
    return {path.name: path.read_bytes() for path in sorted(folder.iterdir())}


# ── CI's half ────────────────────────────────────────────────────────────────


def test_a_commit_without_a_lock_has_one_made_and_kept_for_the_run(checkout: Path) -> None:
    key = lock.lock_key(lock.head_blobs(checkout))
    refs = _git(checkout, "ls-remote", "origin")

    passed, said = _check(checkout)

    assert not passed
    # The two files as made, and the key of the committed files they were made for.
    kept = _kept_folder(checkout)
    assert sorted(kept) == sorted([*lock.LOCK_FILES, KEY_FILE])
    for name in lock.LOCK_FILES:
        assert kept[name] == (checkout / name).read_bytes()
    assert kept[KEY_FILE] == f"{key}\n".encode()
    assert b"tinydep==1.0" in kept["requirements.lock.txt"]
    assert "Package lock workflow makes both on each push" in said
    assert "press Push in Haute's editor" in said
    # Nothing pushed: no tag, no branch.
    assert _git(checkout, "ls-remote", "origin") == refs


def test_a_second_run_writes_the_folder_afresh(checkout: Path) -> None:
    _check(checkout)
    (checkout / CI_LOCK_FOLDER / "left.txt").write_bytes(b"from an earlier run\n")

    passed, _ = _check(checkout)

    assert not passed
    assert sorted(_kept_folder(checkout)) == sorted([*lock.LOCK_FILES, KEY_FILE])


def test_a_file_at_the_folders_path_is_replaced_not_written_through(checkout: Path) -> None:
    (checkout / CI_LOCK_FOLDER).write_bytes(b"a file of the project's\n")

    _check(checkout)

    assert sorted(_kept_folder(checkout)) == sorted([*lock.LOCK_FILES, KEY_FILE])


def test_a_commit_holding_the_lock_it_would_make_passes_and_keeps_nothing(
    checkout: Path,
) -> None:
    _check(checkout)
    _git(checkout, "add", *lock.LOCK_FILES)
    _git(checkout, "commit", "-q", "-m", "the lock CI made")
    (checkout / CI_LOCK_FOLDER).rename(checkout.parent / "kept-before")

    passed, said = _check(checkout)

    assert passed
    assert not (checkout / CI_LOCK_FOLDER).exists()
    assert "match pyproject.toml" in said


def test_an_export_that_lags_its_lock_is_kept_again(checkout: Path) -> None:
    _check(checkout)
    (checkout / "requirements.lock.txt").write_bytes(b"polars==1.0.0\n")
    _git(checkout, "add", *lock.LOCK_FILES)
    _git(checkout, "commit", "-q", "-m", "an old export")

    passed, _ = _check(checkout)

    assert not passed
    key = lock.lock_key(lock.head_blobs(checkout))
    assert _kept_folder(checkout)[KEY_FILE] == f"{key}\n".encode()


def test_a_provider_with_no_ci_lock_is_refused_before_uv_runs(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def never(*args: object) -> object:
        raise AssertionError("uv ran")

    monkeypatch.setattr("haute._package_lock.run_uv", never)

    with pytest.raises(PackageLockError, match="CI cannot make the package lock on GitLab"):
        _check(checkout, "gitlab")
    assert not (checkout / CI_LOCK_FOLDER).exists()


def test_on_azure_devops_a_stale_lock_is_kept_and_the_words_name_the_run_push_starts(
    checkout: Path,
) -> None:
    passed, said = _check(checkout, "azure-devops")

    assert not passed
    assert sorted(_kept_folder(checkout)) == sorted([*lock.LOCK_FILES, KEY_FILE])
    assert "CI's Package lock run makes both, and Push in Haute's editor starts it" in said
    assert "once it has finished, press Push again" in said
    # No push starts a run for a working branch there.
    assert "on each push" not in said


def test_a_check_that_fails_before_making_a_lock_leaves_none_an_earlier_run_left(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A build machine that keeps its checkout between runs: the Package lock run keeps the
    folder it finds, so the last run's lock must never be there for a run that made none."""
    _check(checkout)
    assert (checkout / CI_LOCK_FOLDER).is_dir()
    monkeypatch.setattr("haute._package_lock.run_uv", lambda *args: (1, "no index in reach"))

    with pytest.raises(PackageLockError, match="uv lock failed: no index in reach"):
        _check(checkout)

    assert not (checkout / CI_LOCK_FOLDER).exists()


def test_a_check_that_passes_leaves_none_an_earlier_run_left(checkout: Path) -> None:
    _check(checkout)
    _git(checkout, "add", *lock.LOCK_FILES)
    _git(checkout, "commit", "-q", "-m", "the lock CI made")
    assert (checkout / CI_LOCK_FOLDER).is_dir()

    passed, _ = _check(checkout)

    assert passed and not (checkout / CI_LOCK_FOLDER).exists()


def test_ci_without_uv_is_refused_in_words(checkout: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("haute._package_lock.shutil.which", lambda _: None)

    with pytest.raises(PackageLockError, match="needs uv"):
        _check(checkout)


def test_a_project_whose_dependencies_cannot_be_locked_is_refused_with_uvs_words(
    checkout: Path,
) -> None:
    (checkout / "pyproject.toml").write_bytes(
        _PYPROJECT.replace('["tinydep"]', '["tinydep>=2"]').encode()
    )
    _git(checkout, "commit", "-q", "-am", "a version no wheel has")

    with pytest.raises(PackageLockError, match="uv lock"):
        _check(checkout)
    assert not (checkout / CI_LOCK_FOLDER).exists()


def test_a_commit_without_pyproject_has_nothing_to_lock(checkout: Path) -> None:
    _git(checkout, "rm", "-q", "pyproject.toml")
    _git(checkout, "commit", "-q", "-m", "no pyproject")

    with pytest.raises(PackageLockError, match="no pyproject.toml"):
        _check(checkout)


# ── The editor's half ────────────────────────────────────────────────────────


def _managed(
    repo: Path,  # noqa: F811
    tmp_path: Path,
    *,
    setting: bool = True,
    old_lock: bytes | None = None,
    provider: str | None = "github",
) -> Path:
    """*repo* as the editor keeps it: a project made with pip, its working pair, pushed to a
    bare ``origin``; with *old_lock*, a ``uv.lock`` holding it committed too; with *provider*
    ``None``, ``[ci]`` naming none. Returns the remote."""
    from haute._git import push_working_pair, resolve_ledger
    from haute._git_state import write_working_branch

    named = f'provider = "{provider}"\n' if provider is not None else ""
    ci = "[ci]\n" + named + ("requirements_lock = true\n" if setting else "")
    (repo / "haute.toml").write_bytes(f'[project]\nname = "pricing"\n\n{ci}'.encode())
    (repo / "pyproject.toml").write_bytes(_PYPROJECT.encode())
    if old_lock is not None:
        (repo / "uv.lock").write_bytes(old_lock)
        _git(repo, "add", "uv.lock")
    _git(repo, "add", "haute.toml", "pyproject.toml")
    _git(repo, "commit", "-q", "-m", "a project made with pip")
    resolve_ledger(WORKING, cwd=repo)
    write_working_branch(repo, WORKING)
    origin = tmp_path / "origin.git"
    _git(repo, "init", "--bare", str(origin))
    _git(repo, "remote", "add", "origin", str(origin))
    push_working_pair("origin", repo, cwd=repo)
    return origin


def _ci_keeps(
    repo: Path,  # noqa: F811
    origin: Path,
    files: dict[str, bytes] | None = None,
    *,
    key: str | None = None,
    branch: str = WORKING,
    folder: str = "",
) -> str:
    """What CI's Package lock run does for the commit *repo* pushed to *branch* of *origin*:
    its own clone, the two files made in the project's *folder* of it, kept with the run
    beside the remote for :func:`_kept_run_lock` to read. Returns the key, the committed
    files' unless *key*."""
    clone = origin.parent / f"{origin.name}-ci"
    _git(repo, "clone", "-q", "-b", branch, str(origin), str(clone))
    made = files or _MADE
    for name, content in made.items():
        (clone / folder / name).write_bytes(content)
    kept_key = key or lock.lock_key(lock.head_blobs(clone / folder))
    kept = {
        "branch": branch,
        "commit": _git(clone, "rev-parse", "HEAD"),
        "key": kept_key,
        "files": {name: base64.b64encode(data).decode("ascii") for name, data in made.items()},
    }
    (origin / _KEPT).write_text(json.dumps(kept), encoding="utf-8")
    return kept_key


def _kept_run_lock(remote_url: str, working: str, project_root: Path) -> RunLock | None:
    """``_ci_lock_run.run_lock`` as GitHub would answer it for the run :func:`_ci_keeps`
    stood in: its lock when it ran on *working* and the branch holds its commit."""
    kept_at = Path(remote_url) / _KEPT
    if not kept_at.is_file():
        return None
    kept: dict[str, Any] = json.loads(kept_at.read_text(encoding="utf-8"))
    if kept["branch"] != working:
        return None
    if not _is_ancestor(kept["commit"], f"refs/heads/{working}", cwd=project_root):
        return None
    files = {name: base64.b64decode(data) for name, data in kept["files"].items()}
    return RunLock(key=kept["key"], files=files, commit=kept["commit"], run="run 7 of acme/motor")


@pytest.fixture(autouse=True)
def _runs_stood_in(monkeypatch: pytest.MonkeyPatch) -> None:
    """Push reads the run :func:`_ci_keeps` stood in, never GitHub."""
    monkeypatch.setattr(_ci_lock_run, "run_lock", _kept_run_lock)


def _tip_files(repo: Path, ref: str) -> list[str]:  # noqa: F811
    return _git(repo, "ls-tree", "--name-only", ref).splitlines()


def _prepared(repo: Path) -> lock.CiLock:  # noqa: F811
    prepared = lock.prepare_ci_lock("origin", repo)
    assert prepared is not None
    return prepared


def test_push_brings_in_the_lock_ci_made_and_commits_it_on_its_own(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    _ci_keeps(repo, _managed(repo, tmp_path))
    before = _git(repo, "rev-parse", WORKING)

    taken = lock.take_in_ci_lock(_prepared(repo), repo)

    assert taken is not None and taken.state == "committed"
    tip = _git(repo, "rev-parse", WORKING)
    assert _git(repo, "rev-parse", f"{tip}^1") == before
    assert _git(repo, "log", "-1", "--format=%s", WORKING) == "Lock the project's packages"
    # The milestone holds the lock and nothing else that was not there.
    changed = _git(repo, "diff", "--name-only", before, WORKING).splitlines()
    assert sorted(changed) == ["requirements.lock.txt", "uv.lock"]
    # Git wrote the files from the save, with the line endings a checkout gives them.
    assert (repo / "requirements.lock.txt").read_text() == "tinydep==1.0 \\\n    --hash=sha256:00\n"
    assert _git(repo, "status", "--porcelain", "--untracked-files=no") == ""
    # Nothing left to take: the files now hold it.
    assert lock.prepare_ci_lock("origin", repo) is None


def test_with_other_saves_waiting_the_lock_is_a_save_for_the_next_commit(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    from haute._git import commit_save

    _ci_keeps(repo, _managed(repo, tmp_path))
    (repo / "rating.py").write_text("# pipeline, edited\n")
    commit_save(["rating.py"], WORKING, cwd=repo)
    before = _git(repo, "rev-parse", WORKING)

    taken = lock.take_in_ci_lock(_prepared(repo), repo)

    assert taken is not None and taken.state == "saved"
    assert _git(repo, "rev-parse", WORKING) == before
    assert "uv.lock" in _tip_files(repo, LEDGER)
    # A save the next Push finds the files hold already: nothing to take, nothing said.
    assert lock.prepare_ci_lock("origin", repo) is None


def test_a_lock_made_for_other_files_is_not_taken_and_says_why(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    _ci_keeps(repo, _managed(repo, tmp_path))
    (repo / "pyproject.toml").write_bytes(_PYPROJECT.replace("0.1.0", "0.2.0").encode())

    with pytest.raises(CiLockNotTakenError) as raised:
        lock.prepare_ci_lock("origin", repo)

    assert str(raised.value) == lock.OTHER_FILES


def test_files_changed_between_reading_the_lock_and_taking_it_take_nothing(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    _ci_keeps(repo, _managed(repo, tmp_path))
    prepared = _prepared(repo)
    (repo / "pyproject.toml").write_bytes(_PYPROJECT.replace("0.1.0", "0.2.0").encode())
    before = _git(repo, "rev-parse", WORKING)

    assert lock.take_in_ci_lock(prepared, repo) is None
    assert not (repo / "uv.lock").exists()
    assert _git(repo, "rev-parse", WORKING) == before


def test_a_checkout_moved_off_the_working_branch_takes_nothing_and_writes_nothing(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    """A terminal checked out another branch holding the same package files: the take-in
    leaves that branch's files alone, rather than writing them and then having the save
    refuse the checkout (codebase audit A09-9)."""
    _ci_keeps(repo, _managed(repo, tmp_path))
    prepared = _prepared(repo)
    _git(repo, "checkout", "-q", "-b", "elsewhere", WORKING)
    before = _git(repo, "rev-parse", "HEAD")

    assert lock.take_in_ci_lock(prepared, repo) is None
    assert not (repo / "uv.lock").exists()
    assert not (repo / "requirements.lock.txt").exists()
    assert _git(repo, "status", "--porcelain", "--", "uv.lock", "requirements.lock.txt") == ""
    assert _git(repo, "rev-parse", "HEAD") == before


def test_a_remote_copy_moved_while_the_run_was_read_takes_nothing(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    """A fetch by another tab moved the remote's copy of the branch after the prepare half
    read the run: the lock is held to the tip it was read with."""
    _ci_keeps(repo, _managed(repo, tmp_path))
    prepared = _prepared(repo)
    tree = _git(repo, "rev-parse", f"{WORKING}^{{tree}}")
    moved = _git(repo, "commit-tree", tree, "-p", WORKING, "-m", "pushed from elsewhere")
    _git(repo, "update-ref", f"refs/remotes/origin/{WORKING}", moved)
    ledger = _git(repo, "rev-parse", LEDGER)

    assert lock.take_in_ci_lock(prepared, repo) is None
    assert not (repo / "uv.lock").exists()
    assert _git(repo, "rev-parse", LEDGER) == ledger


def test_a_run_whose_commit_the_branch_no_longer_holds_takes_nothing(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    """A tab or a terminal rewrote the working branch while the run was read, so the commit
    that run ran is no longer in its history: the lock is held to that commit."""
    import dataclasses

    _ci_keeps(repo, _managed(repo, tmp_path))
    prepared = _prepared(repo)
    tree = _git(repo, "rev-parse", f"{WORKING}^{{tree}}")
    unrelated = _git(repo, "commit-tree", tree, "-m", "a commit of no branch's")
    ledger = _git(repo, "rev-parse", LEDGER)

    assert lock.take_in_ci_lock(dataclasses.replace(prepared, commit=unrelated), repo) is None
    assert not (repo / "uv.lock").exists()
    assert _git(repo, "rev-parse", LEDGER) == ledger
    # The same lock, held to the commit it was read for, is taken.
    taken = lock.take_in_ci_lock(prepared, repo)
    assert taken is not None and taken.state == "committed"


def test_a_lock_file_linked_to_one_outside_the_project_is_refused_and_left_alone(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    """Codex review R2-1: the take-in writes through the project's path rules, as the
    editor's other writes of project files do, so a ``uv.lock`` that is a hard link to a
    file outside the project is never written through, and nothing is recorded."""
    from haute._artifact_paths import ProjectWriteRefusedError

    _ci_keeps(repo, _managed(repo, tmp_path, old_lock=b"old\n"))
    prepared = _prepared(repo)
    outside = tmp_path / "outside.lock"
    outside.write_bytes(b"old\n")
    (repo / "uv.lock").unlink()
    os.link(outside, repo / "uv.lock")
    ledger = _git(repo, "rev-parse", LEDGER)

    with pytest.raises(ProjectWriteRefusedError, match="uv.lock is a hard link"):
        lock.take_in_ci_lock(prepared, repo)

    assert outside.read_bytes() == b"old\n"
    assert not (repo / "requirements.lock.txt").exists()
    assert _git(repo, "rev-parse", LEDGER) == ledger


def test_a_lock_made_for_the_working_branch_is_not_taken_over_pending_saves(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    """Codex review R2-10: from the working branch, whose save history holds pending saves
    with another pyproject.toml, the key is held to the save history's files, which the save
    is made over: this lock is for other files, and is not taken."""
    from haute._git import commit_save

    _ci_keeps(repo, _managed(repo, tmp_path))
    (repo / "pyproject.toml").write_bytes(_PYPROJECT.replace("0.1.0", "0.2.0").encode())
    commit_save(["pyproject.toml"], WORKING, cwd=repo)
    ledger = _git(repo, "rev-parse", LEDGER)
    _git(repo, "checkout", "-q", WORKING)
    prepared = _prepared(repo)

    assert lock.take_in_ci_lock(prepared, repo) is None

    assert not (repo / "uv.lock").exists()
    assert _git(repo, "rev-parse", LEDGER) == ledger
    assert b"0.2.0" in (repo / "pyproject.toml").read_bytes()


def test_a_save_with_the_index_locked_throughout_puts_the_files_back(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    """Codex review R2-9: another git process holds the index locked for the whole Push, so
    git cannot write the files from the save: the files step fails and the operation is put
    back from its record, the save history and both files as they were, and the next Push
    finds the lock to take in."""
    from haute._git_core import GitError

    _ci_keeps(repo, _managed(repo, tmp_path, old_lock=b"old\n"))
    prepared = _prepared(repo)
    held = repo / ".git" / "index.lock"
    held.write_bytes(b"")

    with pytest.raises(GitError):
        lock.take_in_ci_lock(prepared, repo)

    assert (repo / "uv.lock").read_bytes() == b"old\n"
    assert not (repo / "requirements.lock.txt").exists()
    held.unlink()
    assert _git(repo, "status", "--porcelain", "--", "uv.lock", "requirements.lock.txt") == ""
    assert lock.prepare_ci_lock("origin", repo) is not None


def _recorded_first_then_the_lock(repo: Path, before: str, first_holds: list[str]) -> None:  # noqa: F811
    """The save history: a save of its own recording *first_holds* as they were, then the
    lock's save on it holding the two lock files alone; the working branch at *before*."""
    assert _git(repo, "rev-parse", WORKING) == before
    lock_changed = _git(repo, "diff", "--name-only", f"{LEDGER}^", LEDGER).splitlines()
    assert sorted(lock_changed) == ["requirements.lock.txt", "uv.lock"]
    assert _git(repo, "log", "-1", "--format=%s", f"{LEDGER}^") == "Updated project files"
    first_changed = _git(repo, "diff", "--name-only", f"{LEDGER}^^", f"{LEDGER}^").splitlines()
    assert first_changed == first_holds
    assert _git(repo, "status", "--porcelain", "--untracked-files=no") == ""


def test_a_project_file_in_no_save_yet_is_recorded_first_and_the_lock_waits_as_a_save(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    """Codex review R2-3, second branch review P04-2: the take-in's save changes the two lock
    files alone. A new ``connections.toml`` is recorded first, as a save of its own, as every
    save of the project's own files records them, and the lock after it waits for the
    analyst's Commit: no milestone named for the lock holds another file."""
    _ci_keeps(repo, _managed(repo, tmp_path))
    (repo / "connections.toml").write_bytes(b"[connections]\n")
    before = _git(repo, "rev-parse", WORKING)

    taken = lock.take_in_ci_lock(_prepared(repo), repo)

    assert taken is not None and taken.state == "saved"
    _recorded_first_then_the_lock(repo, before, ["connections.toml"])


def test_a_lock_file_changed_by_hand_is_recorded_first_and_the_lock_waits_as_a_save(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    """A ``uv.lock`` changed by hand, for which CI kept a lock: the hand's change is recorded
    first, so the rewrite loses nothing, and the lock is a save after it."""
    origin = _managed(repo, tmp_path, old_lock=b"old\n")
    (repo / "uv.lock").write_bytes(b"changed by hand\n")
    # CI's lock for the files as they are on disk now.
    _ci_keeps(repo, origin, key=lock.lock_key(lock.disk_blobs(repo)))
    before = _git(repo, "rev-parse", WORKING)

    taken = lock.take_in_ci_lock(_prepared(repo), repo)

    assert taken is not None and taken.state == "saved"
    _recorded_first_then_the_lock(repo, before, ["uv.lock"])
    assert _git(repo, "show", f"{LEDGER}^:uv.lock") == "changed by hand"


def test_a_remote_the_project_has_not_set_up_is_never_fetched_from(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    """Codex review R2-6: Push's lock comes from one of the project's remotes only; a path
    or an address given as the remote's name, which git would fetch from, gives nothing,
    and nothing is fetched."""
    _ci_keeps(repo, _managed(repo, tmp_path))
    # A folder git reads as a repository when given as a remote: no remote of the project's.
    _git(repo, "clone", "-q", "--bare", str(tmp_path / "origin.git"), str(repo / "incoming"))

    assert lock.prepare_ci_lock("incoming", repo) is None
    assert _git(repo, "for-each-ref", "refs/remotes/incoming/") == ""


def test_the_committed_files_are_read_from_a_project_in_a_folder_of_its_repository(
    tmp_path: Path,
) -> None:
    """Codex review R2-5: a project in a folder of its repository keys its lock by its own
    ``pyproject.toml``, read from that folder as the files on disk are, not by one at the
    repository's root."""
    root = tmp_path / "repository"
    project = root / "products" / "motor"
    project.mkdir(parents=True)
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.name", "Test Actuary")
    _git(root, "config", "user.email", "test@example.com")
    (root / "pyproject.toml").write_bytes(b'[project]\nname = "workspace"\n')
    (project / "pyproject.toml").write_bytes(_PYPROJECT.encode())
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "a project in a folder")

    assert lock.head_blobs(project) == lock.disk_blobs(project)
    nested = _git(root, "rev-parse", "HEAD:products/motor/pyproject.toml")
    assert lock.head_blobs(project)[0] == nested


@pytest.mark.parametrize(
    ("setting", "provider"),
    [(False, "github"), (False, "azure-devops"), (True, "gitlab")],
    ids=["the setting off", "the setting off on Azure DevOps", "gitlab"],
)
def test_a_project_whose_ci_keeps_no_lock_reads_no_run_and_starts_none(
    repo: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    setting: bool,
    provider: str,
) -> None:
    def never(*args: object) -> None:
        raise AssertionError("a run was read or started")

    _ci_keeps(repo, _managed(repo, tmp_path, setting=setting, provider=provider))
    monkeypatch.setattr(_ci_lock_run, "run_lock", never)
    monkeypatch.setattr(_azure_lock_run, "run_lock", never)
    monkeypatch.setattr(_azure_lock_run, "lock_run_after_push", never)

    assert lock.prepare_ci_lock("origin", repo) is None
    assert lock.start_ci_lock_run("origin", repo, WORKING, _git(repo, "rev-parse", WORKING)) is None


def test_an_azure_devops_projects_lock_is_read_from_azure_devops_runs(
    repo: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each provider's runs are read its own way and held to the same lock: its key, the
    branch as it was read, the files as one recorded write."""

    def never(*args: object) -> None:
        raise AssertionError("GitHub's runs were read")

    _ci_keeps(repo, _managed(repo, tmp_path, provider="azure-devops"))
    monkeypatch.setattr(_ci_lock_run, "run_lock", never)
    monkeypatch.setattr(_azure_lock_run, "run_lock", _kept_run_lock)

    taken = lock.take_in_ci_lock(_prepared(repo), repo)

    assert taken is not None and taken.state == "committed"
    assert sorted(_tip_files(repo, WORKING)) >= ["haute.toml", "pyproject.toml"]
    assert "uv.lock" in _tip_files(repo, WORKING)


def test_an_azure_devops_project_has_its_run_started_for_the_working_branch(
    repo: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from haute._git_state import write_working_branch
    from haute.schemas import GitPackageLock

    _managed(repo, tmp_path, provider="azure-devops")
    asked: list[tuple[object, ...]] = []
    awaited = GitPackageLock(state="pending", reason="Push started CI's Package lock run.")

    def started(*args: object) -> GitPackageLock:
        asked.append(args)
        return awaited

    monkeypatch.setattr(_azure_lock_run, "lock_run_after_push", started)
    pushed = _git(repo, "rev-parse", WORKING)
    # The clone moves on once the push has landed: the run is of what the Push published.
    (repo / "pyproject.toml").write_text(_PYPROJECT + "# in no push\n")
    _git(repo, "commit", "-q", "-am", "another tab's commit")
    _git(repo, "checkout", "-q", "-b", "elsewhere")
    write_working_branch(repo, "elsewhere")

    assert lock.start_ci_lock_run("origin", repo, WORKING, pushed) == awaited
    assert asked == [("origin", repo, WORKING, pushed)]
    # A folder given as a remote is no remote of the project's.
    assert lock.start_ci_lock_run(str(tmp_path / "origin.git"), repo, WORKING, pushed) is None
    assert len(asked) == 1


def test_a_github_project_starts_no_run_of_its_own(
    repo: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GitHub starts its Package lock run at the push."""

    def never(*args: object) -> None:
        raise AssertionError("a run was started")

    _managed(repo, tmp_path)
    monkeypatch.setattr(_azure_lock_run, "lock_run_after_push", never)

    assert lock.start_ci_lock_run("origin", repo, WORKING, _git(repo, "rev-parse", WORKING)) is None


def test_a_project_naming_no_provider_is_githubs_and_its_lock_is_read(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    """Confirmation round of the second branch review, lock finding 1: ``[ci]`` with the
    setting and no provider, as Have CI make it writes it for a project with no ``[ci]``,
    is GitHub's as every reader of ``[ci]`` reads it, so the lock its run kept is taken,
    not passed over with nothing said."""
    _ci_keeps(repo, _managed(repo, tmp_path, provider=None))

    assert lock.prepare_ci_lock("origin", repo) is not None


def test_a_branch_whose_run_kept_no_lock_takes_nothing(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    _managed(repo, tmp_path)

    assert lock.prepare_ci_lock("origin", repo) is None


def test_a_branch_behind_its_remote_copy_reads_no_run(
    repo: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Its push is refused anyway: Catch up first, then the next Push takes it. The clone
    has not fetched since the colleague pushed, so the prepare half sees it through Push's
    own fetch, and a milestone made first would leave Catch up refusing too."""
    origin = _managed(repo, tmp_path)
    other = tmp_path / "colleague"
    _git(repo, "clone", "-q", "-b", WORKING, str(origin), str(other))
    _git(other, "config", "user.name", "Other")
    _git(other, "config", "user.email", "other@example.com")
    (other / "rating.py").write_text("# a colleague's change\n")
    _git(other, "commit", "-q", "-am", "a colleague's change")
    _git(other, "push", "-q", "origin", WORKING)
    _ci_keeps(repo, origin)
    before = _git(repo, "rev-parse", WORKING)

    assert lock.prepare_ci_lock("origin", repo) is None
    assert _git(repo, "rev-parse", WORKING) == before
    assert not (repo / "uv.lock").exists()


def test_the_key_names_each_file_and_an_absent_one() -> None:
    blobs = ("a" * 40, None, None)

    assert lock.lock_key(blobs) != lock.lock_key(("a" * 40, "b" * 40, None))
    assert lock.lock_key(blobs) == lock.lock_key(list(blobs))


def test_a_project_without_pyproject_takes_nothing(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    _ci_keeps(repo, _managed(repo, tmp_path))
    (repo / "pyproject.toml").unlink()

    assert lock.prepare_ci_lock("origin", repo) is None


# ── Through Push ─────────────────────────────────────────────────────────────


@pytest.fixture
def project(repo: Path, tmp_path: Path) -> Path:  # noqa: F811
    """A GitHub project whose computers bar uv, as the editor keeps it, served."""
    _managed(repo, tmp_path)
    use_project(repo)
    return repo


def _push(client: TestClient, status: int = 200) -> Any:
    res = client.post("/api/git/push", json={"remote": "origin"})
    assert res.status_code == status, res.text
    return res.json()


def _notice(client: TestClient) -> Any:
    return client.get("/api/git/working-branch").json()["lock_notice"]


def _untouched(client: TestClient, root: Path, tips: tuple[str, str]) -> None:
    assert not (root / "uv.lock").exists() and not (root / "requirements.lock.txt").exists()
    assert (_git(root, "rev-parse", WORKING), _git(root, "rev-parse", LEDGER)) == tips
    assert _notice(client) is None


def _tips(root: Path) -> tuple[str, str]:
    return _git(root, "rev-parse", WORKING), _git(root, "rev-parse", LEDGER)


def _a_save_to_push(root: Path) -> None:
    from haute._git import commit_save

    (root / "rating.py").write_text("# pipeline, edited\n")
    commit_save(["rating.py"], WORKING, cwd=root)


def test_push_reports_a_lock_that_could_not_be_read_and_pushes_anyway(
    project: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    unread = "GitHub could not be reached, so the package lock CI made was not read."

    def unreadable(*args: object) -> None:
        raise CiLockNotTakenError(unread)

    monkeypatch.setattr(_ci_lock_run, "run_lock", unreadable)
    _a_save_to_push(project)
    tips = _tips(project)

    answer = _push(client)

    assert answer["package_lock"] == {"state": "not-taken", "reason": unread}
    assert _git(project, "rev-parse", f"origin/{LEDGER}") == tips[1]
    _untouched(client, project, tips)


def test_push_reports_a_lock_made_for_other_files_and_pushes_anyway(
    project: Path, client: TestClient
) -> None:
    from haute._git import commit_save

    _ci_keeps(project, project.parent / "origin.git")
    (project / "pyproject.toml").write_bytes(_PYPROJECT.replace("0.1.0", "0.2.0").encode())
    commit_save(["pyproject.toml"], WORKING, cwd=project)
    tips = _tips(project)

    answer = _push(client)

    assert answer["package_lock"] == {"state": "not-taken", "reason": lock.OTHER_FILES}
    assert _git(project, "rev-parse", f"origin/{LEDGER}") == tips[1]
    _untouched(client, project, tips)


def test_push_reports_a_take_in_refused_and_pushes_anyway(
    project: Path, client: TestClient, tmp_path: Path
) -> None:
    outside = tmp_path / "outside.lock"
    outside.write_bytes(b"outside\n")
    os.link(outside, project / "uv.lock")
    # CI's lock for the files as they are on disk now, the linked uv.lock among them.
    _ci_keeps(project, tmp_path / "origin.git", key=lock.lock_key(lock.disk_blobs(project)))
    _a_save_to_push(project)
    ledger = _git(project, "rev-parse", LEDGER)

    answer = _push(client)

    assert answer["package_lock"]["state"] == "not-taken"
    assert "uv.lock is a hard link" in answer["package_lock"]["reason"]
    assert _git(project, "rev-parse", f"origin/{LEDGER}") == ledger
    assert outside.read_bytes() == b"outside\n"
    assert not (project / "requirements.lock.txt").exists()


def test_a_push_that_fails_after_the_take_in_still_announces_it(
    project: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Second branch review P06-2: the take-in changed the files and the history, so its
    tabs are told and the lock notice raised, though the push then failed and its response
    ran no background task."""
    from haute._event_bus import default_bus
    from haute._git_core import GitRemoteUnavailableError

    _ci_keeps(project, project.parent / "origin.git")
    published: list[tuple[str, object]] = []

    def fails(*args: object) -> None:
        raise GitRemoteUnavailableError("Could not refresh 'origin'.")

    monkeypatch.setattr("haute.routes.git.push_with_ci_secrets", fails)
    heard = [
        default_bus.subscribe(topic, lambda data, topic=topic: published.append((topic, data)))
        for topic in ("git.tree.changed", "git.branch.changed")
    ]
    try:
        _push(client, 400)
    finally:
        for stop in heard:
            stop()

    assert [topic for topic, _ in published].count("git.tree.changed") == 1
    assert ("git.branch.changed", {"lock_notice": True}) in published
    assert _notice(client) == {"state": "changed", "detail": None}
    assert _git(project, "log", "-1", "--format=%s", WORKING) == "Lock the project's packages"


def test_a_fetch_that_fails_is_said_and_the_push_goes_ahead(
    project: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Confirmation round of the second branch review, lock finding 2 (X4-5): the prepare
    half's fetch failing, though the push then goes through, is said in the fetch's own
    words rather than read as nothing to take, and the lock files stay as they were."""
    from haute._git_core import GitRemoteUnavailableError

    _ci_keeps(project, project.parent / "origin.git")
    tips = _tips(project)
    failure = GitRemoteUnavailableError("Could not refresh 'origin': it did not answer.")
    monkeypatch.setattr(lock, "_fetch_refs", lambda *args, **kwargs: failure)

    answer = _push(client)

    assert answer["package_lock"] == {"state": "not-taken", "reason": str(failure)}
    assert WORKING in answer["pushed_refs"]
    _untouched(client, project, tips)


def test_a_milestone_refused_after_the_save_leaves_the_lock_a_save(
    project: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from haute._git_core import GitDomainError

    def refused(*args: object, **kwargs: object) -> None:
        raise GitDomainError("The milestone was refused.")

    _ci_keeps(project, project.parent / "origin.git")
    before = _git(project, "rev-parse", WORKING)
    monkeypatch.setattr(lock, "merge_to_working", refused)

    answer = _push(client)

    assert answer["package_lock"] == {"state": "saved", "reason": None}
    assert _git(project, "rev-parse", WORKING) == before
    assert "requirements.lock.txt" in _tip_files(project, LEDGER)


def test_a_working_branch_switched_while_the_run_was_read_takes_nothing(
    project: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tab switched the project to another branch holding the same three files while the
    run was read: the lock was read for the branch it left, so nothing is written, saved or
    noticed."""
    from haute._git import set_working_branch

    other = "pricing-other"
    _git(project, "branch", other, WORKING)
    # The other branch is on the remote at the same commit: only the branch the lock was
    # read for tells the two apart.
    _git(project, "push", "-q", "origin", other)
    _ci_keeps(project, project.parent / "origin.git")

    def switches_while_read(remote_url: str, working: str, project_root: Path) -> RunLock | None:
        kept = _kept_run_lock(remote_url, working, project_root)
        set_working_branch(other, project, cwd=project)
        return kept

    monkeypatch.setattr(_ci_lock_run, "run_lock", switches_while_read)
    tips = {branch: _git(project, "rev-parse", branch) for branch in (WORKING, LEDGER, other)}

    answer = _push(client)

    assert answer["package_lock"] is None
    assert {branch: _git(project, "rev-parse", branch) for branch in tips} == tips
    assert not (project / "uv.lock").exists()
    assert not (project / "requirements.lock.txt").exists()
    assert _notice(client) is None


def test_a_defect_reading_the_run_propagates(
    project: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failure that is no reading's is Haute's own: the Push fails loudly rather than
    reading it as nothing to take, and publishes nothing."""

    def defect(*args: object) -> None:
        raise KeyError("workflow_runs")

    monkeypatch.setattr(_ci_lock_run, "run_lock", defect)
    _a_save_to_push(project)
    published = _git(project, "ls-remote", "origin")

    _push(client, 500)

    assert _git(project, "ls-remote", "origin") == published


def test_a_correctly_named_tag_on_the_remote_is_never_taken(
    project: Path,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    github: GitHub,  # noqa: F811
    sign_in: SignIn,  # noqa: F811
) -> None:
    """Second branch review P04-1, the original attack: anyone allowed to push a tag pushed
    ``haute-lock/<key>``, named for the project's files, holding a lock of their making. Push
    reads a run's lock alone, through GitHub's API, which holds no run: nothing changes."""
    origin = tmp_path / "origin.git"
    planted = tmp_path / "planted"
    _git(project, "clone", "-q", "-b", WORKING, str(origin), str(planted))
    for name, content in _MADE.items():
        (planted / name).write_bytes(content)
    key = lock.lock_key(lock.head_blobs(planted))
    _git(planted, "add", *_MADE)
    _git(planted, "-c", "user.name=M", "-c", "user.email=m@example.com", "commit", "-qm", "x")
    _git(planted, "push", "-q", "origin", f"HEAD:refs/tags/haute-lock/{key}")
    # The real reader, against a GitHub whose Package lock workflow never ran.
    monkeypatch.setattr(_ci_lock_run, "run_lock", _REAL_RUN_LOCK)
    on_github(monkeypatch)
    tips = _tips(project)

    answer = _push(client)

    assert answer["package_lock"] is None
    assert [path for _host, path, _ in github.requests if path.endswith("/runs")]
    assert sign_in.asked
    _untouched(client, project, tips)


# ── Through Push, on Azure DevOps ────────────────────────────────────────────


@pytest.fixture
def azure_project(repo: Path, tmp_path: Path) -> Path:  # noqa: F811
    """An Azure DevOps project whose computers bar uv, as the editor keeps it, served."""
    _managed(repo, tmp_path, provider="azure-devops")
    use_project(repo)
    return repo


def test_push_on_azure_devops_starts_the_run_once_it_has_landed_and_says_so(
    azure_project: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No push starts a run for a working branch there, so the Push does, of what it sent."""
    from haute.schemas import GitPackageLock

    started = "Push started CI's Package lock run (run 9 of acme/Pricing Models/motor)."
    landed: list[bool] = []

    def after_push(remote: str, root: Path, working: str, tip: str) -> GitPackageLock:
        assert (remote, root, working) == ("origin", azure_project, WORKING)
        landed.append(
            _git(root, "rev-parse", f"origin/{LEDGER}") == _git(root, "rev-parse", LEDGER)
            and tip == _git(root, "rev-parse", f"origin/{WORKING}")
        )
        return GitPackageLock(state="pending", reason=started)

    monkeypatch.setattr(_azure_lock_run, "run_lock", lambda *args: None)
    monkeypatch.setattr(_azure_lock_run, "lock_run_after_push", after_push)
    _a_save_to_push(azure_project)

    answer = _push(client)

    assert answer["package_lock"] == {"state": "pending", "reason": started}
    assert landed == [True]


def test_a_lock_brought_in_is_what_push_says_and_the_run_that_checks_it_is_started_unsaid(
    azure_project: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from haute.schemas import GitPackageLock

    _ci_keeps(azure_project, azure_project.parent / "origin.git")
    runs: list[str] = []

    def after_push(remote: str, root: Path, working: str, tip: str) -> GitPackageLock:
        # Of the commit that holds the lock just brought in.
        runs.append(_git(root, "log", "-1", "--format=%s", tip))
        return GitPackageLock(state="pending", reason="Push started CI's Package lock run.")

    monkeypatch.setattr(_azure_lock_run, "run_lock", _kept_run_lock)
    monkeypatch.setattr(_azure_lock_run, "lock_run_after_push", after_push)

    answer = _push(client)

    assert answer["package_lock"]["state"] == "committed"
    assert runs == ["Lock the project's packages"]


def test_a_run_that_could_not_be_started_is_said_and_the_push_stands(
    azure_project: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unreadable(*args: object) -> None:
        raise GitError("fatal: bad object in /home/analyst/pricing")

    monkeypatch.setattr(_azure_lock_run, "run_lock", lambda *args: None)
    monkeypatch.setattr(_azure_lock_run, "lock_run_after_push", unreadable)
    _a_save_to_push(azure_project)
    tips = _tips(azure_project)

    answer = _push(client)

    lock_said = answer["package_lock"]
    assert lock_said["state"] == "not-taken"
    assert "CI's Package lock run was not started" in lock_said["reason"]
    # Git's own words, which may hold paths, stay in the log.
    assert "/home/analyst" not in lock_said["reason"]
    assert _git(azure_project, "rev-parse", f"origin/{LEDGER}") == tips[1]


def test_a_push_refused_starts_no_run(
    azure_project: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def never(*args: object) -> None:
        raise AssertionError("a run was started for a push that did not land")

    monkeypatch.setattr(_azure_lock_run, "run_lock", lambda *args: None)
    monkeypatch.setattr(_azure_lock_run, "lock_run_after_push", never)
    # The remote's working branch moves on, so the push is refused.
    other = azure_project.parent / "other"
    _git(
        azure_project,
        "clone",
        "-q",
        "-b",
        WORKING,
        str(azure_project.parent / "origin.git"),
        str(other),
    )
    _git(other, "config", "user.name", "Another Actuary")
    _git(other, "config", "user.email", "another@example.com")
    _git(other, "commit", "-q", "--allow-empty", "-m", "someone else's commit")
    _git(other, "push", "-q", "origin", WORKING)
    _a_save_to_push(azure_project)

    _push(client, status=409)
