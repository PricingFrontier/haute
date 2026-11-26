"""Teammates' branches: listed from the tracking refs, refreshed, and opened as the clone's
working branch, over a bare remote with two clones (specs/git-integration "Teammates'
branches", "Opening a teammate's branch")."""

from __future__ import annotations

from pathlib import Path

import pytest

import haute._git_operation as git_operation
import haute._git_remote as git_remote
from haute._git import (
    GitDomainError,
    GitPushRejectedError,
    GitRemoteUnavailableError,
    GitUnrecordedFilesError,
    branch_away,
    commit_milestone,
    commit_save,
    create_working_branch,
    fast_forward_pair,
    open_remote_branch,
    prepare_from_default,
    prepare_open_remote_branch,
    push_working_pair,
    refresh_remotes,
    remote_branches,
    set_working_branch,
    working_branches,
)
from haute._git_state import read_pushed_shas, read_working_branch
from tests._git_helpers import git_run, init_repo

BRANCH = "alice-rates"
LEDGER = f"{BRANCH}-save"


def _identity(repo: Path, name: str) -> None:
    git_run(repo, "config", "user.name", name)
    git_run(repo, "config", "user.email", f"{name.lower()}@example.com")


def _save(repo: Path, branch: str, name: str, text: str) -> str:
    (repo / name).write_text(text, encoding="utf-8")
    sha = commit_save([name], branch, cwd=repo)
    assert sha is not None
    return sha


@pytest.fixture
def team(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Alice's project on a bare remote with her branch pushed (a milestone labelled 1.0
    and a save after it, and the project's pre-commit hook tracked), and Bob's fresh
    clone of it."""
    bare = tmp_path / "origin.git"
    git_run(tmp_path, "init", "--bare", "-b", "main", str(bare))
    alice = tmp_path / "alice"
    alice.mkdir()
    init_repo(alice, user="Alice")
    hook = alice / ".githooks" / "pre-commit"
    hook.parent.mkdir()
    hook.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8", newline="\n")
    git_run(alice, "add", ".githooks/pre-commit")
    git_run(alice, "commit", "-m", "hook")
    git_run(alice, "remote", "add", "origin", str(bare))
    git_run(alice, "push", "origin", "main")
    set_working_branch(BRANCH, alice, create=True, cwd=alice)
    _save(alice, BRANCH, "rates.csv", "band,rate\nA,1.0\n")
    commit_milestone("First rates", alice, version_label="1.0", cwd=alice)
    _save(alice, BRANCH, "rates.csv", "band,rate\nA,1.1\n")
    push_working_pair("origin", alice, cwd=alice)
    bob = tmp_path / "bob"
    git_run(tmp_path, "clone", str(bare), str(bob))
    _identity(bob, "Bob")
    return bare, alice, bob


def _tip(repo: Path, ref: str) -> str:
    return git_run(repo, "rev-parse", ref)


class TestListing:
    def test_a_fresh_clone_lists_the_pushed_branch_with_no_fetch(
        self, team: tuple[Path, Path, Path], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _bare, alice, bob = team

        def no_fetch(*_args: object, **_kwargs: object) -> bool:
            raise AssertionError("the listing fetched")

        monkeypatch.setattr(git_remote, "_fetch_refs", no_fetch)
        listed = working_branches(bob, cwd=bob).remote_branches
        assert [(b.remote, b.name) for b in listed] == [("origin", BRANCH)]
        (entry,) = listed
        assert entry.tip == _tip(alice, BRANCH)
        assert entry.ledger_tip == _tip(alice, LEDGER)
        assert entry.recorded_by == "Alice"
        assert entry.recorded_at is not None

    def test_the_default_protected_archived_and_local_names_are_left_out(
        self, team: tuple[Path, Path, Path]
    ) -> None:
        _bare, alice, bob = team
        for name in ("develop", "archive/old-rates", "bob-own"):
            git_run(alice, "push", "origin", f"{BRANCH}:refs/heads/{name}")
        git_run(bob, "fetch", "origin")
        git_run(bob, "branch", "bob-own", f"origin/{BRANCH}")
        assert [b.name for b in remote_branches(cwd=bob)] == [BRANCH]

    def test_a_remote_whose_name_holds_a_slash(self, team: tuple[Path, Path, Path]) -> None:
        bare, _alice, bob = team
        git_run(bob, "remote", "add", "team/shared", str(bare))
        git_run(bob, "fetch", "team/shared")
        names = {(b.remote, b.name) for b in remote_branches(cwd=bob)}
        assert names == {("origin", BRANCH), ("team/shared", BRANCH)}


class TestRefresh:
    def test_a_branch_pushed_since_appears_and_one_deleted_leaves(
        self, team: tuple[Path, Path, Path]
    ) -> None:
        _bare, alice, bob = team
        git_run(alice, "push", "origin", f"{BRANCH}:refs/heads/alice-later")
        assert [b.name for b in remote_branches(cwd=bob)] == [BRANCH]
        refreshed = refresh_remotes(cwd=bob)
        assert [b.name for b in refreshed.remote_branches] == ["alice-later", BRANCH]
        assert refreshed.unreachable == []
        git_run(alice, "push", "origin", "--delete", "alice-later")
        assert [b.name for b in refresh_remotes(cwd=bob).remote_branches] == [BRANCH]

    def test_an_unreachable_remote_is_named_and_the_others_still_read(
        self, team: tuple[Path, Path, Path], tmp_path: Path
    ) -> None:
        _bare, alice, bob = team
        git_run(bob, "remote", "add", "gone", str(tmp_path / "no-such-remote.git"))
        git_run(alice, "push", "origin", f"{BRANCH}:refs/heads/alice-later")
        refreshed = refresh_remotes(cwd=bob)
        refusal = "Could not refresh 'gone'. Check your connection or credentials and try again."
        assert [(u.remote, u.message) for u in refreshed.unreachable] == [("gone", refusal)]
        assert "alice-later" in [b.name for b in refreshed.remote_branches]


def _open(bob: Path, name: str = BRANCH) -> None:
    open_remote_branch(prepare_open_remote_branch(name, "origin", cwd=bob), bob, cwd=bob)


class TestOpening:
    def test_the_pair_is_made_at_the_remote_tips_and_opened(
        self, team: tuple[Path, Path, Path]
    ) -> None:
        _bare, alice, bob = team
        # A clone brings the tags; the label comes back from what Refresh fetched.
        git_run(bob, "tag", "-d", "version/1.0")
        refresh_remotes(cwd=bob)
        _open(bob)
        assert _tip(bob, BRANCH) == _tip(alice, BRANCH)
        assert _tip(bob, LEDGER) == _tip(alice, LEDGER)
        assert git_run(bob, "symbolic-ref", "--short", "HEAD") == LEDGER
        assert read_working_branch(bob) == BRANCH
        assert (bob / "rates.csv").read_text(encoding="utf-8") == "band,rate\nA,1.1\n"
        assert git_run(bob, "rev-parse", "--verify", "refs/tags/version/1.0") == git_run(
            alice, "rev-parse", "refs/tags/version/1.0"
        )
        assert (bob / ".git" / "hooks" / "pre-commit").is_file()
        assert read_pushed_shas(bob) == {
            f"origin/{BRANCH}": _tip(alice, BRANCH),
            f"origin/{LEDGER}": _tip(alice, LEDGER),
        }
        assert remote_branches(cwd=bob) == []

    def test_it_is_then_shared_like_any_branch(self, team: tuple[Path, Path, Path]) -> None:
        _bare, alice, bob = team
        _open(bob)
        bob_save = _save(bob, BRANCH, "rates.csv", "band,rate\nA,1.2\n")
        push_working_pair("origin", bob, cwd=bob)  # a fast-forward of Alice's pair
        fast_forward_pair("origin", alice, cwd=alice)
        assert _tip(alice, LEDGER) == bob_save
        _save(alice, BRANCH, "rates.csv", "band,rate\nA,1.3\n")
        push_working_pair("origin", alice, cwd=alice)
        _save(bob, BRANCH, "rates.csv", "band,rate\nA,1.4\n")
        with pytest.raises(GitPushRejectedError):
            push_working_pair("origin", bob, cwd=bob)
        aside = branch_away("origin", bob, cwd=bob).set_aside_as
        assert _tip(bob, LEDGER) == _tip(alice, LEDGER)
        assert git_run(bob, "log", "-1", "--format=%s", f"{aside}-save") != ""

    def test_a_branch_without_a_ledger_opens_and_its_first_save_spawns_one(
        self, team: tuple[Path, Path, Path]
    ) -> None:
        _bare, alice, bob = team
        git_run(alice, "push", "origin", "main:refs/heads/dev-feature")
        git_run(bob, "fetch", "origin")
        _open(bob, "dev-feature")
        assert git_run(bob, "symbolic-ref", "--short", "HEAD") == "dev-feature"
        _save(bob, "dev-feature", "notes.txt", "first\n")
        assert git_run(bob, "symbolic-ref", "--short", "HEAD") == "dev-feature-save"

    def test_a_ledger_the_clone_holds_at_the_remote_commit_is_kept(
        self, team: tuple[Path, Path, Path]
    ) -> None:
        _bare, alice, bob = team
        git_run(bob, "branch", LEDGER, f"origin/{LEDGER}")
        _open(bob)
        assert _tip(bob, LEDGER) == _tip(alice, LEDGER)
        assert read_working_branch(bob) == BRANCH


class TestOpeningRefusals:
    def _unchanged(self, bob: Path, before: tuple[str, str]) -> None:
        assert (git_run(bob, "symbolic-ref", "HEAD"), _tip(bob, "HEAD")) == before
        assert git_run(bob, "branch", "--list", BRANCH, LEDGER) == ""
        assert read_working_branch(bob) is None

    def _before(self, bob: Path) -> tuple[str, str]:
        return git_run(bob, "symbolic-ref", "HEAD"), _tip(bob, "HEAD")

    def test_a_name_held_here_at_another_commit(self, team: tuple[Path, Path, Path]) -> None:
        _bare, _alice, bob = team
        git_run(bob, "branch", LEDGER, "main")
        with pytest.raises(GitDomainError, match="is already a branch here"):
            _open(bob)
        assert _tip(bob, LEDGER) == _tip(bob, "main")
        assert git_run(bob, "branch", "--list", BRANCH) == ""

    def test_a_branch_gone_from_the_remote(self, team: tuple[Path, Path, Path]) -> None:
        _bare, _alice, bob = team
        with pytest.raises(GitDomainError, match="is no longer on 'origin'. Refresh the list."):
            prepare_open_remote_branch("nobody-pushed-this", "origin", cwd=bob)

    def test_files_changed_outside_haute(self, team: tuple[Path, Path, Path]) -> None:
        _bare, _alice, bob = team
        before = self._before(bob)
        (bob / "README.md").write_text("edited in another program\n", encoding="utf-8")
        with pytest.raises(GitUnrecordedFilesError) as refused:
            _open(bob)
        assert refused.value.files == ["README.md"]
        self._unchanged(bob, before)

    def test_a_merge_in_progress(self, team: tuple[Path, Path, Path]) -> None:
        _bare, _alice, bob = team
        before = self._before(bob)
        (bob / ".git" / "MERGE_HEAD").write_text(_tip(bob, "HEAD") + "\n", encoding="utf-8")
        with pytest.raises(GitDomainError, match="A git operation is in progress"):
            _open(bob)
        (bob / ".git" / "MERGE_HEAD").unlink()
        self._unchanged(bob, before)

    def test_a_failure_part_way_puts_everything_back(
        self, team: tuple[Path, Path, Path], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _bare, _alice, bob = team
        git_run(bob, "tag", "-d", "version/1.0")
        refresh_remotes(cwd=bob)
        before = self._before(bob)

        def refuse(*_args: object, **_kwargs: object) -> None:
            raise OSError("disk full")

        monkeypatch.setattr(git_operation, "write_working_branch", refuse)
        with pytest.raises(OSError, match="disk full"):
            _open(bob)
        monkeypatch.undo()
        self._unchanged(bob, before)
        assert git_run(bob, "tag", "--list", "version/*") == ""


def _merge_into_main(alice: Path, bare: Path) -> str:
    """The host merges Alice's pull request: her branch into main, as a merge commit."""
    git_run(alice, "fetch", "origin")
    git_run(alice, "checkout", "-q", "-B", "pr-merge", "origin/main")
    git_run(alice, "merge", "--no-ff", "-q", "-m", "Merge pull request", BRANCH)
    git_run(alice, "push", "origin", "pr-merge:main")
    merged = git_run(alice, "rev-parse", "pr-merge")
    git_run(alice, "checkout", "-q", LEDGER)
    return merged


class TestFromTheLatestDefault:
    def test_a_new_branch_starts_at_the_remote_default_after_a_merge(
        self, team: tuple[Path, Path, Path]
    ) -> None:
        bare, alice, bob = team
        _open(bob)
        local_main = _tip(bob, "main")
        merged = _merge_into_main(alice, bare)
        default, start = prepare_from_default("origin", bob, cwd=bob)
        assert (default, start) == ("main", merged)
        created = create_working_branch("bob-next", bob, cwd=bob, switch=True, start=start)
        assert created.switched
        assert _tip(bob, "bob-next") == _tip(bob, "bob-next-save") == merged
        assert git_run(bob, "symbolic-ref", "--short", "HEAD") == "bob-next-save"
        assert read_working_branch(bob) == "bob-next"
        assert _tip(bob, "main") == local_main  # Haute never moves the clone's own default

    def test_left_as_a_parallel_line(self, team: tuple[Path, Path, Path]) -> None:
        bare, alice, bob = team
        _open(bob)
        merged = _merge_into_main(alice, bare)
        _, start = prepare_from_default("origin", bob, cwd=bob)
        create_working_branch("bob-later", bob, cwd=bob, start=start)
        assert _tip(bob, "bob-later") == merged
        assert git_run(bob, "symbolic-ref", "--short", "HEAD") == LEDGER
        assert read_working_branch(bob) == BRANCH

    def test_a_fresh_clone_with_no_working_branch(self, team: tuple[Path, Path, Path]) -> None:
        bare, alice, bob = team
        merged = _merge_into_main(alice, bare)
        _, start = prepare_from_default("origin", bob, cwd=bob)
        create_working_branch("bob-first", bob, cwd=bob, start=start)
        assert _tip(bob, "bob-first") == merged
        assert read_working_branch(bob) == "bob-first"
        assert git_run(bob, "symbolic-ref", "--short", "HEAD") == "bob-first-save"

    def test_files_changed_outside_haute_refuse_the_switch(
        self, team: tuple[Path, Path, Path]
    ) -> None:
        bare, alice, bob = team
        _open(bob)
        _merge_into_main(alice, bare)
        _, start = prepare_from_default("origin", bob, cwd=bob)
        (bob / "rates.csv").write_text("edited in Excel\n", encoding="utf-8")
        with pytest.raises(GitUnrecordedFilesError):
            create_working_branch("bob-next", bob, cwd=bob, switch=True, start=start)
        assert git_run(bob, "branch", "--list", "bob-next") == ""

    def test_an_unreachable_or_empty_remote_refuses(
        self, team: tuple[Path, Path, Path], tmp_path: Path
    ) -> None:
        _bare, _alice, bob = team
        git_run(bob, "remote", "add", "gone", str(tmp_path / "no-such-remote.git"))
        with pytest.raises(GitRemoteUnavailableError, match="Could not refresh 'gone'"):
            prepare_from_default("gone", bob, cwd=bob)
        empty = tmp_path / "empty.git"
        git_run(tmp_path, "init", "--bare", str(empty))
        git_run(bob, "remote", "add", "empty", str(empty))
        with pytest.raises(GitDomainError, match="'empty' is empty, so it has no default branch"):
            prepare_from_default("empty", bob, cwd=bob)

    def test_from_default_is_alone(self) -> None:
        from pydantic import ValidationError

        from haute.schemas import GitCreateWorkingBranchRequest

        for extra in ({"at": "a" * 40}, {"move": True}):
            with pytest.raises(ValidationError):
                GitCreateWorkingBranchRequest(name="x", from_default="origin", **extra)


def test_each_remote_is_listed_with_its_default_as_last_known(
    team: tuple[Path, Path, Path], tmp_path: Path
) -> None:
    from haute._git import list_remotes

    _bare, _alice, bob = team
    empty = tmp_path / "empty.git"
    git_run(tmp_path, "init", "--bare", str(empty))
    git_run(bob, "remote", "add", "empty", str(empty))
    listed = working_branches(bob, cwd=bob).remotes
    assert [(r.name, r.default_branch) for r in listed] == [("empty", None), ("origin", "main")]
    remotes = {r.name: r.default_branch for r in list_remotes(bob, cwd=bob).remotes}
    assert remotes == {"empty": None, "origin": "main"}
