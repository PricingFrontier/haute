"""The lock a CI run of the analyst's commit kept, read through GitHub's API with the sign-in
Git holds (specs/git-integration, The lock a CI run kept; second branch review P04-1).

Push takes in only what a run of the generated Package lock workflow, started by a push of a
commit the clone's working branch holds, kept: such a run executed that commit's own workflow
file, and GitHub writes a run's artifacts from its own jobs alone. Every other run, however
correctly named its lock, is never read. GitHub's API and Git's sign-in are stood in at their
seams (``tests/_github_runs.py``); nothing reaches the network or a credential.
"""

from __future__ import annotations

import hashlib
import io
import warnings
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from haute import _ci_lock_run
from haute import _git_package_lock as lock
from haute._ci_lock_run import CiLockNotTakenError, run_lock
from tests._git_engine_helpers import LEDGER, WORKING, _git, repo  # noqa: F401 - the fixture
from tests._github_runs import (
    PAIR,
    STORAGE,
    TOKEN,
    URL,
    GitHub,
    SignIn,
    artifact,
    github,  # noqa: F401 - the fixture
    lock_zip,
    on_github,
    run,
    sign_in,  # noqa: F401 - the fixture
)
from tests._project import use_project

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

_FILES = {
    "uv.lock": b'version = 1\n[[package]]\nname = "tinydep"\nversion = "1.0"\n',
    "requirements.lock.txt": b"tinydep==1.0 \\\n    --hash=sha256:00\n",
}
_KEY = hashlib.sha256(b"the files a lock was made for").hexdigest()


@pytest.fixture(autouse=True)
def _stood_in(github: GitHub, sign_in: SignIn) -> None:  # noqa: F811
    """Every test reads GitHub's stand-in with the stood-in sign-in, never the network."""


def _tip(root: Path) -> str:
    return _git(root, "rev-parse", WORKING)


def _read(root: Path, url: str = URL) -> Any:
    return run_lock(url, WORKING, root)


def _not_taken(root: Path, url: str = URL) -> str:
    with pytest.raises(CiLockNotTakenError) as raised:
        _read(root, url)
    said = str(raised.value)
    assert TOKEN not in said and PAIR not in said
    return said


# ── The run read ─────────────────────────────────────────────────────────────


def test_a_push_runs_newest_attempt_is_read(repo: Path, github: GitHub) -> None:  # noqa: F811
    commit = _tip(repo)
    older = {"uv.lock": b"version = 1\n", "requirements.lock.txt": b"older==1\n"}
    github.keeps(run(7, commit, branch=WORKING), 70, lock_zip(_KEY, older), "haute-lock-1")
    github.artifacts[7].append(artifact(71, "haute-lock-2"))
    github.zips[71] = lock_zip(_KEY, _FILES)

    kept = _read(repo)

    assert kept is not None
    assert (kept.key, dict(kept.files), kept.commit) == (_KEY, _FILES, commit)
    assert kept.run == "run 7 of acme/motor"
    assert github.branches == [WORKING]


def test_the_token_goes_to_githubs_api_alone_and_the_zip_is_fetched_without_it(
    repo: Path,  # noqa: F811
    github: GitHub,  # noqa: F811
) -> None:
    github.keeps(run(7, _tip(repo), branch=WORKING), 70, lock_zip(_KEY, _FILES))

    assert _read(repo) is not None

    assert set(github.hosts) == {"api.github.com", STORAGE}
    for host, _path, credential in github.requests:
        assert (credential == f"Basic {PAIR}") is (host == "api.github.com")


def _disqualified(root: Path) -> dict[str, dict[str, Any]]:
    """Runs whose correctly made lock is never read, each with what disqualifies it."""
    commit = _tip(root)
    current = _git(root, "symbolic-ref", "--short", "HEAD")
    _git(root, "checkout", "-q", "-b", "elsewhere")
    _git(root, "commit", "-q", "--allow-empty", "-m", "a commit the working branch lacks")
    elsewhere = _git(root, "rev-parse", "HEAD")
    _git(root, "checkout", "-q", current)
    return {
        # A pull request's run executes its merge with main, whose workflow someone else may
        # have changed to run on pull requests and keep a lock of their making.
        "a pull request's run": run(7, commit, branch=WORKING, event="pull_request"),
        "a manual run": run(7, commit, branch=WORKING, event="workflow_dispatch"),
        "another workflow file": run(7, commit, branch=WORKING, path=".github/workflows/ci.yml"),
        "a commit the branch does not hold": run(7, elsewhere, branch=WORKING),
        "another branch": run(7, commit, branch="pricing-other"),
        "another repository": run(7, commit, branch=WORKING, repository="mallory/motor"),
    }


_DISQUALIFIERS = [
    "a pull request's run",
    "a manual run",
    "another workflow file",
    "a commit the branch does not hold",
    "another branch",
    "another repository",
]


@pytest.mark.parametrize("why", _DISQUALIFIERS)
def test_a_run_started_any_other_way_is_never_read(
    repo: Path,  # noqa: F811
    github: GitHub,  # noqa: F811
    why: str,
) -> None:
    github.keeps(_disqualified(repo)[why], 70, lock_zip(_KEY, _FILES))

    assert _read(repo) is None
    assert STORAGE not in github.hosts
    assert not any(path.endswith("/zip") for _host, path, _ in github.requests)


def test_an_expired_lock_is_never_read(repo: Path, github: GitHub) -> None:  # noqa: F811
    github.runs.append(run(7, _tip(repo), branch=WORKING))
    github.artifacts[7] = [artifact(70, "haute-lock-1", expired=True)]
    github.zips[70] = lock_zip(_KEY, _FILES)

    assert _read(repo) is None
    assert STORAGE not in github.hosts


def test_of_two_runs_the_newest_lock_is_read(repo: Path, github: GitHub) -> None:  # noqa: F811
    commit = _tip(repo)
    older = {"uv.lock": b"version = 1\n", "requirements.lock.txt": b"older==1\n"}
    github.keeps(
        run(7, commit, branch=WORKING, created="2026-12-13T10:00:00Z"), 70, lock_zip(_KEY, older)
    )
    github.keeps(
        run(8, commit, branch=WORKING, created="2026-12-13T11:00:00Z"), 80, lock_zip(_KEY, _FILES)
    )

    kept = _read(repo)

    assert kept is not None and dict(kept.files) == _FILES and kept.run == "run 8 of acme/motor"


#: A newer run that has not finished: passed over.
_PASSED_OVER = {
    "under way": {"status": "in_progress", "conclusion": None},
    "queued": {"status": "queued", "conclusion": None},
}
#: A newer run that finished without keeping a lock: it decides, and nothing is taken.
_SETTLES = {
    "found the lock current": {"conclusion": "success"},
    "failed without a lock": {"conclusion": "failure"},
    "cancelled": {"conclusion": "cancelled"},
}


@pytest.mark.parametrize("newer", list(_PASSED_OVER))
def test_a_newer_run_without_a_lock_leaves_an_older_ones_read(
    repo: Path,  # noqa: F811
    github: GitHub,  # noqa: F811
    newer: str,
) -> None:
    commit = _tip(repo)
    github.keeps(
        run(7, commit, branch=WORKING, created="2026-12-13T10:00:00Z"), 70, lock_zip(_KEY, _FILES)
    )
    github.runs.append(
        run(8, commit, branch=WORKING, created="2026-12-13T11:00:00Z", **_PASSED_OVER[newer])
    )

    kept = _read(repo)

    assert kept is not None and kept.run == "run 7 of acme/motor"


@pytest.mark.parametrize("newer", list(_SETTLES))
def test_a_newer_finished_run_without_a_lock_ends_the_search(
    repo: Path,  # noqa: F811
    github: GitHub,  # noqa: F811
    newer: str,
) -> None:
    # The older run's lock was made for files a later push replaced: read, it would warn at
    # every Push until it expired wherever the files were since changed another way.
    commit = _tip(repo)
    github.keeps(
        run(7, commit, branch=WORKING, created="2026-12-13T10:00:00Z"), 70, lock_zip(_KEY, _FILES)
    )
    github.runs.append(
        run(8, commit, branch=WORKING, created="2026-12-13T11:00:00Z", **_SETTLES[newer])
    )

    assert _read(repo) is None
    listed = [path for _host, path, _ in github.requests if path.endswith("/artifacts")]
    # A run that found the lock current kept none, so its artifacts go unread too.
    assert listed == (
        [] if newer == "found the lock current" else ["/repos/acme/motor/actions/runs/8/artifacts"]
    )
    assert STORAGE not in github.hosts


def test_a_run_of_an_older_commit_the_branch_holds_is_read(
    repo: Path,  # noqa: F811
    github: GitHub,  # noqa: F811
) -> None:
    older = _tip(repo)
    _git(repo, "commit", "-q", "--allow-empty", "-m", "a later commit, no package change")
    github.keeps(run(7, older, branch=WORKING), 70, lock_zip(_KEY, _FILES))

    kept = _read(repo)

    assert kept is not None and kept.commit == older != _tip(repo)


def test_no_run_is_nothing_to_take(repo: Path, github: GitHub) -> None:  # noqa: F811
    assert _read(repo) is None


# ── The bound ────────────────────────────────────────────────────────────────


def test_a_search_that_reaches_the_bound_with_runs_left_is_not_nothing(
    repo: Path,  # noqa: F811
    github: GitHub,  # noqa: F811
) -> None:
    commit = _tip(repo)
    under_way = _PASSED_OVER["under way"]
    github.runs = [run(100 + n, commit, branch=WORKING, **under_way) for n in range(21)]

    said = _not_taken(repo)

    assert said == (
        "Push looked at the newest 20 Package lock runs of the branch and none had finished: "
        "Push again once CI's Package lock run has finished."
    )
    assert not any(path.endswith("/artifacts") for _host, path, _ in github.requests)


def test_a_listing_cut_at_the_bound_is_not_nothing(repo: Path, github: GitHub) -> None:  # noqa: F811
    github.page, github.total = 1, 10_000
    under_way = _PASSED_OVER["under way"]
    github.runs = [run(100 + n, _tip(repo), branch=WORKING, **under_way) for n in range(40)]

    assert "none had finished" in _not_taken(repo)
    listed = [path for _host, path, _ in github.requests if path.endswith("/runs")]
    assert len(listed) == 20


def test_the_newest_finished_run_alone_is_read(repo: Path, github: GitHub) -> None:  # noqa: F811
    github.runs = [run(100 + n, _tip(repo), branch=WORKING) for n in range(20)]

    assert _read(repo) is None
    listed = [path for _host, path, _ in github.requests if path.endswith("/artifacts")]
    assert listed == ["/repos/acme/motor/actions/runs/119/artifacts"]


def test_more_runs_than_the_bound_that_found_the_lock_current_are_nothing(
    repo: Path,  # noqa: F811
    github: GitHub,  # noqa: F811
) -> None:
    # A branch whose lock is kept current by someone with uv: never the bound's refusal.
    github.runs = [
        run(100 + n, _tip(repo), branch=WORKING, conclusion="success") for n in range(21)
    ]

    assert _read(repo) is None
    assert not any(path.endswith("/artifacts") for _host, path, _ in github.requests)


# ── The sign-in and the hosts ────────────────────────────────────────────────


@pytest.mark.parametrize("status", [401, 403, 404])
def test_a_sign_in_github_refuses_reads_nothing(
    repo: Path,  # noqa: F811
    github: GitHub,  # noqa: F811
    status: int,
) -> None:
    github.refuse["/repos/"] = (status, b'{"message": "Bad credentials"}')

    said = _not_taken(repo)

    assert f"(HTTP {status}): press Sign in, then Push again." in said


@pytest.mark.parametrize("answer", ["", "protocol=https\nhost=github.com\nusername=analyst\n"])
def test_no_sign_in_reads_nothing(
    repo: Path,  # noqa: F811
    github: GitHub,  # noqa: F811
    sign_in: SignIn,  # noqa: F811
    answer: str,
) -> None:
    sign_in.code, sign_in.answer = (1 if not answer else 0), answer

    said = _not_taken(repo)

    assert said == (
        "Git holds no sign-in for github.com to read the repository's workflow runs with: "
        "press Sign in, then Push again."
    )
    assert github.requests == []


@pytest.mark.parametrize(
    "url", ["git@github.com:acme/motor.git", "ssh://git@github.com/acme/motor.git"]
)
def test_an_ssh_remote_without_an_https_sign_in_is_told_so(
    repo: Path,  # noqa: F811
    sign_in: SignIn,  # noqa: F811
    url: str,
) -> None:
    sign_in.code, sign_in.answer = 1, ""

    said = _not_taken(repo, url)

    assert said.startswith("This remote is reached over SSH, and reading the lock CI made needs")
    assert "git remote set-url" in said
    # Git's sign-in for github.com over HTTPS is what was asked for.
    assert sign_in.asked == ["protocol=https\nhost=github.com\npath=acme/motor.git\n\n"]


def test_the_sign_in_asked_is_the_remotes_own_and_never_stored_or_dropped(
    repo: Path,  # noqa: F811
    github: GitHub,  # noqa: F811
    sign_in: SignIn,  # noqa: F811
) -> None:
    github.keeps(run(7, _tip(repo), branch=WORKING), 70, lock_zip(_KEY, _FILES))

    assert _read(repo, "https://analyst@github.com/acme/motor") is not None

    assert sign_in.asked == [
        "protocol=https\nhost=github.com\npath=acme/motor\nusername=analyst\n\n"
    ]
    # Only asked: an approve or a reject would change the analyst's stored sign-ins.
    assert [command[1:] for command in sign_in.commands] == [["credential", "fill"]]


def test_the_question_reaches_git_on_its_standard_input(repo: Path) -> None:  # noqa: F811
    """``git credential fill`` reads its question on stdin: the runner every remote command
    takes writes it there, through the process tree's deadline (``_process_tree``), not the
    stand-in the other tests answer the fill with."""
    from haute._git_core import _run_git_process

    held = _run_git_process("hash-object", "--stdin", binary=True, cwd=repo, input=b"hello\n")

    assert held.returncode == 0
    assert held.stdout.decode("ascii").strip() == "ce013625030ba8dba906f756967f9e9ca394464a"


def test_a_remote_on_another_host_reads_nothing(
    repo: Path,  # noqa: F811
    github: GitHub,  # noqa: F811
    sign_in: SignIn,  # noqa: F811
) -> None:
    said = _not_taken(repo, "https://gitlab.com/acme/motor.git")

    assert said == "Push reads the lock CI made from github.com."
    assert sign_in.asked == [] and github.requests == []


@pytest.mark.parametrize(
    ("where", "words"),
    [
        (f"http://{STORAGE}/zip?artifact=70", "to an address that is not https"),
        ("not an address", "to an address that is not https"),
    ],
)
def test_a_redirect_off_https_is_never_followed(
    repo: Path,  # noqa: F811
    github: GitHub,  # noqa: F811
    where: str,
    words: str,
) -> None:
    github.keeps(run(7, _tip(repo), branch=WORKING), 70, lock_zip(_KEY, _FILES))
    github.redirect[70] = where

    assert words in _not_taken(repo)
    assert STORAGE not in github.hosts


def test_a_second_redirect_is_never_followed(repo: Path, github: GitHub) -> None:  # noqa: F811
    github.keeps(run(7, _tip(repo), branch=WORKING), 70, lock_zip(_KEY, _FILES))
    github.again = f"https://{STORAGE}/elsewhere"

    assert "a second time, which Push does not follow" in _not_taken(repo)
    assert github.hosts.count(STORAGE) == 1


def test_github_out_of_reach_reads_nothing(repo: Path, github: GitHub) -> None:  # noqa: F811
    github.unreachable = True

    said = _not_taken(repo)

    assert said.startswith("GitHub could not be reached, so the package lock CI made was not read")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("id", "7"),
        ("head_sha", 7),
        ("head_sha", "--output=/tmp/x"),
        ("created_at", "yesterday"),
        ("created_at", "2026-12-13T10:00:00"),
        ("head_repository", None),
        ("status", None),
        # A finished run's conclusion is what decides it: one missing is not a failure.
        ("conclusion", None),
    ],
)
def test_an_answer_of_another_shape_reads_nothing(
    repo: Path,  # noqa: F811
    github: GitHub,  # noqa: F811
    field: str,
    value: object,
) -> None:
    github.runs = [{**run(7, _tip(repo), branch=WORKING), field: value}]

    assert "so the package lock CI made was not read" in _not_taken(repo)


def test_the_credential_is_in_no_message(repo: Path, github: GitHub) -> None:  # noqa: F811
    github.refuse["/repos/"] = (500, f'{{"message": "echoed {TOKEN} and {PAIR}"}}'.encode())

    said = _not_taken(repo)

    assert said.startswith("GitHub answered HTTP 500")


# ── The zip ──────────────────────────────────────────────────────────────────


def _crc_broken() -> bytes:
    held = [("uv.lock", b"version = 1 #CRC#\n"), *_members()[1:]]
    data = lock_zip(_KEY, _FILES, members=held, compression=zipfile.ZIP_STORED)
    return data.replace(b"#CRC#", b"#crc#", 1)


def _members(**changed: bytes) -> list[tuple[str, bytes]]:
    held = {**_FILES, "key": f"{_KEY}\n".encode()}
    held.update(changed)
    return list(held.items())


def _linked() -> bytes:
    data = lock_zip(_KEY, _FILES)
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as source, zipfile.ZipFile(out, "w") as zipped:
        for member in source.infolist():
            if member.filename == "uv.lock":
                member.external_attr = 0o120777 << 16
            zipped.writestr(member, source.read(member.filename))
    return out.getvalue()


def _twice() -> bytes:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return lock_zip(_KEY, _FILES, members=[*_members(), ("uv.lock", b"version = 2\n")])


_WRONG_ZIPS = {
    "another member": lambda: lock_zip(_KEY, _FILES, members=[*_members(), ("run.sh", b"x")]),
    "a folder named uv.lock": lambda: lock_zip(
        _KEY, _FILES, members=[("uv.lock/", b""), *_members()[1:]]
    ),
    "a member twice": _twice,
    "no key": lambda: lock_zip(_KEY, _FILES, members=list(_FILES.items())),
    "a key of another form": lambda: lock_zip(_KEY, _FILES, members=_members(key=b"KEY\n")),
    "a lock file not UTF-8": lambda: lock_zip(
        _KEY, _FILES, members=_members(**{"uv.lock": b"\xff\xfe"})
    ),
    "a link": _linked,
    "a zip cut short": lambda: lock_zip(_KEY, _FILES)[:-12],
    "a zip whose CRC fails": _crc_broken,
    "a member past its limit": lambda: lock_zip(
        _KEY,
        _FILES,
        members=_members(**{"uv.lock": b"v" * 101}),
        compression=zipfile.ZIP_STORED,
    ),
    "a member that inflates past the limit": lambda: lock_zip(
        _KEY, _FILES, members=_members(**{"requirements.lock.txt": b"\0" * 4096})
    ),
}


@pytest.fixture
def small_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    """A member's limit small enough to pass in a test: the rule, not the figure."""
    monkeypatch.setattr(_ci_lock_run, "_FILE_LIMIT", 100)


@pytest.mark.usefixtures("small_limits")
@pytest.mark.parametrize("wrong", list(_WRONG_ZIPS))
def test_a_zip_that_is_not_what_haute_ci_lock_writes_is_not_read(
    repo: Path,  # noqa: F811
    github: GitHub,  # noqa: F811
    wrong: str,
) -> None:
    github.keeps(run(7, _tip(repo), branch=WORKING), 70, _WRONG_ZIPS[wrong]())

    said = _not_taken(repo)

    assert said == (
        "The lock CI kept with run 7 of acme/motor is not what haute ci lock writes, so it "
        "was not brought in."
    )


@pytest.mark.usefixtures("small_limits")
def test_the_zip_as_haute_ci_lock_writes_it_passes_the_limits(
    repo: Path,  # noqa: F811
    github: GitHub,  # noqa: F811
) -> None:
    """The cases above fail on their rule alone: the same lock within the limits is read."""
    github.keeps(run(7, _tip(repo), branch=WORKING), 70, lock_zip(_KEY, _FILES))

    assert _read(repo) is not None


def test_a_zip_past_its_limit_is_not_read(
    repo: Path,  # noqa: F811
    github: GitHub,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_ci_lock_run, "_ZIP_LIMIT", 128)
    github.keeps(run(7, _tip(repo), branch=WORKING), 70, lock_zip(_KEY, _FILES))

    assert "is larger than" in _not_taken(repo)


# ── Through Push ─────────────────────────────────────────────────────────────


@pytest.fixture
def pushed(
    repo: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Path:
    """A GitHub project whose computers bar uv, its working pair pushed to ``origin``, which
    reads as github.com to the lock's reader."""
    from tests.test_package_lock import _managed

    _managed(repo, tmp_path, provider="github")
    use_project(repo)
    on_github(monkeypatch)
    return repo


def _push(client: TestClient) -> Any:
    res = client.post("/api/git/push", json={"remote": "origin"})
    assert res.status_code == 200, res.text
    return res.json()


def _as_they_were(client: TestClient, root: Path, tips: tuple[str, str]) -> None:
    """The files, the history and the lock notice as they were before the Push."""
    assert not (root / "uv.lock").exists() and not (root / "requirements.lock.txt").exists()
    assert (_git(root, "rev-parse", WORKING), _git(root, "rev-parse", LEDGER)) == tips
    notice = client.get("/api/git/working-branch").json()["lock_notice"]
    assert notice is None


def _key_of(root: Path) -> str:
    return lock.lock_key(lock.disk_blobs(root))


def test_through_push_a_push_runs_lock_is_brought_in(
    pushed: Path,
    github: GitHub,  # noqa: F811
    client: TestClient,
) -> None:
    github.keeps(run(7, _tip(pushed), branch=WORKING), 70, lock_zip(_key_of(pushed), _FILES))

    answer = _push(client)

    assert answer["package_lock"] == {"state": "committed", "reason": None}
    # Git wrote it from the save, with the line endings a checkout gives it.
    held = (pushed / "requirements.lock.txt").read_text(encoding="utf-8")
    assert held == _FILES["requirements.lock.txt"].decode("utf-8")
    assert client.get("/api/git/working-branch").json()["lock_notice"]["state"] == "changed"


@pytest.mark.parametrize("why", _DISQUALIFIERS)
def test_through_push_a_disqualified_runs_lock_changes_nothing(
    pushed: Path,
    github: GitHub,  # noqa: F811
    client: TestClient,
    why: str,
) -> None:
    disqualified = _disqualified(pushed)[why]
    github.keeps(disqualified, 70, lock_zip(_key_of(pushed), _FILES))
    tips = (_tip(pushed), _git(pushed, "rev-parse", LEDGER))

    answer = _push(client)

    assert answer["package_lock"] is None
    _as_they_were(client, pushed, tips)


@pytest.mark.parametrize(
    ("newer", "said"),
    [
        (_SETTLES["found the lock current"], None),
        (_SETTLES["failed without a lock"], None),
        (_PASSED_OVER["under way"], lock.OTHER_FILES),
    ],
    ids=["found the lock current", "failed without a lock", "under way"],
)
def test_through_push_an_older_runs_lock_for_other_files_warns_only_while_a_newer_run_runs(
    pushed: Path,
    github: GitHub,  # noqa: F811
    client: TestClient,
    newer: dict[str, Any],
    said: str | None,
) -> None:
    # The older run locked files since changed another way (a teammate's lock brought in):
    # once a newer run found the lock current, no Push warns of it again.
    commit = _tip(pushed)
    github.keeps(
        run(7, commit, branch=WORKING, created="2026-12-13T10:00:00Z"), 70, lock_zip(_KEY, _FILES)
    )
    github.runs.append(run(8, commit, branch=WORKING, created="2026-12-13T11:00:00Z", **newer))
    tips = (_tip(pushed), _git(pushed, "rev-parse", LEDGER))

    answer = _push(client)

    expected = None if said is None else {"state": "not-taken", "reason": said}
    assert answer["package_lock"] == expected
    assert WORKING in answer["pushed_refs"]
    _as_they_were(client, pushed, tips)


@pytest.mark.usefixtures("small_limits")
@pytest.mark.parametrize("wrong", list(_WRONG_ZIPS))
def test_through_push_a_zip_of_another_shape_changes_nothing(
    pushed: Path,
    github: GitHub,  # noqa: F811
    client: TestClient,
    wrong: str,
) -> None:
    github.keeps(run(7, _tip(pushed), branch=WORKING), 70, _WRONG_ZIPS[wrong]())
    tips = (_tip(pushed), _git(pushed, "rev-parse", LEDGER))

    answer = _push(client)

    assert answer["package_lock"]["state"] == "not-taken"
    assert "is not what haute ci lock writes" in answer["package_lock"]["reason"]
    assert WORKING in answer["pushed_refs"]
    _as_they_were(client, pushed, tips)
