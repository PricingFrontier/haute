"""Bringing in the latest default (specs/git-integration "Bringing in the latest default",
low-level "Bring in: the check", "The merge plan", "Bring in"), over a bare remote whose
default another clone moves, as the host does when it merges a pull request."""

from __future__ import annotations

from pathlib import Path

import pytest

from haute._git import (
    GitDomainError,
    GitPendingSavesError,
    GitUnrecordedFilesError,
    bring_in,
    check_bring_in,
    check_invariants,
    commit_milestone,
    commit_save,
    milestone_saves,
    pending_ledger_saves,
    prepare_bring_in,
    push_working_pair,
    set_working_branch,
    snapshot_for_bring_in,
)
from haute._git_core import _leg_between
from haute._git_state import read_operation
from haute.schemas import GitBringInCheck, GitBringInRequest, GitConflictChoice
from tests._git_helpers import git_run, init_repo

W = "mine-rates"
L = f"{W}-save"


def _write(repo: Path, files: dict[str, str | None]) -> None:
    for name, text in files.items():
        path = repo / name
        if text is None:
            path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")


def _save(repo: Path, files: dict[str, str | None]) -> str:
    _write(repo, files)
    sha = commit_save(sorted(files), W, cwd=repo)
    assert sha is not None
    return sha


def _milestone(repo: Path, files: dict[str, str | None], message: str = "m") -> str:
    _save(repo, files)
    return commit_milestone(message, repo, cwd=repo).sha


def _on_main(other: Path, files: dict[str, str | None], message: str, *, push: bool = True) -> str:
    """The host merges a pull request: the default moves on in another clone."""
    git_run(other, "checkout", "-q", "main")
    git_run(other, "pull", "-q", "--ff-only", "origin", "main")
    _write(other, files)
    git_run(other, "add", "-A")
    git_run(other, "commit", "-q", "-m", message)
    if push:
        git_run(other, "push", "-q", "origin", "main")
    return git_run(other, "rev-parse", "HEAD")


@pytest.fixture
def team(tmp_path: Path) -> tuple[Path, Path]:
    bare = tmp_path / "origin.git"
    git_run(tmp_path, "init", "--bare", "-b", "main", str(bare))
    mine = tmp_path / "mine"
    mine.mkdir()
    init_repo(mine, user="Me")
    _write(mine, {"a.txt": "a1\n", "b.txt": "b1\n", "c.txt": "c1\n"})
    git_run(mine, "add", "-A")
    git_run(mine, "commit", "-q", "-m", "files")
    git_run(mine, "remote", "add", "origin", str(bare))
    git_run(mine, "push", "-q", "origin", "main")
    set_working_branch(W, mine, create=True, cwd=mine)
    _milestone(mine, {"a.txt": "a2 mine\n"}, "my first change")
    push_working_pair("origin", mine, cwd=mine)
    other = tmp_path / "other"
    git_run(tmp_path, "clone", "-q", str(bare), str(other))
    git_run(other, "config", "user.name", "Teammate")
    git_run(other, "config", "user.email", "teammate@example.com")
    return mine, other


def _check(mine: Path) -> GitBringInCheck:
    return check_bring_in(prepare_bring_in("origin", mine, cwd=mine), mine, cwd=mine)


def _bring_in(mine: Path, check: GitBringInCheck, **choices: str):  # type: ignore[no-untyped-def]
    whole = choices.pop("whole", None)
    request = GitBringInRequest(
        remote="origin",
        working_branch=check.working_branch,
        default_branch=check.default_branch,
        default_sha=check.default_sha,
        working_sha=check.working_sha,
        choices=[GitConflictChoice(id=cid, take=take) for cid, take in choices.items()],  # type: ignore[arg-type]
        whole_pipelines=whole,  # type: ignore[arg-type]
    )
    snapshot = snapshot_for_bring_in("origin", check.default_branch, check.working_branch, cwd=mine)
    return bring_in(request, snapshot, mine, cwd=mine)


def _parents(repo: Path, sha: str) -> list[str]:
    return git_run(repo, "rev-list", "--parents", "-n", "1", sha).split()[1:]


def _state(repo: Path) -> tuple[str, str, str, str]:
    return (
        git_run(
            repo, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads/", "refs/tags/"
        ),
        git_run(repo, "symbolic-ref", "HEAD"),
        git_run(repo, "status", "--porcelain", "--untracked-files=no"),
        git_run(repo, "ls-files", "--stage"),
    )


def _choices_for(check: GitBringInCheck, take: str) -> dict[str, str]:
    return {conflict.id: take for conflict in check.conflicts}


class TestACleanMerge:
    def test_one_save_and_a_three_parent_milestone(self, team: tuple[Path, Path]) -> None:
        mine, other = team
        before_tip = git_run(mine, "rev-parse", W)
        before_ledger = git_run(mine, "rev-parse", L)
        x = _on_main(other, {"b.txt": "b2 theirs\n"}, "Merge pull request #1")
        check = _check(mine)
        assert not check.up_to_date and check.conflicts == []
        assert [c.subject for c in check.incoming] == ["Merge pull request #1"]
        assert check.default_sha == x and check.working_sha == before_tip

        done = _bring_in(mine, check)

        milestone = git_run(mine, "rev-parse", W)
        save = git_run(mine, "rev-parse", L)
        assert done.sha == milestone
        assert _parents(mine, milestone) == [before_tip, save, x]
        assert _parents(mine, save) == [before_ledger]
        assert git_run(mine, "rev-parse", f"{milestone}^{{tree}}") == git_run(
            mine, "rev-parse", f"{save}^{{tree}}"
        )
        assert (mine / "a.txt").read_text() == "a2 mine\n"
        assert (mine / "b.txt").read_text() == "b2 theirs\n"
        assert git_run(mine, "status", "--porcelain", "--untracked-files=no") == ""
        assert git_run(mine, "symbolic-ref", "--short", "HEAD") == L
        assert check_invariants(W, cwd=mine) == []
        assert [s.sha for s in milestone_saves(milestone, cwd=mine).saves] == [save]
        assert pending_ledger_saves(mine, cwd=mine).saves == []
        assert (
            git_run(mine, "log", "-1", "--format=%s", milestone)
            == "Brought in the latest main from origin"
        )
        # The analyst's leg counts the one milestone, not the default's commit brought in.
        leg = _leg_between(milestone, git_run(mine, "rev-parse", f"refs/remotes/origin/{W}"), mine)
        assert (leg.status, leg.ahead, leg.behind) == ("ahead", 1, 0)
        assert read_operation(mine) is None

    def test_the_check_changes_nothing_in_the_project(self, team: tuple[Path, Path]) -> None:
        mine, other = team
        _on_main(other, {"b.txt": "b2 theirs\n"}, "pr")
        before = _state(mine)
        _check(mine)
        assert _state(mine) == before

    def test_already_up_to_date(self, team: tuple[Path, Path]) -> None:
        mine, _other = team
        check = _check(mine)
        assert check.up_to_date and check.incoming == []

    def test_a_second_bring_in_starts_from_the_first(self, team: tuple[Path, Path]) -> None:
        mine, other = team
        _on_main(other, {"a.txt": "a2 theirs\n"}, "pr 1")
        first = _check(mine)
        (conflict,) = first.conflicts
        _bring_in(mine, first, **{conflict.id: "yours"})
        _on_main(other, {"c.txt": "c2 theirs\n"}, "pr 2")
        second = _check(mine)
        assert second.conflicts == []  # the conflict settled once is not asked again
        _bring_in(mine, second)
        assert (mine / "a.txt").read_text() == "a2 mine\n"
        assert (mine / "c.txt").read_text() == "c2 theirs\n"


class TestFileConflicts:
    def test_a_file_changed_on_both_sides(self, team: tuple[Path, Path]) -> None:
        mine, other = team
        _on_main(other, {"a.txt": "a2 theirs\n"}, "pr")
        check = _check(mine)
        (conflict,) = check.conflicts
        assert (conflict.kind, conflict.label) == ("file", "a.txt")
        assert [f.text for f in conflict.yours.files] == ["a2 mine\n"]
        assert [f.text for f in conflict.theirs.files] == ["a2 theirs\n"]
        _bring_in(mine, check, **{conflict.id: "theirs"})
        assert (mine / "a.txt").read_text() == "a2 theirs\n"
        assert "<<<<<<<" not in (mine / "a.txt").read_text()

    def test_deleted_on_one_side_and_changed_on_the_other(self, team: tuple[Path, Path]) -> None:
        mine, other = team
        _on_main(other, {"a.txt": None}, "pr deletes a")
        check = _check(mine)
        (conflict,) = check.conflicts
        assert [f.state for f in conflict.theirs.files] == ["deleted"]
        assert [f.state for f in conflict.yours.files] == ["changed"]
        # git's provisional tree already holds ours: choosing it is set all the same.
        _bring_in(mine, check, **{conflict.id: "yours"})
        assert (mine / "a.txt").read_text() == "a2 mine\n"

    def test_deleted_kept_when_the_deletion_is_chosen(self, team: tuple[Path, Path]) -> None:
        mine, other = team
        _on_main(other, {"a.txt": None}, "pr deletes a")
        check = _check(mine)
        _bring_in(mine, check, **_choices_for(check, "theirs"))
        assert not (mine / "a.txt").exists()
        assert "a.txt" not in git_run(mine, "ls-files")

    def test_a_binary_file(self, team: tuple[Path, Path]) -> None:
        mine, other = team
        (mine / "rates.bin").write_bytes(b"\0mine")
        commit_save(["rates.bin"], W, cwd=mine)
        commit_milestone("bin", mine, cwd=mine)
        git_run(other, "pull", "-q", "origin", "main")
        (other / "rates.bin").write_bytes(b"\0theirs")
        _on_main(other, {}, "pr bin")
        check = _check(mine)
        (conflict,) = check.conflicts
        assert [f.binary for f in conflict.yours.files] == [True]
        _bring_in(mine, check, **{conflict.id: "theirs"})
        assert (mine / "rates.bin").read_bytes() == b"\0theirs"

    def test_a_rename_on_each_side_is_one_choice(self, team: tuple[Path, Path]) -> None:
        mine, other = team
        _milestone(mine, {"c.txt": None, "c-mine.txt": "c1\n"}, "rename c")
        _on_main(other, {"c.txt": None, "c-theirs.txt": "c1\n"}, "pr renames c")
        check = _check(mine)
        (conflict,) = check.conflicts
        assert set(conflict.label.split(", ")) >= {"c-mine.txt", "c-theirs.txt"}
        _bring_in(mine, check, **{conflict.id: "theirs"})
        assert (mine / "c-theirs.txt").exists() and not (mine / "c-mine.txt").exists()


class TestRefusals:
    def test_saves_since_the_last_milestone(self, team: tuple[Path, Path]) -> None:
        mine, other = team
        _on_main(other, {"b.txt": "b2\n"}, "pr")
        _save(mine, {"c.txt": "c2 mine, not yet a milestone\n"})
        before = _state(mine)
        with pytest.raises(GitPendingSavesError, match="Commit your saves as a milestone"):
            _check(mine)
        assert _state(mine) == before

    def test_a_teammate_pushed_to_the_branch(self, team: tuple[Path, Path]) -> None:
        mine, other = team
        git_run(other, "fetch", "-q", "origin")
        git_run(other, "checkout", "-q", "-b", L, f"origin/{L}")
        _write(other, {"c.txt": "c2 teammate\n"})
        git_run(other, "commit", "-qam", "teammate save")
        git_run(other, "push", "-q", "origin", L)
        with pytest.raises(GitDomainError, match="Catch up first"):
            _check(mine)

    def test_the_branch_changed_since_the_check(self, team: tuple[Path, Path]) -> None:
        mine, other = team
        _on_main(other, {"b.txt": "b2\n"}, "pr")
        check = _check(mine)
        _milestone(mine, {"c.txt": "c2\n"}, "another milestone")
        with pytest.raises(GitDomainError, match="changed since you checked"):
            _bring_in(mine, check)

    def test_a_conflict_without_a_choice_and_an_unknown_one(self, team: tuple[Path, Path]) -> None:
        mine, other = team
        _on_main(other, {"a.txt": "a2 theirs\n"}, "pr")
        check = _check(mine)
        with pytest.raises(GitDomainError, match="Choose a version for 1 conflicts first"):
            _bring_in(mine, check)
        with pytest.raises(GitDomainError, match="is not a conflict of this merge"):
            _bring_in(mine, check, **{"file:nope.txt": "yours"})

    def test_files_changed_outside_haute(self, team: tuple[Path, Path]) -> None:
        mine, other = team
        _on_main(other, {"b.txt": "b2\n"}, "pr")
        check = _check(mine)
        (mine / "b.txt").write_text("edited in Excel\n", encoding="utf-8")
        before = git_run(mine, "rev-parse", W)
        with pytest.raises(GitUnrecordedFilesError):
            _bring_in(mine, check)
        assert git_run(mine, "rev-parse", W) == before

    def test_a_fetch_after_the_check_does_not_change_what_comes_in(
        self, team: tuple[Path, Path]
    ) -> None:
        mine, other = team
        x = _on_main(other, {"b.txt": "b2\n"}, "pr 1")
        check = _check(mine)
        _on_main(other, {"c.txt": "c2\n"}, "pr 2")
        git_run(mine, "fetch", "-q", "origin")
        done = _bring_in(mine, check)
        assert _parents(mine, done.sha)[2] == x
        assert (mine / "c.txt").read_text() == "c1\n"


class TestRoutes:
    def _client(self, mine: Path):  # type: ignore[no-untyped-def]
        from fastapi.testclient import TestClient

        from tests._project import FirstRequestProjectApp, use_project

        use_project(mine)
        return TestClient(FirstRequestProjectApp(), raise_server_exceptions=False)

    def test_saves_since_the_last_milestone_are_409_pending_saves(
        self, team: tuple[Path, Path]
    ) -> None:
        mine, other = team
        _on_main(other, {"b.txt": "b2\n"}, "pr")
        _save(mine, {"c.txt": "pending\n"})
        res = self._client(mine).post("/api/git/bring-in/check", json={"remote": "origin"})
        assert res.status_code == 409, res.text
        assert res.json()["detail"]["error_code"] == "pending_saves"

    def test_a_check_and_a_bring_in_through_the_routes(self, team: tuple[Path, Path]) -> None:
        mine, other = team
        _on_main(other, {"a.txt": "a2 theirs\n"}, "pr")
        client = self._client(mine)
        check = client.post("/api/git/bring-in/check", json={"remote": "origin"})
        assert check.status_code == 200, check.text
        body = check.json()
        (conflict,) = body["conflicts"]
        res = client.post(
            "/api/git/bring-in",
            json={
                "remote": "origin",
                "working_branch": body["working_branch"],
                "default_branch": body["default_branch"],
                "default_sha": body["default_sha"],
                "working_sha": body["working_sha"],
                "choices": [{"id": conflict["id"], "take": "yours"}],
            },
        )
        assert res.status_code == 200, res.text
        assert len(_parents(mine, res.json()["sha"])) == 3

    def test_two_branches_at_one_milestone_cannot_stand_in_for_each_other(
        self, team: tuple[Path, Path]
    ) -> None:
        from haute._git import create_working_branch
        from haute._git_core import _unrecorded_token

        mine, other = team
        _on_main(other, {"b.txt": "b2\n"}, "pr")
        client = self._client(mine)
        body = client.post("/api/git/bring-in/check", json={"remote": "origin"}).json()
        create_working_branch("twin", mine, cwd=mine, switch=True)  # the same milestone
        (mine / "c.txt").write_text("edited in Excel\n", encoding="utf-8")
        settle = {
            "choice": "put-back",
            "files": ["c.txt"],
            "token": _unrecorded_token(["c.txt"], mine),
        }
        res = client.post(
            "/api/git/bring-in",
            json={
                "remote": "origin",
                "working_branch": body["working_branch"],
                "default_branch": body["default_branch"],
                "default_sha": body["default_sha"],
                "working_sha": body["working_sha"],
                "settle": settle,
            },
        )
        assert res.status_code == 400, res.text
        assert "changed since you checked" in res.json()["detail"]
        assert (mine / "c.txt").read_text() == "edited in Excel\n"  # nothing was settled
        assert len(_parents(mine, git_run(mine, "rev-parse", "twin"))) == 2


def test_a_three_parent_milestone_is_never_a_forks_anchor(team: tuple[Path, Path]) -> None:
    """A fork whose first own milestone is a bring-in has no spawn source, even when that
    milestone's second parent lies in its parent branch's history."""
    from haute._git_history import _fork_source_and_credit

    mine, other = team
    parent_tip = git_run(mine, "rev-parse", W)
    in_parent = git_run(mine, "rev-parse", L)
    x = _on_main(other, {"b.txt": "b2\n"}, "pr")
    git_run(mine, "fetch", "-q", "origin")
    tree = git_run(mine, "rev-parse", f"{parent_tip}^{{tree}}")
    bring_in_milestone = git_run(
        mine, "commit-tree", tree, "-p", parent_tip, "-p", in_parent, "-p", x, "-m", "bring in"
    )
    spine = [bring_in_milestone, parent_tip]
    parent_spine = git_run(mine, "rev-list", "--first-parent", W).split()
    assert _fork_source_and_credit(spine, parent_tip, parent_spine, in_parent, cwd=mine) == (
        None,
        None,
    )
