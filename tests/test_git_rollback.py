"""Failure-path tests for the v1 git engine that the recorded-operation tests do
not cover: the branch-away user-facing guard refusals, and the atomic-push /
fast-forward error raises. A failure part-way through an operation, and its put-back,
is tested per step in ``tests/test_git_operations.py``.

The fixtures, helpers and tmp-repo conventions mirror the git engine tests
(``tests/_git_engine_helpers.py``).
"""

import subprocess
from pathlib import Path

import pytest

from haute._git import (
    GitDomainError,
    branch_away,
    commit_save,
    push_working_pair,
    resolve_ledger,
)

WORKING = "pricing-dev"
LEDGER = "pricing-dev-save"


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True)
    return result.stdout.strip()


def _write_and_save(
    repo: Path, working: str, files: dict[str, str], message: str | None = None
) -> str | None:
    for rel, content in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    return commit_save(list(files), working, cwd=repo, message=message)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "pipeline_repo"
    root.mkdir()
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.name", "Test Actuary")
    _git(root, "config", "user.email", "test@example.com")
    (root / "rating.py").write_text("# pipeline\n")
    _git(root, "add", "rating.py")
    _git(root, "commit", "-m", "initial pipeline")
    _git(root, "checkout", "-b", WORKING)
    return root


class TestBranchAwayGuards:
    """branch_away user-facing guard refusals: detached HEAD (viewing history) and no
    working branch are refused before any ref is touched. A file changed outside Haute is
    named once the remote is read (tests/test_git_working_tree.py::TestFilesChangedOutsideHaute)."""

    def _setup_pair_with_remote(self, repo: Path, tmp_path: Path) -> None:
        from haute._git_state import write_working_branch

        resolve_ledger(WORKING, cwd=repo)
        write_working_branch(repo, WORKING)
        bare = tmp_path / "origin.git"
        _git(repo, "init", "--bare", str(bare))
        _git(repo, "remote", "add", "origin", str(bare))

    def test_refuses_on_detached_head(self, repo: Path, tmp_path: Path) -> None:
        self._setup_pair_with_remote(repo, tmp_path)
        # Detach HEAD: simulate "viewing history" — HEAD is no longer on the ledger.
        _git(repo, "checkout", "--detach", LEDGER)
        with pytest.raises(GitDomainError, match="viewing history"):
            branch_away("origin", repo, cwd=repo)

    def test_refuses_when_no_working_branch(self, repo: Path, tmp_path: Path) -> None:
        bare = tmp_path / "origin.git"
        _git(repo, "init", "--bare", str(bare))
        _git(repo, "remote", "add", "origin", str(bare))
        # No working-branch state recorded.
        with pytest.raises(GitDomainError, match="No working branch is set"):
            branch_away("origin", repo, cwd=repo)


class TestPushAndFastForwardRaises:
    """The atomic-push non-FF-vs-other raise and the fast-forward CAS ref-resolve
    failure: error paths that don't surface a structured fork."""

    def _setup_pair(self, repo: Path) -> None:
        from haute._git_state import write_working_branch

        resolve_ledger(WORKING, cwd=repo)
        write_working_branch(repo, WORKING)

    def test_push_transport_failure_answers_the_refresh_message(
        self, repo: Path, tmp_path: Path
    ) -> None:
        # A remote whose URL points nowhere fails with a transport error (NOT a
        # non-fast-forward rejection), so push_working_pair says it could not reach
        # the remote, in Catch up's words, rather than raising the structured rejection.
        from haute._git import GitRemoteUnavailableError

        self._setup_pair(repo)
        _git(repo, "remote", "add", "origin", str(tmp_path / "does-not-exist.git"))
        with pytest.raises(GitRemoteUnavailableError) as exc:
            push_working_pair("origin", repo, cwd=repo)
        assert str(exc.value) == (
            "Could not refresh 'origin'. Check your connection or credentials and try again."
        )
