"""CI keeps the package lock of a project whose computers bar uv (specs/pipeline-config, `[ci]
requirements_lock`; specs/git-integration, The package lock CI made).

Only uv writes ``uv.lock``, and in such a project the one place uv runs is CI. Ralph
(2026-12-12): "There shouldn't be any files users have to make manually outside the editor,
nor any additional terminal commands." So CI makes ``uv.lock`` and ``requirements.lock.txt``
and publishes them as a tag named for the committed files they were made for, and the
editor's Push brings them in.

CI's half runs the real uv, offline, on a project with one dependency from a wheel made for
it; the editor's half needs no uv, since CI's lock is published by hand here through the same
function CI calls.
"""

from __future__ import annotations

import base64
import hashlib
import os
import zipfile
from pathlib import Path

import pytest

from haute import _git_package_lock as lock
from haute._package_lock import PUBLISH_NEEDS, PackageLockError, check_lock
from tests._git_engine_helpers import WORKING, _git, repo  # noqa: F401 - the fixture

_PYPROJECT = (
    '[project]\nname = "pricing"\nversion = "0.1.0"\nrequires-python = ">=3.11"\n'
    'dependencies = ["tinydep"]\n\n[tool.uv]\nno-index = true\nfind-links = ["wheels"]\n'
)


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


def _tags(checkout: Path) -> list[str]:
    listed = _git(checkout, "ls-remote", "origin", "refs/tags/haute-lock/*")
    return [line.split("\t")[1] for line in listed.splitlines() if line]


def _check(checkout: Path, provider: str = "azure-devops") -> tuple[bool, str]:
    said: list[str] = []
    passed = check_lock(checkout, said.append, provider=provider)
    return passed, "\n".join(said)


# ── CI's half ────────────────────────────────────────────────────────────────


def test_a_commit_without_a_lock_has_one_made_and_published_for_it(checkout: Path) -> None:
    key = lock.lock_key(lock.head_blobs(checkout))

    passed, said = _check(checkout)

    assert not passed
    assert _tags(checkout) == [lock.lock_tag(key)]
    # The tag holds the two files CI made, and nothing else.
    tag = lock.lock_tag(key)
    _git(checkout, "fetch", "-q", "origin", f"{tag}:{tag}")
    assert _git(checkout, "ls-tree", "--name-only", tag).splitlines() == [
        "requirements.lock.txt",
        "uv.lock",
    ]
    for name in lock.LOCK_FILES:
        assert _git(checkout, "rev-parse", f"{tag}:{name}") == _git(
            checkout, "hash-object", "--", name
        )
    assert "tinydep==1.0" in (checkout / "requirements.lock.txt").read_text(encoding="utf-8")
    assert "Press Push in Haute's editor" in said


def test_a_second_run_for_the_same_commit_publishes_nothing_more(checkout: Path) -> None:
    _check(checkout)

    passed, said = _check(checkout)

    assert not passed
    assert len(_tags(checkout)) == 1
    assert "Press Push in Haute's editor" in said


def test_a_commit_holding_the_lock_it_would_make_passes_and_publishes_nothing(
    checkout: Path,
) -> None:
    _check(checkout)
    _git(checkout, "add", *lock.LOCK_FILES)
    _git(checkout, "commit", "-q", "-m", "the lock CI made")
    before = _tags(checkout)

    passed, said = _check(checkout)

    assert passed
    assert _tags(checkout) == before
    assert "match pyproject.toml" in said


def test_an_export_that_lags_its_lock_is_published_again(checkout: Path) -> None:
    _check(checkout)
    (checkout / "requirements.lock.txt").write_bytes(b"polars==1.0.0\n")
    _git(checkout, "add", *lock.LOCK_FILES)
    _git(checkout, "commit", "-q", "-m", "an old export")

    passed, _ = _check(checkout)

    assert not passed
    key = lock.lock_key(lock.head_blobs(checkout))
    assert lock.lock_tag(key) in _tags(checkout)


@pytest.mark.parametrize("provider", sorted(PUBLISH_NEEDS))
def test_a_remote_that_refuses_the_tag_is_named_with_what_to_set(
    checkout: Path, tmp_path: Path, provider: str
) -> None:
    hook = tmp_path / "origin.git" / "hooks" / "pre-receive"
    hook.write_bytes(b"#!/bin/sh\necho 'refused by the policy' >&2\nexit 1\n")
    hook.chmod(0o755)

    passed, said = _check(checkout, provider)

    assert not passed
    assert _tags(checkout) == []
    assert "refused by the policy" in said
    assert PUBLISH_NEEDS[provider] in said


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
    assert _tags(checkout) == []


# ── The editor's half ────────────────────────────────────────────────────────


def _managed(
    repo: Path,  # noqa: F811
    tmp_path: Path,
    *,
    setting: bool = True,
    old_lock: bytes | None = None,
) -> Path:
    """*repo* as the editor keeps it: a project made with pip, its working pair, pushed to a
    bare ``origin``; with *old_lock*, a ``uv.lock`` holding it committed too. Returns the
    remote."""
    from haute._git import push_working_pair, resolve_ledger
    from haute._git_state import write_working_branch

    ci = '[ci]\nprovider = "azure-devops"\n' + ("requirements_lock = true\n" if setting else "")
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


def _ci_publishes(repo: Path, tmp_path: Path, files: dict[str, bytes] | None = None) -> str:  # noqa: F811
    """What CI does for the commit *repo* pushed: its own clone, the two files made, the lock
    published for that commit. Returns the key."""
    clone = tmp_path / "ci"
    _git(repo, "clone", "-q", "-b", WORKING, str(tmp_path / "origin.git"), str(clone))
    made = files or {
        "uv.lock": b'version = 1\n[[package]]\nname = "tinydep"\nversion = "1.0"\n',
        "requirements.lock.txt": b"tinydep==1.0 \\\n    --hash=sha256:00\n",
    }
    for name, content in made.items():
        (clone / name).write_bytes(content)
    key = lock.lock_key(lock.head_blobs(clone))
    assert lock.publish_lock(clone, key) is True
    return key


def _tip_files(repo: Path, ref: str) -> list[str]:  # noqa: F811
    return _git(repo, "ls-tree", "--name-only", ref).splitlines()


def test_push_brings_in_the_lock_ci_made_and_commits_it_on_its_own(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    _managed(repo, tmp_path)
    _ci_publishes(repo, tmp_path)
    before = _git(repo, "rev-parse", WORKING)

    published = lock.prepare_published_lock("origin", repo)
    assert published is not None
    taken = lock.take_in_published_lock(published, repo)

    assert taken is not None and taken.state == "committed"
    tip = _git(repo, "rev-parse", WORKING)
    assert _git(repo, "rev-parse", f"{tip}^1") == before
    assert _git(repo, "log", "-1", "--format=%s", WORKING) == "Lock the project's packages"
    assert {"uv.lock", "requirements.lock.txt"} <= set(_tip_files(repo, WORKING))
    # The milestone holds the lock and nothing else that was not there.
    changed = _git(repo, "diff", "--name-only", before, WORKING).splitlines()
    assert sorted(changed) == ["requirements.lock.txt", "uv.lock"]
    assert (
        repo / "requirements.lock.txt"
    ).read_bytes() == b"tinydep==1.0 \\\n    --hash=sha256:00\n"
    # Nothing left to take: the files now hold it.
    assert lock.prepare_published_lock("origin", repo) is None


def test_with_other_saves_waiting_the_lock_is_a_save_for_the_next_commit(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    from haute._git import commit_save

    _managed(repo, tmp_path)
    _ci_publishes(repo, tmp_path)
    (repo / "rating.py").write_text("# pipeline, edited\n")
    commit_save(["rating.py"], WORKING, cwd=repo)
    before = _git(repo, "rev-parse", WORKING)

    published = lock.prepare_published_lock("origin", repo)
    assert published is not None
    taken = lock.take_in_published_lock(published, repo)

    assert taken is not None and taken.state == "saved"
    assert _git(repo, "rev-parse", WORKING) == before
    assert "uv.lock" in _tip_files(repo, f"{WORKING}-save")


def test_a_lock_made_for_other_files_is_not_taken(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    _managed(repo, tmp_path)
    _ci_publishes(repo, tmp_path)
    (repo / "pyproject.toml").write_bytes(_PYPROJECT.replace("0.1.0", "0.2.0").encode())

    assert lock.prepare_published_lock("origin", repo) is None


def test_files_changed_between_reading_the_lock_and_taking_it_take_nothing(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    _managed(repo, tmp_path)
    _ci_publishes(repo, tmp_path)
    published = lock.prepare_published_lock("origin", repo)
    assert published is not None
    (repo / "pyproject.toml").write_bytes(_PYPROJECT.replace("0.1.0", "0.2.0").encode())
    before = _git(repo, "rev-parse", WORKING)

    assert lock.take_in_published_lock(published, repo) is None
    assert not (repo / "uv.lock").exists()
    assert _git(repo, "rev-parse", WORKING) == before


def test_a_checkout_moved_off_the_working_branch_takes_nothing_and_writes_nothing(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    """A terminal checked out another branch holding the same package files: the take-in
    leaves that branch's files alone, rather than writing them and then having the save
    refuse the checkout (codebase audit A09-9)."""
    _managed(repo, tmp_path)
    _ci_publishes(repo, tmp_path)
    published = lock.prepare_published_lock("origin", repo)
    assert published is not None
    _git(repo, "checkout", "-q", "-b", "elsewhere", WORKING)
    before = _git(repo, "rev-parse", "HEAD")

    assert lock.take_in_published_lock(published, repo) is None
    assert not (repo / "uv.lock").exists()
    assert not (repo / "requirements.lock.txt").exists()
    assert _git(repo, "status", "--porcelain", "--", "uv.lock", "requirements.lock.txt") == ""
    assert _git(repo, "rev-parse", "HEAD") == before


def test_a_lock_file_linked_to_one_outside_the_project_is_refused_and_left_alone(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    """Codex review R2-1: the take-in writes through the project's path rules, as the
    editor's other writes of project files do, so a ``uv.lock`` that is a hard link to a
    file outside the project is never written through, and nothing is recorded."""
    from haute._artifact_paths import ProjectWriteRefusedError

    _managed(repo, tmp_path, old_lock=b"old\n")
    _ci_publishes(repo, tmp_path)
    published = lock.prepare_published_lock("origin", repo)
    assert published is not None
    outside = tmp_path / "outside.lock"
    outside.write_bytes(b"old\n")
    (repo / "uv.lock").unlink()
    os.link(outside, repo / "uv.lock")
    ledger = _git(repo, "rev-parse", f"{WORKING}-save")

    with pytest.raises(ProjectWriteRefusedError, match="uv.lock is a hard link"):
        lock.take_in_published_lock(published, repo)

    assert outside.read_bytes() == b"old\n"
    assert not (repo / "requirements.lock.txt").exists()
    assert _git(repo, "rev-parse", f"{WORKING}-save") == ledger


def test_a_save_that_fails_before_its_commit_puts_back_the_files_and_the_index(
    repo: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Codex review R2-2 and R2-8: the real save stages the two files, then its commit fails
    (another git process holds the branch's ref lock): the files on disk and the index entries
    it staged are put back, so nothing of the attempt waits for a later commit to take, and
    the next Push finds the lock it has to take in."""
    from haute import _git_transactions
    from haute._git_core import GitError

    _managed(repo, tmp_path, old_lock=b"old\n")
    _ci_publishes(repo, tmp_path)
    published = lock.prepare_published_lock("origin", repo)
    assert published is not None
    head = _git(repo, "rev-parse", "HEAD")

    def refuses(*_args: object, **_kwargs: object) -> None:
        raise GitError("cannot lock ref 'refs/heads/pricing-dev-save'")

    monkeypatch.setattr(_git_transactions, "_commit_staged_paths", refuses)

    with pytest.raises(GitError):
        lock.take_in_published_lock(published, repo)

    assert (repo / "uv.lock").read_bytes() == b"old\n"
    assert not (repo / "requirements.lock.txt").exists()
    assert _git(repo, "rev-parse", "HEAD") == head
    assert _git(repo, "status", "--porcelain", "--", "uv.lock", "requirements.lock.txt") == ""
    monkeypatch.undo()
    assert lock.prepare_published_lock("origin", repo) is not None


def test_a_failed_save_from_the_working_branch_puts_the_files_back_too(
    repo: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Codex review R2-8, third round: the save checks out its save history first. From the
    working branch after a milestone (the save history another commit with the same files),
    that checkout moved HEAD, which was taken for a commit that landed, so nothing was put
    back. Whether the save landed is read from the save history's own tip."""
    from haute import _git_transactions
    from haute._git import commit_save, merge_to_working, push_working_pair
    from haute._git_core import GitError

    _managed(repo, tmp_path, old_lock=b"old\n")
    (repo / "rating.py").write_text("# pipeline, edited\n")
    commit_save(["rating.py"], WORKING, cwd=repo)
    merge_to_working(WORKING, "a milestone", cwd=repo)
    push_working_pair("origin", repo, cwd=repo)
    _git(repo, "checkout", "-q", WORKING)
    assert _git(repo, "rev-parse", WORKING) != _git(repo, "rev-parse", f"{WORKING}-save")
    _ci_publishes(repo, tmp_path)
    published = lock.prepare_published_lock("origin", repo)
    assert published is not None

    def refuses(*_args: object, **_kwargs: object) -> None:
        raise GitError("cannot lock ref 'refs/heads/pricing-dev-save'")

    monkeypatch.setattr(_git_transactions, "_commit_staged_paths", refuses)

    with pytest.raises(GitError):
        lock.take_in_published_lock(published, repo)

    assert (repo / "uv.lock").read_bytes() == b"old\n"
    assert not (repo / "requirements.lock.txt").exists()
    assert _git(repo, "status", "--porcelain", "--", "uv.lock", "requirements.lock.txt") == ""


def test_a_lock_made_for_the_working_branch_is_not_taken_over_pending_saves(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    """Codex review R2-10: from the working branch, whose save history holds pending saves
    with another pyproject.toml, the key was held to the working branch's files and the save
    then checked the save history out, so the lock made for the old requirements was saved
    beside the new ones. The save history is checked out first, and the key is held to its
    files: this lock is for other files, and is not taken."""
    from haute._git import commit_save

    _managed(repo, tmp_path)
    _ci_publishes(repo, tmp_path)
    (repo / "pyproject.toml").write_bytes(_PYPROJECT.replace("0.1.0", "0.2.0").encode())
    commit_save(["pyproject.toml"], WORKING, cwd=repo)
    ledger = _git(repo, "rev-parse", f"{WORKING}-save")
    _git(repo, "checkout", "-q", WORKING)
    published = lock.prepare_published_lock("origin", repo)
    assert published is not None

    assert lock.take_in_published_lock(published, repo) is None

    assert not (repo / "uv.lock").exists()
    assert _git(repo, "rev-parse", f"{WORKING}-save") == ledger
    assert b"0.2.0" in (repo / "pyproject.toml").read_bytes()


def test_a_save_with_the_index_locked_throughout_puts_the_files_back(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    """Codex review R2-9: another git process holds the index locked for the whole Push, so
    the save cannot stage, and putting the index back could not write it either; that no
    longer stops the files being put back, and an index the attempt never changed is not
    written at all."""
    from haute._git_core import GitError

    _managed(repo, tmp_path, old_lock=b"old\n")
    _ci_publishes(repo, tmp_path)
    published = lock.prepare_published_lock("origin", repo)
    assert published is not None
    held = repo / ".git" / "index.lock"
    held.write_bytes(b"")

    with pytest.raises(GitError):
        lock.take_in_published_lock(published, repo)

    assert (repo / "uv.lock").read_bytes() == b"old\n"
    assert not (repo / "requirements.lock.txt").exists()
    held.unlink()
    assert _git(repo, "status", "--porcelain", "--", "uv.lock", "requirements.lock.txt") == ""
    assert lock.prepare_published_lock("origin", repo) is not None


def test_a_save_that_fails_after_its_commit_leaves_the_files_it_recorded(
    repo: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Codex review R2-8: a save that fails after its commit landed (its check that every path
    was recorded) has recorded the files, so they stay as written, and the error is raised."""
    from haute import _git_transactions
    from haute._git_core import GitError

    _managed(repo, tmp_path, old_lock=b"old\n")
    _ci_publishes(repo, tmp_path)
    published = lock.prepare_published_lock("origin", repo)
    assert published is not None

    def refuses(*_args: object, **_kwargs: object) -> None:
        raise GitError("a path is still unrecorded")

    monkeypatch.setattr(_git_transactions, "_refuse_unrecorded", refuses)

    with pytest.raises(GitError):
        lock.take_in_published_lock(published, repo)

    tip = f"{WORKING}-save"
    for name in lock.LOCK_FILES:
        assert _git(repo, "rev-parse", f"{tip}:{name}") == _git(repo, "hash-object", "--", name)


def test_a_new_project_file_the_save_takes_leaves_the_lock_for_the_next_commit(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    """Codex review R2-3: the take-in's save takes every new project file, as every save
    does, so a milestone named for the lock is made only when the save holds the lock
    alone; one holding a new ``connections.toml`` too waits for the analyst's Commit."""
    _managed(repo, tmp_path)
    _ci_publishes(repo, tmp_path)
    (repo / "connections.toml").write_bytes(b"[connections]\n")
    before = _git(repo, "rev-parse", WORKING)

    published = lock.prepare_published_lock("origin", repo)
    assert published is not None
    taken = lock.take_in_published_lock(published, repo)

    assert taken is not None and taken.state == "saved"
    assert _git(repo, "rev-parse", WORKING) == before
    assert {"uv.lock", "connections.toml"} <= set(_tip_files(repo, f"{WORKING}-save"))


def test_a_remote_the_project_has_not_set_up_is_never_fetched_from(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    """Codex review R2-6: Push's lock comes from one of the project's remotes only; a path
    or an address given as the remote's name, which git would fetch from, gives nothing,
    and nothing is fetched."""
    _managed(repo, tmp_path)
    _ci_publishes(repo, tmp_path)
    # A folder git reads as a repository when given as a remote: no remote of the project's.
    _git(repo, "clone", "-q", "--bare", str(tmp_path / "origin.git"), str(repo / "incoming"))

    assert lock.prepare_published_lock("incoming", repo) is None
    assert _git(repo, "for-each-ref", "refs/remotes/haute-lock/", "refs/remotes/incoming/") == ""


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


def test_a_project_whose_computers_have_uv_takes_nothing(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    _managed(repo, tmp_path, setting=False)
    _ci_publishes(repo, tmp_path)

    assert lock.prepare_published_lock("origin", repo) is None


def test_a_remote_with_no_lock_for_the_files_gives_nothing(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    _managed(repo, tmp_path)

    assert lock.prepare_published_lock("origin", repo) is None


def test_a_branch_behind_its_remote_copy_takes_nothing(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    """Its push is refused anyway: Catch up first, then the next Push takes it. The clone
    has not fetched since the colleague pushed, so the take-in sees it through Push's own
    fetch: a milestone made first would leave Catch up refusing too."""
    _managed(repo, tmp_path)
    _ci_publishes(repo, tmp_path)
    other = tmp_path / "colleague"
    _git(repo, "clone", "-q", "-b", WORKING, str(tmp_path / "origin.git"), str(other))
    _git(other, "config", "user.name", "Other")
    _git(other, "config", "user.email", "other@example.com")
    (other / "rating.py").write_text("# a colleague's change\n")
    _git(other, "commit", "-q", "-am", "a colleague's change")
    _git(other, "push", "-q", "origin", WORKING)
    published = lock.prepare_published_lock("origin", repo)
    assert published is not None
    before = _git(repo, "rev-parse", WORKING)

    assert lock.take_in_published_lock(published, repo) is None
    assert _git(repo, "rev-parse", WORKING) == before
    assert not (repo / "uv.lock").exists()


def test_the_fetched_lock_is_no_teammates_branch(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    from haute._git import remote_branches

    _managed(repo, tmp_path)
    _ci_publishes(repo, tmp_path)
    assert lock.prepare_published_lock("origin", repo) is not None

    assert remote_branches(cwd=repo) == []


def test_the_key_names_each_file_and_an_absent_one() -> None:
    blobs = ("a" * 40, None, None)

    assert lock.lock_key(blobs) != lock.lock_key(("a" * 40, "b" * 40, None))
    assert lock.lock_key(blobs) == lock.lock_key(list(blobs))
    assert lock.lock_tag(lock.lock_key(blobs)).startswith("refs/tags/haute-lock/")
    assert lock.lock_tag("k").rsplit("/", 1)[1] == "k"


def test_a_commit_without_pyproject_has_nothing_to_lock(checkout: Path) -> None:
    _git(checkout, "rm", "-q", "pyproject.toml")
    _git(checkout, "commit", "-q", "-m", "no pyproject")

    with pytest.raises(PackageLockError, match="no pyproject.toml"):
        _check(checkout)


def test_a_project_without_pyproject_takes_nothing(
    repo: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    _managed(repo, tmp_path)
    (repo / "pyproject.toml").unlink()

    assert lock.prepare_published_lock("origin", repo) is None


def test_a_remote_that_does_not_answer_in_time_is_a_refusal_in_words(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def hangs(*args: object, **kwargs: object) -> object:
        raise TimeoutError("git ls-remote ran past its deadline")

    monkeypatch.setattr(lock, "_run_git_process", hangs)

    with pytest.raises(lock.PublishRefusedError, match="did not finish reaching the remote"):
        lock.publish_lock(checkout, "k")
