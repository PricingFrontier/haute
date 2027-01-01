"""Signing in to Azure DevOps' pipelines (specs/git-integration).

A first Push from a company's computer landed on Azure Repos and could do nothing else
there. The sign-in Git holds is for code alone, and the only other one Haute took was the
Azure CLI's, which was not installed and could not be. The Git panel now makes one in the
browser.

azure-identity, urllib and every certificate between them and the two services are real here.
The services, the company's proxy and the browser are ``tests/_microsoft.py``'s; the Azure CLI
is ``tests/_azure_runs.py``'s, absent unless a test says otherwise.
"""

from __future__ import annotations

import logging
import threading
import webbrowser
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from haute import _azure_devops_sign_in, _ci_pipeline, _sign_in_waits
from haute._ci_pipeline import CiPipelineError, sign_in_offered, sign_in_to_pipelines
from haute.cli import cli
from haute.hosted import DATABRICKS_APP_ENV_VARS
from tests._azure_runs import (
    AZ_TOKEN,
    Az,
    az,  # noqa: F401 - the fixture
    gits_sign_in,
    on_azure_repos,
)
from tests._git_helpers import git_run, init_repo
from tests._github_runs import SignIn, sign_in  # noqa: F401 - the fixture
from tests._microsoft import ANALYST, TENANT, URL, Company, company  # noqa: F401 - the fixture
from tests._project import use_project

if TYPE_CHECKING:
    from click.testing import CliRunner
    from fastapi.testclient import TestClient

_WORKING = "pricing/test-user/dev"
_AZURE_CLI = "04b07795-8ddb-461a-bbee-02f9e1bf7b46"
_NOT_SIGNED_IN = (
    "Haute is not signed in to Azure DevOps' pipelines. Press Sign in, then Push again."
)


@pytest.fixture
def project(
    runner: CliRunner,
    tmp_path: Path,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    company: Company,  # noqa: F811
    az: Az,  # noqa: F811
) -> Path:
    """A project ``haute init`` made for Azure DevOps, on a company's computer without the
    Azure CLI, whose ``origin`` is empty and reads as a repository in Azure Repos."""
    az.installed = False
    root = tmp_path / "motor"
    root.mkdir()
    use_project(root)
    made = runner.invoke(cli, ["init", "--target", "databricks", "--ci", "azure-devops"])
    assert made.exit_code == 0, made.output
    init_repo(root)
    git_run(root, "init", "--bare", str(tmp_path / "origin.git"))
    git_run(root, "remote", "add", "origin", str(tmp_path / "origin.git"))
    on_azure_repos(monkeypatch, URL)
    adopted = client.post("/api/git/working-branch", json={"branch": _WORKING, "create": True})
    assert adopted.status_code == 200, adopted.text
    return root


def _offered(client: TestClient) -> bool:
    """Whether the panel offers Sign in beside ``origin``, as its listing says."""
    listed = client.get("/api/git/remotes")
    assert listed.status_code == 200, listed.text
    (origin,) = listed.json()["remotes"]
    return bool(origin["pipeline_sign_in"])


def _pushed(client: TestClient) -> Any:
    """The answer of a Push that landed."""
    pushed = client.post("/api/git/push", json={"remote": "origin"})
    assert pushed.status_code == 200, pushed.text
    return pushed.json()


def _push(client: TestClient) -> dict[str, Any]:
    """What a Push found of the pipeline once the branch had landed."""
    report = _pushed(client)["ci_pipeline"]
    assert isinstance(report, dict)
    return report


def _sign_in(client: TestClient) -> Any:
    return client.post("/api/git/pipeline-sign-in", json={"remote": "origin"})


def _refused(client: TestClient) -> str:
    """Why Sign in made or kept no sign-in, which is then still offered."""
    refused = _sign_in(client)
    assert refused.status_code == 400, refused.text
    detail = refused.json()["detail"]
    assert isinstance(detail, str), detail
    assert _azure_devops_sign_in.held("acme") is None
    assert _offered(client)
    return detail


# ── Signing in, and what it lets a Push do ─────────────────────────


@pytest.mark.usefixtures("project")
def test_signed_in_once_the_next_push_makes_the_pipeline_and_its_policy(
    client: TestClient,
    company: Company,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
) -> None:
    caplog.set_level(logging.DEBUG)
    assert _offered(client)

    first = _push(client)

    assert (first["state"], first["problem"]) == ("unknown", _NOT_SIGNED_IN)
    assert company.browser.opened == []  # A Push never asks.
    assert company.devops.requests == []

    signed_in = _sign_in(client)

    assert signed_in.status_code == 200, signed_in.text
    assert signed_in.json() == client.get("/api/git/remotes").json()
    assert not _offered(client)
    (page,) = company.microsoft.pages
    # The organization's own tenant, so a guest signs in to it and not to their own; the
    # Azure CLI's application; and an account to choose.
    assert (page["tenant"], page["client_id"]) == (TENANT, _AZURE_CLI)
    assert page["prompt"] == "select_account"
    assert company.devops.made == []  # Signing in sends nothing.

    second = _push(client)

    assert (second["state"], second["created"]) == ("ready", ["pipeline", "policy"])
    assert company.devops.made == [
        ("POST pipelines", ANALYST),
        ("POST policy/configurations", ANALYST),
    ]
    assert len(company.browser.opened) == 1
    written = capfd.readouterr()
    for token in company.microsoft.issued:
        for said in (signed_in.text, str(second), caplog.text, written.out, written.err):
            assert token not in said


def test_one_sign_in_has_a_push_start_the_run_that_makes_the_package_lock_too(
    client: TestClient,
    company: Company,  # noqa: F811
    project: Path,
    runner: CliRunner,
    sign_in: SignIn,  # noqa: F811
) -> None:
    """As it was met: a project whose computers bar uv, and a Push that could not use the
    pipeline's runs. Azure DevOps refused the sign-in Git holds, and there was no Azure CLI."""
    settings = project / "haute.toml"
    provider = 'provider = "azure-devops"\n'
    text = settings.read_text(encoding="utf-8")
    assert text.count(provider) == 1
    settings.write_text(
        text.replace(provider, f"{provider}requirements_lock = true\n"), encoding="utf-8"
    )
    updated = runner.invoke(cli, ["ci", "update"])
    assert updated.exit_code == 0, updated.output
    git_run(project, "commit", "-q", "-am", "Have CI make the package lock")
    milestone = client.post("/api/git/commit", json={"message": "Have CI make the package lock"})
    assert milestone.status_code == 200, milestone.text
    gits_sign_in(sign_in)

    first = _pushed(client)

    assert first["ci_pipeline"]["problem"] == _NOT_SIGNED_IN
    assert first["package_lock"]["state"] == "not-taken"
    assert first["package_lock"]["reason"].startswith(f"{_NOT_SIGNED_IN} Or run the pipeline")

    assert _sign_in(client).status_code == 200
    second = _pushed(client)

    assert second["ci_pipeline"]["created"] == ["pipeline", "policy"]
    assert second["package_lock"]["state"] == "pending"
    assert "Push started CI's Package lock run (run 101 of " in second["package_lock"]["reason"]
    assert company.devops.made[-1] == ("POST build/builds", ANALYST)
    (run,) = company.devops.started
    assert run["sourceVersion"] == second["working_sha"]
    assert len(company.browser.opened) == 1


@pytest.mark.usefixtures("project")
@pytest.mark.parametrize(
    ("asked", "opening"),
    [
        ("Azure DevOps", "Azure DevOps could not be reached: "),
        ("Microsoft", "Signing in to Azure DevOps did not finish: "),
    ],
)
def test_a_certificate_this_computer_does_not_trust_is_named_and_no_page_opens(
    client: TestClient,
    company: Company,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    asked: str,
    opening: str,
) -> None:
    """The proxy's certificate is the company's own: with its authority trusted by the
    computer the sign-in above goes through, though the library's own list lacks it. Azure
    DevOps is asked first, through urllib, and Microsoft after it, through the library."""
    monkeypatch.delenv("SSL_CERT_FILE")
    if asked == "Microsoft":
        monkeypatch.setattr(_ci_pipeline, "_tenant", lambda repository: TENANT)

    reason = _refused(client)

    assert reason.startswith(opening)
    assert "CERTIFICATE_VERIFY_FAILED" in reason
    assert company.browser.opened == []


@pytest.mark.usefixtures("project")
def test_an_account_azure_devops_does_not_take_is_said_and_not_kept(
    client: TestClient,
    company: Company,  # noqa: F811
) -> None:
    company.microsoft.account = "someone@elsewhere.example"

    assert _refused(client) == (
        "Azure DevOps did not accept that account for acme. Press Sign in to choose another."
    )

    company.microsoft.account = ANALYST
    assert _sign_in(client).status_code == 200


@pytest.mark.usefixtures("project")
def test_an_account_that_may_not_do_it_is_told_why_and_not_to_sign_in_again(
    client: TestClient,
    company: Company,  # noqa: F811
) -> None:
    """Azure DevOps takes the account, so another sign-in is not what is missing."""
    why = "Access denied. Analyst needs View builds permissions."
    company.devops.forbidden = {"GET git/repositories/motor": why}
    assert _refused(client) == f"Azure DevOps answered HTTP 403: {why}"

    company.devops.forbidden = {"GET build/definitions": why}
    assert _sign_in(client).status_code == 200

    assert _push(client)["problem"] == f"Azure DevOps answered HTTP 403: {why}"
    assert not _offered(client)


@pytest.mark.usefixtures("project")
def test_microsofts_refusal_is_said_in_its_own_words(
    client: TestClient,
    company: Company,  # noqa: F811
) -> None:
    barred = "AADSTS53003: Access has been blocked by Conditional Access policies."
    company.microsoft.refuses = ("access_denied", barred)

    reason = _refused(client)

    assert reason.startswith("Signing in to Azure DevOps did not finish: ")
    assert barred in reason


@pytest.mark.usefixtures("project")
def test_a_page_nobody_finishes_ends_the_wait(
    client: TestClient,
    company: Company,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    company.browser.finishes = False
    with monkeypatch.context() as hurried:
        hurried.setattr(_azure_devops_sign_in, "SIGN_IN_TIMEOUT_SECONDS", 1)
        reason = _refused(client)

    assert reason.startswith("Signing in to Azure DevOps did not finish: Timed out")
    assert len(company.browser.opened) == 1

    company.browser.finishes = True
    assert _sign_in(client).status_code == 200


@pytest.mark.usefixtures("project")
def test_a_page_nobody_finishes_ends_the_wait_as_the_server_stops(
    client: TestClient,
    company: Company,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    company.browser.finishes = False
    opened = company.browser.open

    def stop_once_open(url: str, *args: object, **kwargs: object) -> bool:
        monkeypatch.setattr(_sign_in_waits, "_stopping", True)
        return opened(url)

    monkeypatch.setattr(webbrowser, "open", stop_once_open)
    monkeypatch.setattr(_sign_in_waits, "_stopping", False)

    assert _refused(client) == "Haute is stopping, so it no longer waits for the sign-in."


def test_a_second_press_is_refused_from_the_moment_of_the_first(
    client: TestClient,
    project: Path,
    company: Company,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Azure DevOps was slow to say whose the organization is, and the second press signed in
    meanwhile: the first then opened a page of its own, whose account took the place of the
    one just chosen."""
    real, asked, answers = _ci_pipeline._tenant, threading.Event(), threading.Event()

    def slow(repository: Any) -> str | None:
        asked.set()
        assert answers.wait(60)
        return real(repository)

    monkeypatch.setattr(_ci_pipeline, "_tenant", slow)
    first = threading.Thread(target=sign_in_to_pipelines, args=("origin", project), daemon=True)
    first.start()
    assert asked.wait(60)

    assert _refused(client) == (
        "Haute is already signing in to Azure DevOps. Finish on the page in your browser. If "
        "you closed it, Haute stops waiting after 5 minutes, and you can try again then."
    )

    answers.set()
    first.join(timeout=60)
    assert len(company.browser.opened) == 1
    assert _azure_devops_sign_in.held("acme") is not None


@pytest.mark.parametrize(
    ("named", "asked"),
    [
        ([TENANT], TENANT),
        ([], "organizations"),
        (["00000000-0000-0000-0000-000000000000"], "organizations"),
        ([TENANT, "9b1c7d62-0c55-4d0b-a1de-5f6a7b8c9d0e"], "organizations"),
        (["not a tenant"], "organizations"),
    ],
    ids=["one", "none", "outside Entra ID", "several", "something else"],
)
def test_the_page_is_the_organizations_tenant_where_azure_devops_names_one(
    project: Path,
    company: Company,  # noqa: F811
    named: list[str],
    asked: str,
) -> None:
    company.devops.tenants = named

    sign_in_to_pipelines("origin", project)

    assert [page["tenant"] for page in company.microsoft.pages] == [asked]


# ── A sign-in that ages ────────────────────────────────────────────


@pytest.fixture
def aged(client: TestClient, project: Path, company: Company) -> Iterator[Company]:  # noqa: F811
    """Signed in, with a token that has aged by the time a Push wants it."""
    company.microsoft.lasts = 60
    assert _sign_in(client).status_code == 200
    yield company


def test_an_aged_sign_in_is_renewed_without_asking(client: TestClient, aged: Company) -> None:
    given = len(aged.microsoft.issued)

    assert _push(client)["state"] == "ready"

    assert len(aged.microsoft.issued) > given
    assert len(aged.browser.opened) == 1


def test_a_sign_in_microsoft_no_longer_renews_is_dropped_and_offered_again(
    client: TestClient, aged: Company
) -> None:
    aged.microsoft.renews = False

    report = _push(client)

    assert (report["state"], report["problem"]) == ("unknown", _NOT_SIGNED_IN)
    assert len(aged.browser.opened) == 1  # Still a Push that never asks.
    assert _azure_devops_sign_in.held("acme") is None
    assert _offered(client)


def test_a_sign_in_azure_devops_no_longer_takes_is_dropped_and_offered_again(
    client: TestClient, aged: Company
) -> None:
    aged.devops.members.clear()

    report = _push(client)

    assert (report["state"], report["problem"]) == ("unknown", _NOT_SIGNED_IN)
    assert _azure_devops_sign_in.held("acme") is None
    assert _offered(client)


def test_a_renewal_that_cannot_reach_microsoft_is_said_and_keeps_the_sign_in(
    client: TestClient, aged: Company, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SSL_CERT_FILE")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")

    report = _push(client)

    assert report["state"] == "unknown"
    assert report["problem"].startswith("The sign-in to Azure DevOps could not be renewed: ")
    assert _azure_devops_sign_in.held("acme") is not None
    assert not _offered(client)


# ── When the panel offers it ───────────────────────────────────────


def test_where_the_azure_cli_is_signed_in_nothing_is_offered(
    client: TestClient,
    project: Path,
    company: Company,  # noqa: F811
    az: Az,  # noqa: F811
) -> None:
    az.installed = True
    company.devops.others[f"Bearer {AZ_TOKEN}"] = ANALYST
    assert not _offered(client)

    assert _push(client)["state"] == "ready"

    assert not _offered(client)
    assert company.browser.opened == []


def test_an_azure_cli_whose_sign_in_was_not_taken_is_answered_with_the_offer_until_it_is(
    client: TestClient,
    project: Path,
    company: Company,  # noqa: F811
    az: Az,  # noqa: F811
) -> None:
    """Installed, and signed out or as another company's account: only a Push finds out."""
    az.installed = True
    assert not _offered(client)

    assert _push(client)["problem"] == (
        "Haute is not signed in to Azure DevOps' pipelines. The Azure CLI's sign-in could not "
        "be used: Azure DevOps did not accept your sign-in for acme. Press Sign in, then Push "
        "again."
    )
    assert _offered(client)

    company.devops.others[f"Bearer {AZ_TOKEN}"] = ANALYST
    assert _push(client)["state"] == "ready"
    assert not _offered(client)


def test_the_sign_in_made_in_the_browser_is_used_before_the_azure_clis(
    client: TestClient,
    project: Path,
    company: Company,  # noqa: F811
    az: Az,  # noqa: F811
) -> None:
    az.installed = True
    company.devops.others[f"Bearer {AZ_TOKEN}"] = "another account"
    company.devops.members.add("another account")
    assert _sign_in(client).status_code == 200

    assert _push(client)["state"] == "ready"

    assert {who for _, who in company.devops.made} == {ANALYST}
    assert az.calls == 0


@pytest.mark.parametrize(
    "what",
    ["another host", "no pipeline file", "a file Haute did not write", "no address", "hosted"],
)
def test_nothing_is_offered_where_no_sign_in_could_help(
    project: Path, monkeypatch: pytest.MonkeyPatch, what: str
) -> None:
    assert sign_in_offered(URL, project)
    url: str | None = URL
    if what == "another host":
        url = "https://github.com/acme/motor.git"
    elif what == "no address":
        url = None
    elif what == "no pipeline file":
        (project / "azure-pipelines.yml").unlink()
    elif what == "a file Haute did not write":
        (project / "azure-pipelines.yml").write_text("steps: []\n", encoding="utf-8")
    else:
        _host(monkeypatch)

    assert not sign_in_offered(url, project)


def _host(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in DATABRICKS_APP_ENV_VARS:
        monkeypatch.setenv(name, "set")


def test_a_hosted_app_refuses_to_sign_in_and_its_push_does_not_say_to(
    project: Path,
    company: Company,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _host(monkeypatch)
    hosted = (
        "This hosted app has no sign-in to Azure DevOps' pipelines. A Push from Haute on your "
        "own computer can use one."
    )

    with pytest.raises(CiPipelineError) as raised:
        sign_in_to_pipelines("origin", project)

    assert str(raised.value) == hosted
    assert company.browser.opened == []
    published = git_run(project, "rev-parse", _WORKING)
    report = _ci_pipeline.pipeline_after_push("origin", project, published)
    assert report is not None and report.problem == hosted


def test_a_remote_outside_azure_repos_has_nothing_to_sign_in_to(
    client: TestClient,
    project: Path,
    company: Company,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    on_azure_repos(monkeypatch, "https://github.com/acme/motor.git")

    refused = _sign_in(client)

    assert refused.status_code == 400
    assert refused.json()["detail"] == (
        "'origin' is not a repository in Azure Repos, so it has no pipelines to sign in to."
    )
    assert company.browser.opened == []
