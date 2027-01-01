"""The lock a Package lock run of an Azure DevOps pipeline kept, read through Azure DevOps'
REST API, and the starting of such a run once a Push has landed (specs/git-integration, The
package lock CI made; specs/pipeline-config, ``[ci] requirements_lock``).

On Azure DevOps no push starts a run for a working branch, so the editor's Push starts the
pipeline's Package lock run itself and a later Push reads the lock that run kept. What is
read is held to a run of the project's own pipeline, of the working branch, started with the
lock parameter on, of a commit the clone's working branch holds. The sign-in is Git's first
and the analyst's own after it, here the Azure CLI's (one made in the browser is
``tests/test_azure_devops_sign_in.py``'s), and goes to Azure DevOps and its artifact host
alone. Azure
DevOps and both sign-ins are stood in at their seams (``tests/_azure_runs.py``); nothing
reaches the network or a credential.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest

from haute._azure_lock_run import lock_run_after_push, run_lock
from haute._ci_lock_run import CiLockNotTakenError
from haute._scaffold import ci_files
from haute.schemas import GitPackageLock
from tests._azure_runs import (
    ARTIFACT_HOST,
    AZ,
    GIT,
    PIPELINE_ID,
    SECRETS,
    URL,
    Az,
    AzureDevOps,
    az,  # noqa: F401 - the fixture
    build,
    devops,  # noqa: F401 - the fixture
    gits_sign_in,
    lock_zip,
    on_azure_repos,
    pipeline,
)
from tests._git_engine_helpers import WORKING, _git, repo  # noqa: F401 - the fixture
from tests._github_runs import SignIn, sign_in  # noqa: F401 - the fixture

_FILES = {
    "uv.lock": b'version = 1\n[[package]]\nname = "tinydep"\nversion = "1.0"\n',
    "requirements.lock.txt": b"tinydep==1.0 \\\n    --hash=sha256:00\n",
}
_KEY = hashlib.sha256(b"the files a lock was made for").hexdigest()
_REPOSITORY = "acme/Pricing Models/motor"
_BY_HAND = (
    "Or run the pipeline on Azure DevOps with Make the package lock ticked, and copy uv.lock "
    "and requirements.lock.txt from its haute-lock artifact into the project."
)
_NOT_SIGNED_IN = (
    "Haute is not signed in to Azure DevOps' pipelines.{} Press Sign in, then Push again. "
    f"{_BY_HAND}"
)
_AZ_REFUSED = (
    " The Azure CLI's sign-in could not be used: Azure DevOps did not accept your sign-in for acme."
)
_PYPROJECT = b'[project]\nname = "pricing"\nversion = "0.1.0"\ndependencies = ["tinydep"]\n'


def _pipeline_file(*, lock: bool = True) -> bytes:
    made = ci_files("databricks", "azure-devops", requirements_lock=lock)
    return made["azure-pipelines.yml"].encode("utf-8")


@pytest.fixture
def project(
    repo: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    devops: AzureDevOps,  # noqa: F811
    az: Az,  # noqa: F811
    sign_in: SignIn,  # noqa: F811
) -> Path:
    """A project on Azure DevOps whose computers bar uv, its working branch holding the
    pipeline file ``haute ci update`` writes, with ``origin`` reading as Azure Repos and both
    sign-ins held."""
    (repo / "azure-pipelines.yml").write_bytes(_pipeline_file())
    (repo / "pyproject.toml").write_bytes(_PYPROJECT)
    _git(repo, "add", "azure-pipelines.yml", "pyproject.toml")
    _git(repo, "commit", "-q", "-m", "a project made with pip")
    on_azure_repos(monkeypatch)
    gits_sign_in(sign_in)
    return repo


def _tip(root: Path) -> str:
    return _git(root, "rev-parse", WORKING)


def _commit(root: Path, name: str, content: bytes) -> str:
    (root / name).write_bytes(content)
    _git(root, "add", name)
    _git(root, "commit", "-q", "-m", f"change {name}")
    return _tip(root)


def _not_taken(root: Path, url: str = URL) -> str:
    with pytest.raises(CiLockNotTakenError) as raised:
        run_lock(url, WORKING, root)
    said = str(raised.value)
    assert not any(secret in said for secret in SECRETS)
    return said


def _credentials(devops: AzureDevOps, what: str) -> list[str | None]:  # noqa: F811
    return [credential for _, asked, credential in devops.requests if asked == what]


# ── The run read ─────────────────────────────────────────────────────────────


def test_the_newest_finished_lock_runs_latest_attempt_is_read(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    commit = _tip(project)
    older = {"uv.lock": b"version = 1\n", "requirements.lock.txt": b"older==1\n"}
    listed = build(7, commit, branch=WORKING)
    devops.keeps(listed, lock_zip(_KEY, older))
    devops.keeps(listed, lock_zip(_KEY, _FILES, name="haute-lock-2"), "haute-lock-2")

    kept = run_lock(URL, WORKING, project)

    assert kept is not None
    assert (kept.key, dict(kept.files), kept.commit) == (_KEY, _FILES, commit)
    assert kept.run == f"run 7 of {_REPOSITORY}"
    assert devops.listings == [
        {
            "definitions": str(PIPELINE_ID),
            "branchName": f"refs/heads/{WORKING}",
            "reasonFilter": "manual",
            "queryOrder": "queueTimeDescending",
            "$top": "100",
        }
    ]


def test_gits_sign_in_goes_as_git_sends_it_to_azure_devops_and_its_artifact_host_alone(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
    az: Az,  # noqa: F811
    sign_in: SignIn,  # noqa: F811
) -> None:
    devops.keeps(build(7, _tip(project), branch=WORKING), lock_zip(_KEY, _FILES))

    assert run_lock(URL, WORKING, project) is not None

    assert set(devops.hosts) == {"dev.azure.com", ARTIFACT_HOST}
    assert {credential for _, _, credential in devops.requests} == {GIT}
    assert az.calls == 0
    # Asked for the remote's own repository, as Git asks when it reaches it.
    assert sign_in.asked == [
        "protocol=https\nhost=dev.azure.com\npath=acme/Pricing Models/_git/motor\nusername=acme\n\n"
    ]


def test_where_azure_devops_refuses_gits_sign_in_the_azure_clis_reads_the_run(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
    az: Az,  # noqa: F811
) -> None:
    """Git Credential Manager's own token is for code alone: Azure DevOps answers 401 for a
    pipeline's runs with it, and the Azure CLI's sign-in is then the one used."""
    devops.runs_take = {AZ}
    devops.keeps(build(7, _tip(project), branch=WORKING), lock_zip(_KEY, _FILES))

    kept = run_lock(URL, WORKING, project)

    assert kept is not None and dict(kept.files) == _FILES
    assert az.calls == 1
    assert _credentials(devops, "GET build/definitions") == [GIT, AZ]
    assert _credentials(devops, "GET the zip") == [AZ]


def test_where_the_artifact_host_refuses_gits_sign_in_the_azure_clis_reads_the_run(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    """The two hosts may disagree: a sign-in that lists the runs and is refused the zip is
    no dead end while the other one reads both."""
    devops.zip_takes = {AZ}
    devops.keeps(build(7, _tip(project), branch=WORKING), lock_zip(_KEY, _FILES))

    kept = run_lock(URL, WORKING, project)

    assert kept is not None and dict(kept.files) == _FILES
    assert _credentials(devops, "GET the zip") == [GIT, AZ]


def test_an_artifact_host_that_refuses_both_sign_ins_is_said_with_the_way_by_hand(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    devops.zip_takes = set()
    devops.keeps(build(7, _tip(project), branch=WORKING), lock_zip(_KEY, _FILES))

    assert _not_taken(project) == _NOT_SIGNED_IN.format(_AZ_REFUSED)
    assert _credentials(devops, "GET the zip") == [GIT, AZ]


def test_with_no_sign_in_from_git_the_azure_clis_reads_the_run(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
    sign_in: SignIn,  # noqa: F811
) -> None:
    sign_in.code = 1
    devops.keeps(build(7, _tip(project), branch=WORKING), lock_zip(_KEY, _FILES))

    assert run_lock(URL, WORKING, project) is not None

    assert {credential for _, _, credential in devops.requests} == {AZ}


@pytest.mark.parametrize(
    "remote",
    [
        "git@ssh.dev.azure.com:v3/acme/Pricing%20Models/motor",
        "https://dev.azure.com/acme/Pricing%20Models/_git/motor",
    ],
)
def test_git_is_asked_for_the_https_sign_in_of_the_remotes_repository(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
    sign_in: SignIn,  # noqa: F811
    remote: str,
) -> None:
    """An ssh remote's repository is asked for at its https address, and no user name is
    asked for where the remote's address holds none."""
    devops.keeps(build(7, _tip(project), branch=WORKING), lock_zip(_KEY, _FILES))

    assert run_lock(remote, WORKING, project) is not None

    assert sign_in.asked == [
        "protocol=https\nhost=dev.azure.com\npath=acme/Pricing Models/_git/motor\n\n"
    ]


def test_azure_devops_own_refusal_of_the_azure_clis_sign_in_is_said_in_its_words(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
    sign_in: SignIn,  # noqa: F811
) -> None:
    """A refusal that is not of the sign-in is not answered with how to sign in."""
    sign_in.code = 1
    devops.refuse["GET build/definitions"] = (500, "TF400898: An Internal Error Occurred.")

    said = _not_taken(project)

    assert "TF400898: An Internal Error Occurred." in said
    assert "Press Sign in" not in said and "Make the package lock ticked" not in said


@pytest.mark.parametrize(
    ("gits", "clis", "said"),
    [
        ("none", "absent", ""),
        (
            "refused",
            "signed out",
            " The Azure CLI's sign-in could not be used: `az account get-access-token` failed: "
            "ERROR: Please run 'az login' to setup account.",
        ),
        ("refused", "refused", _AZ_REFUSED),
    ],
)
def test_with_neither_sign_in_the_reason_is_to_sign_in_and_why_the_azure_clis_would_not_do(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
    az: Az,  # noqa: F811
    sign_in: SignIn,  # noqa: F811
    gits: str,
    clis: str,
    said: str,
) -> None:
    devops.runs_take = set()
    if gits == "none":
        sign_in.code = 1
    az.installed = clis != "absent"
    if clis == "signed out":
        az.failure = "ERROR: Please run 'az login' to setup account."

    assert _not_taken(project) == _NOT_SIGNED_IN.format(said)


def _disqualified(root: Path) -> dict[str, dict[str, Any]]:
    """Runs whose correctly made lock is never read, each with what disqualifies it."""
    commit = _tip(root)
    _git(root, "checkout", "-q", "-b", "elsewhere")
    _git(root, "commit", "-q", "--allow-empty", "-m", "a commit the working branch lacks")
    elsewhere = _git(root, "rev-parse", "HEAD")
    _git(root, "checkout", "-q", WORKING)
    return {
        "a run that deploys the branch": build(
            7, commit, branch=WORKING, parameters={"deployToDev": "true", "packageLock": "False"}
        ),
        "a run with the box unticked": build(
            7, commit, branch=WORKING, parameters={"deployToDev": "False", "packageLock": "False"}
        ),
        "a run with no parameters": build(7, commit, branch=WORKING, parameters={}),
        "another pipeline's run": build(7, commit, branch=WORKING, definition=8),
        "another repository's run": build(
            7, commit, branch=WORKING, repository="11111111-2222-3333-4444-555555555555"
        ),
        "another branch's run": build(7, commit, branch="pricing-other"),
        "a run of a commit the branch lacks": build(7, elsewhere, branch=WORKING),
    }


@pytest.mark.parametrize(
    "which",
    [
        "a run that deploys the branch",
        "a run with the box unticked",
        "a run with no parameters",
        "another pipeline's run",
        "another repository's run",
        "another branch's run",
        "a run of a commit the branch lacks",
    ],
)
def test_a_run_that_is_not_the_branchs_lock_run_is_never_read(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
    which: str,
) -> None:
    devops.keeps(_disqualified(project)[which], lock_zip(_KEY, _FILES))

    assert run_lock(URL, WORKING, project) is None

    assert "GET build/builds/7/artifacts" not in devops.asked


def test_a_run_started_by_hand_with_the_box_ticked_is_read(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    """Azure DevOps records a box ticked on its Run pipeline panel as ``true`` and one left at
    its default with a capital (``False``), so a lock run is one whose box reads true in
    either spelling."""
    ticked = build(7, _tip(project), branch=WORKING, parameters={"packageLock": "True"})
    devops.keeps(ticked, lock_zip(_KEY, _FILES))

    assert run_lock(URL, WORKING, project) is not None


@pytest.mark.parametrize("result", ["succeeded", "failed", "canceled"])
def test_a_finished_run_that_kept_no_lock_reads_as_none(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
    result: str,
) -> None:
    """One that found the lock current, and one that failed or was cancelled before it made
    one."""
    devops.builds.append(build(7, _tip(project), branch=WORKING, result=result))

    assert run_lock(URL, WORKING, project) is None

    # A run that succeeded is not asked for its artifacts at all.
    assert ("GET build/builds/7/artifacts" in devops.asked) is (result != "succeeded")


def test_a_run_under_way_is_passed_over_for_the_one_before(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    commit = _tip(project)
    devops.keeps(build(7, commit, branch=WORKING), lock_zip(_KEY, _FILES))
    devops.builds.append(build(8, commit, branch=WORKING, status="inProgress", result=None))

    kept = run_lock(URL, WORKING, project)

    assert kept is not None and kept.run == f"run 7 of {_REPOSITORY}"


def test_no_older_run_is_read_past_a_finished_one(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    commit = _tip(project)
    devops.keeps(build(7, commit, branch=WORKING), lock_zip(_KEY, _FILES))
    devops.builds.append(build(8, commit, branch=WORKING, result="succeeded"))

    assert run_lock(URL, WORKING, project) is None


def test_more_unfinished_runs_than_push_reads_is_said(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    commit = _tip(project)
    devops.builds = [
        build(run_id, commit, branch=WORKING, status="inProgress", result=None)
        for run_id in range(1, 22)
    ]

    assert "none had finished" in _not_taken(project)


def test_a_branch_with_no_pipeline_file_reads_nothing_and_asks_no_one(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
    sign_in: SignIn,  # noqa: F811
) -> None:
    _git(project, "rm", "-q", "azure-pipelines.yml")
    _git(project, "commit", "-q", "-m", "no pipeline file")

    assert run_lock(URL, WORKING, project) is None

    assert devops.requests == [] and sign_in.asked == []


def test_a_repository_with_no_pipeline_for_the_file_reads_nothing(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    devops.pipelines = []
    devops.keeps(build(7, _tip(project), branch=WORKING), lock_zip(_KEY, _FILES))

    assert run_lock(URL, WORKING, project) is None

    assert "GET build/builds" not in devops.asked


def test_a_remote_that_is_not_in_azure_repos_is_said(project: Path) -> None:
    assert "a repository in Azure Repos" in _not_taken(project, "https://github.com/acme/motor.git")


# ── The artifact ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "members",
    [
        # GitHub's shape: the files at the zip's root.
        [*_FILES.items(), ("key", f"{_KEY}\n".encode())],
        # Another artifact's folder.
        [
            *((f"haute-lock-2/{name}", data) for name, data in _FILES.items()),
            ("haute-lock-2/key", f"{_KEY}\n".encode()),
        ],
        # A file more than haute ci lock writes.
        [
            *((f"haute-lock-1/{name}", data) for name, data in _FILES.items()),
            ("haute-lock-1/key", f"{_KEY}\n".encode()),
            ("haute-lock-1/pyproject.toml", b"[project]\n"),
        ],
        # A key that is not one.
        [
            *((f"haute-lock-1/{name}", data) for name, data in _FILES.items()),
            ("haute-lock-1/key", b"../../outside\n"),
        ],
    ],
    ids=["at the root", "another folder", "a file more", "no key"],
)
def test_a_zip_that_is_not_what_haute_ci_lock_writes_is_refused(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
    members: list[tuple[str, bytes]],
) -> None:
    devops.keeps(build(7, _tip(project), branch=WORKING), lock_zip(_KEY, _FILES, members=members))

    assert "is not what haute ci lock writes" in _not_taken(project)


@pytest.mark.parametrize(
    "where",
    [
        f"http://{ARTIFACT_HOST}/zip",
        "https://storage.example/zip",
        "https://artifacts.visualstudio.com.storage.example/zip",
        # An organization's own older address, which anyone may register.
        "https://evilartifacts.visualstudio.com/zip",
        "",
    ],
    ids=["not https", "another host", "a look-alike", "an organization's host", "nowhere"],
)
def test_an_artifact_sent_anywhere_but_the_artifact_host_is_not_followed(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
    where: str,
) -> None:
    devops.keeps(build(7, _tip(project), branch=WORKING), lock_zip(_KEY, _FILES))
    devops.redirect[7, "haute-lock-1"] = where

    assert "which Push does not follow" in _not_taken(project)

    assert set(devops.hosts) == {"dev.azure.com"}


def test_a_second_redirect_is_not_followed(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    devops.keeps(build(7, _tip(project), branch=WORKING), lock_zip(_KEY, _FILES))
    devops.again = f"https://{ARTIFACT_HOST}/again"

    assert "through a second redirect" in _not_taken(project)

    assert devops.asked.count("GET the zip") == 1


def test_an_artifact_host_out_of_reach_is_said_without_the_credential(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    devops.keeps(build(7, _tip(project), branch=WORKING), lock_zip(_KEY, _FILES))
    devops.host_unreachable = True

    said = _not_taken(project)

    assert f"The lock CI kept with run 7 of {_REPOSITORY} could not be downloaded" in said
    assert "[Errno 10054] reset while sending" in said


def test_a_zip_azure_devops_answers_with_itself_is_read(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    devops.keeps(build(7, _tip(project), branch=WORKING), lock_zip(_KEY, _FILES))
    devops.direct = True

    kept = run_lock(URL, WORKING, project)

    assert kept is not None and dict(kept.files) == _FILES
    assert set(devops.hosts) == {"dev.azure.com"}


def test_an_artifact_of_another_name_beside_the_lock_is_passed_over(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    """The lock is the highest attempt's, wherever it is listed among the run's artifacts."""
    older = {"uv.lock": b"version = 1\n", "requirements.lock.txt": b"older==1\n"}
    listed = build(7, _tip(project), branch=WORKING)
    devops.keeps(listed, lock_zip(_KEY, _FILES, name="haute-lock-2"), "haute-lock-2")
    devops.keeps(listed, b"not a lock", "impact-report-1")
    devops.keeps(listed, lock_zip(_KEY, older))

    kept = run_lock(URL, WORKING, project)

    assert kept is not None and dict(kept.files) == _FILES


def test_the_artifact_hosts_refusal_is_said(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    devops.keeps(build(7, _tip(project), branch=WORKING), lock_zip(_KEY, _FILES))
    devops.host_refuses = 503

    assert "HTTP 503" in _not_taken(project)


def test_azure_devops_out_of_reach_is_said_without_the_credential(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    devops.unreachable = True

    assert "Azure DevOps could not be reached" in _not_taken(project)


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"sourceVersion": "main"}, "in another form than a commit id"),
        ({"status": 4}, "without the status Push reads"),
        ({"definition": None}, "without the definition Push reads"),
    ],
)
def test_an_answer_in_another_shape_is_refused_in_words(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
    change: dict[str, Any],
    said: str,
) -> None:
    devops.keeps({**build(7, _tip(project), branch=WORKING), **change}, lock_zip(_KEY, _FILES))

    reason = _not_taken(project)

    assert said in reason and reason.startswith("Azure DevOps answered")


# ── The run a Push starts ────────────────────────────────────────────────────


def _after_push(root: Path, tip: str | None = None) -> GitPackageLock | None:
    """What a Push that landed *tip*, the working branch's own unless given, says."""
    said = lock_run_after_push("origin", root, WORKING, tip or _tip(root))
    if said is not None:
        assert said.reason is not None
        assert not any(secret in said.reason for secret in SECRETS)
    return said


def _started(devops: AzureDevOps, tip: str) -> dict[str, Any]:  # noqa: F811
    return {
        "definition": {"id": PIPELINE_ID},
        "sourceBranch": f"refs/heads/{WORKING}",
        "sourceVersion": tip,
        "templateParameters": {"packageLock": "true"},
    }


def test_a_branch_with_no_lock_run_has_one_started_of_the_commit_pushed(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    said = _after_push(project)

    assert devops.started == [_started(devops, _tip(project))]
    assert said is not None and said.state == "pending"
    assert said.reason == (
        f"Push started CI's Package lock run (run 101 of {_REPOSITORY}). Push again once it "
        "has finished, in a few minutes, to bring the lock in."
    )


@pytest.mark.parametrize(
    ("status", "said"),
    [
        ("inProgress", "has not finished."),
        ("notStarted", "has not started: no build machine has taken it yet, or it waits for"),
    ],
)
def test_a_run_of_the_same_package_files_still_under_way_is_awaited_and_none_started(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
    status: str,
    said: str,
) -> None:
    devops.builds.append(build(7, _tip(project), branch=WORKING, status=status, result=None))
    # A later commit that changes none of the three files is the same lock's.
    _commit(project, "rating.py", b"# pipeline, edited\n")

    answer = _after_push(project)

    assert devops.started == []
    assert answer is not None and answer.state == "pending"
    assert answer.reason is not None and said in answer.reason
    assert f"run 7 of {_REPOSITORY}" in answer.reason
    # True too of a run that checks a lock just brought in, of which nothing is awaited.
    assert "If it makes a lock, the next Push after it has finished brings it in" in answer.reason


def _another_pool() -> bytes:
    """The project's pipeline file with its jobs sent to a pool of the company's own, as
    ``haute ci update`` writes it once ``[ci] runner`` is set."""
    made = ci_files("databricks", "azure-devops", requirements_lock=True, runner="haute-private")
    return made["azure-pipelines.yml"].encode("utf-8")


def test_a_run_not_started_whose_pipeline_file_the_branch_has_changed_has_another_started(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    """A run queued for a pool it may not use, or one no build machine serves, never starts,
    and Azure DevOps runs it by its own commit's pipeline file: the pool the branch now
    names is not the one it waits on."""
    devops.builds.append(build(7, _tip(project), branch=WORKING, status="notStarted", result=None))
    assert _another_pool() != _pipeline_file()
    tip = _commit(project, "azure-pipelines.yml", _another_pool())

    said = _after_push(project)

    assert devops.started == [_started(devops, tip)]
    assert said is not None and said.state == "pending"
    assert said.reason == (
        f"CI's Package lock run (run 7 of {_REPOSITORY}) has not started, and "
        "azure-pipelines.yml has changed since the commit it is of, so Push started another "
        f"(run 101 of {_REPOSITORY}). Push again once it has finished, in a few minutes, to "
        "bring the lock in."
    )

    # The run just started is the branch's newest, of this pipeline file: awaited, and the
    # earlier one neither cancelled nor asked about again.
    devops.builds.insert(0, build(101, tip, branch=WORKING, status="notStarted", result=None))
    again = _after_push(project)

    assert devops.started == [_started(devops, tip)]
    assert again is not None and again.reason is not None
    assert f"(run 101 of {_REPOSITORY}) has not started: no build machine" in again.reason
    assert not [asked for _, asked, _ in devops.requests if asked.startswith(("PATCH", "DELETE"))]


def test_a_run_under_way_is_awaited_whatever_the_pipeline_file_became(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    """An agent has it, and it locks the same three files."""
    devops.builds.append(build(7, _tip(project), branch=WORKING, status="inProgress", result=None))
    _commit(project, "azure-pipelines.yml", _another_pool())

    said = _after_push(project)

    assert devops.started == []
    assert said is not None and said.reason is not None
    assert f"(run 7 of {_REPOSITORY}) has not finished." in said.reason


def test_the_lock_of_the_run_started_in_its_place_is_read_past_an_earlier_one_that_started_late(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    """The earlier run is left queued, so it may yet be given its pool and keep a lock of
    the same three files: the newest finished run's is the one a Push brings in."""
    first = _tip(project)
    tip = _commit(project, "azure-pipelines.yml", _another_pool())
    late = {name: content + b"# the earlier run's\n" for name, content in _FILES.items()}
    devops.keeps(build(7, first, branch=WORKING), lock_zip(_KEY, late))
    devops.keeps(build(101, tip, branch=WORKING), lock_zip(_KEY, _FILES))
    devops.builds.sort(key=lambda run: -int(run["id"]))

    read = run_lock(URL, WORKING, project)

    assert read is not None and read.files == _FILES


@pytest.mark.parametrize("outcome", ["found the lock current", "kept a lock"])
def test_a_finished_run_of_the_same_package_files_leaves_nothing_to_say(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
    outcome: str,
) -> None:
    if outcome == "kept a lock":
        devops.keeps(build(7, _tip(project), branch=WORKING), lock_zip(_KEY, _FILES))
    else:
        devops.builds.append(build(7, _tip(project), branch=WORKING, result="succeeded"))

    assert _after_push(project) is None

    assert devops.started == []


@pytest.mark.parametrize("result", ["failed", "canceled"])
def test_a_run_that_finished_before_making_a_lock_has_another_started(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
    result: str,
) -> None:
    """An agent without the project's Python, a package index out of reach: the run locked
    nothing, so the next Push starts another and says the earlier one failed, with no change
    to the package files needed."""
    devops.builds.append(build(7, _tip(project), branch=WORKING, result=result))

    said = _after_push(project)

    assert devops.started == [_started(devops, _tip(project))]
    assert said is not None and said.state == "pending"
    assert said.reason is not None
    assert f"(run 7 of {_REPOSITORY}) failed before it made a lock" in said.reason
    assert f"Push started another (run 101 of {_REPOSITORY})" in said.reason


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("pyproject.toml", _PYPROJECT.replace(b"0.1.0", b"0.2.0")),
        ("uv.lock", _FILES["uv.lock"]),
        ("requirements.lock.txt", _FILES["requirements.lock.txt"]),
    ],
)
def test_a_push_that_changes_one_of_the_three_files_has_a_run_started(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
    name: str,
    content: bytes,
) -> None:
    """Among them the push of a lock just brought in, whose run finds it current."""
    devops.builds.append(build(7, _tip(project), branch=WORKING, result="succeeded"))
    tip = _commit(project, name, content)

    said = _after_push(project)

    assert devops.started == [_started(devops, tip)]
    assert said is not None and said.state == "pending"


def test_a_newest_run_of_a_commit_the_clone_lacks_has_a_run_started(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    devops.builds.append(build(7, "ab" * 20, branch=WORKING, result="succeeded"))

    assert _after_push(project) is not None

    assert devops.started == [_started(devops, _tip(project))]


@pytest.mark.parametrize("left", ["a kept lock", "a passed check", "a run under way"])
def test_a_run_of_a_commit_the_branch_no_longer_holds_spares_no_run(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
    left: str,
) -> None:
    """The branch was rebased and pushed over outside Haute. Its old commit is still in the
    clone, with the very package files the new one has, but no Push reads the lock of a run
    of a commit the branch lacks: one is started of the commit pushed."""
    old = _tip(project)
    _git(project, "commit", "-q", "--amend", "-m", "the same files, another commit")
    tip = _tip(project)
    assert old != tip and _git(project, "cat-file", "-t", old) == "commit"
    if left == "a kept lock":
        devops.keeps(build(7, old, branch=WORKING), lock_zip(_KEY, _FILES))
    elif left == "a passed check":
        devops.builds.append(build(7, old, branch=WORKING, result="succeeded"))
    else:
        devops.builds.append(build(7, old, branch=WORKING, status="inProgress", result=None))

    said = _after_push(project)

    assert devops.started == [_started(devops, tip)]
    assert said is not None and said.state == "pending"
    assert run_lock(URL, WORKING, project) is None


def test_an_older_run_of_a_commit_the_branch_holds_decides_past_one_it_lacks(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    """The scheduler and the reader pass over the same runs: the lock the older run kept
    is the one a Push reads, so no other is started."""
    held = _tip(project)
    devops.keeps(build(7, held, branch=WORKING), lock_zip(_KEY, _FILES))
    devops.builds.append(build(8, "ab" * 20, branch=WORKING, status="inProgress", result=None))

    assert _after_push(project) is None

    assert devops.started == []
    kept = run_lock(URL, WORKING, project)
    assert kept is not None and kept.commit == held


def test_the_run_is_of_the_branch_and_commit_the_push_published_whatever_the_clone_became(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    """Between the push landing and the run being started another tab committed, wrote a
    pipeline file with no Package lock run, and switched branch. The run is of what the Push
    published, read from that commit."""
    published = _tip(project)
    _commit(project, "pyproject.toml", _PYPROJECT + b"# another tab's edit, in no push\n")
    _commit(project, "azure-pipelines.yml", b"trigger: none\nstages: []\n")
    _git(project, "checkout", "-q", "-b", "elsewhere")

    said = _after_push(project, published)

    assert devops.started == [_started(devops, published)]
    assert said is not None and said.state == "pending"


def test_the_azure_clis_sign_in_starts_the_run_where_gits_may_not(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    devops.runs_take = {AZ}

    said = _after_push(project)

    assert said is not None and said.state == "pending"
    assert _credentials(devops, "POST build/builds") == [AZ]


def _refused(root: Path) -> str:
    said = _after_push(root)
    assert said is not None and said.state == "not-taken" and said.reason is not None
    return said.reason


def test_a_repository_with_no_pipeline_yet_is_said(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    devops.pipelines = []

    reason = _refused(project)

    assert f"No pipeline runs azure-pipelines.yml on {_REPOSITORY} yet" in reason
    assert devops.started == []


def test_a_pipeline_that_starts_no_run_is_said(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    devops.pipelines = [pipeline(status="paused")]

    assert f"The pipeline motor on {_REPOSITORY} is paused" in _refused(project)
    assert devops.started == []


def test_azure_devops_refusal_to_start_the_run_is_said_in_its_words(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    unknown = "Could not queue the build because there were validation errors or warnings."
    devops.refuse["POST build/builds"] = (400, unknown)

    assert _refused(project) == f"Azure DevOps answered HTTP 400: {unknown}"


def test_no_permission_to_start_a_run_under_either_sign_in_is_said_with_the_way_by_hand(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
) -> None:
    denied = "TF215106: Access denied. The analyst needs Queue builds permissions."
    devops.refuse["POST build/builds"] = (403, denied)

    assert _refused(project) == (
        f"Your account may not use the pipeline's runs on {_REPOSITORY}. Azure DevOps answered "
        f"HTTP 403: {denied} Once it may, Push again. {_BY_HAND}"
    )
    assert _credentials(devops, "POST build/builds") == [GIT, AZ]


def test_a_pipeline_file_written_before_the_setting_is_said_and_no_one_is_asked(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
    sign_in: SignIn,  # noqa: F811
) -> None:
    """Started with a parameter the file does not declare, Azure DevOps would refuse the
    run."""
    _commit(project, "azure-pipelines.yml", _pipeline_file(lock=False))

    reason = _refused(project)

    assert "has no Package lock run" in reason and "haute ci update" in reason
    assert devops.requests == [] and sign_in.asked == []


@pytest.mark.parametrize("what", ["another host", "a file Haute did not write"])
def test_a_remote_no_pipeline_applies_to_starts_nothing_and_says_nothing(
    project: Path,
    devops: AzureDevOps,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    what: str,
) -> None:
    if what == "another host":
        on_azure_repos(monkeypatch, "https://github.com/acme/motor.git")
    else:
        _commit(project, "azure-pipelines.yml", b"trigger: none\nstages: []\n")

    assert lock_run_after_push("origin", project, WORKING, _tip(project)) is None

    assert devops.requests == []
