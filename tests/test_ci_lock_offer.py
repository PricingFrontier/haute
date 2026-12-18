"""The editor's offer to have CI make the package lock (specs/git-integration, Having CI make
the lock; specs/pipeline-config, `[ci] requirements_lock`).

Ralph (2026-12-12) chose the editor offering it over the setting on for every project: a
project started where uv is installed and worked on from laptops where it is not has the
setting off, and those laptops have no ``requirements.lock.txt`` to install from. Turning it
on does what a maintainer would do with uv and a terminal, and nothing else: the setting, the
CI files ``haute ci update`` writes with it, and, when the project locks an older Haute than
the editor runs, the editor's version as the least ``pyproject.toml`` asks for, since the CI
files it writes run that Haute's commands.
"""

from __future__ import annotations

import os
import shutil
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

import haute
from haute import _ci_lock_offer, _ci_update
from haute._project_settings import read_project_settings, settings_text_with
from haute._scaffold import CI_FILE_MARK, ci_files, haute_toml
from tests._git_helpers import git_run as _git
from tests._git_helpers import init_repo as _init_repo
from tests._project import use_project

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

DEV = "pricing/test-user/dev"
RUNNING = "0.9.0"
_REAL_WHICH = shutil.which

_STAGING_AND_PRODUCTION = """[ci.staging]
# The suffix the staging endpoint's name ends in.
endpoint_suffix = "-staging"

[ci.production]
# Approvals live on this environment.
environment = "production"
"""


def _uv_lock(version: str | None) -> str:
    package = (
        ""
        if version is None
        else f'\n[[package]]\nname = "haute"\nversion = "{version}"\n'
        'source = { registry = "https://pypi.org/simple" }\n'
    )
    return f'version = 1\nrequires-python = ">=3.11"\n{package}'


def _pyproject(requirement: str | None) -> str:
    dependencies = "" if requirement is None else f'\n    "{requirement}",\n    "polars>=1",\n'
    return (
        '[project]\nname = "pricing"\nversion = "0.1.0"\nrequires-python = ">=3.11"\n'
        f"dependencies = [{dependencies}]\n"
    )


def _settings(provider: str = "github") -> str:
    text = haute_toml("pricing", "databricks", provider, "3.11")
    # The generated [ci.staging] alone, replaced by one with comments and [ci.production].
    head, _, _ = text.partition("[ci.staging]")
    return head + _STAGING_AND_PRODUCTION


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A project set up with uv: GitHub CI as ``haute ci update`` wrote it with the setting
    off, a lock of Haute 0.8.0, committed on ``main``; this computer has no uv and runs
    Haute :data:`RUNNING`."""
    root = _init_repo(tmp_path)
    _write(root, "haute.toml", _settings())
    _write(root, "pyproject.toml", _pyproject("haute[databricks]>=0.8.0"))
    _write(root, "uv.lock", _uv_lock("0.8.0"))
    _write(root, ".python-version", "3.11\n")
    for rel, text in ci_files(
        "databricks", "github", python_version="3.11", production_environment="production"
    ).items():
        _write(root, rel, text)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "project")
    use_project(root)
    monkeypatch.setattr(
        shutil, "which", lambda name, *a, **k: None if name == "uv" else _REAL_WHICH(name, *a, **k)
    )
    monkeypatch.setattr(haute, "__version__", RUNNING)
    return root


def _adopt(client: TestClient) -> None:
    res = client.post("/api/git/working-branch", json={"branch": DEV, "create": True})
    assert res.status_code == 200, res.text


def _offered(client: TestClient) -> bool:
    res = client.get("/api/git/working-branch")
    assert res.status_code == 200, res.text
    return bool(res.json()["ci_lock_offer"])


def _turn_on(client: TestClient) -> dict[str, object]:
    res = client.post("/api/git/ci-lock", json={"working_branch": DEV})
    assert res.status_code == 200, res.text
    return dict(res.json())


def _refused(client: TestClient) -> str:
    res = client.post("/api/git/ci-lock", json={"working_branch": DEV})
    assert res.status_code == 400, res.text
    return str(res.json()["detail"])


def _setting(root: Path) -> object:
    settings = read_project_settings(root)
    assert settings is not None
    ci = settings.table("ci")
    assert ci is not None
    return ci.get("requirements_lock")


def _unrecorded(root: Path) -> str:
    """What git sees changed in the project, but the editor's own state folder."""
    return _git(root, "status", "--porcelain", "--", ".", ":(exclude).haute")


def _head_message(root: Path, rev: str = "HEAD") -> str:
    return _git(root, "log", "-1", "--format=%s", rev)


def _changed_in(root: Path, rev: str = "HEAD") -> set[str]:
    return set(_git(root, "show", "--name-only", "--format=", rev).split())


# ---------------------------------------------------------------------------
# When it is offered
# ---------------------------------------------------------------------------


def test_offered_on_a_computer_without_uv_in_a_project_with_ci_and_the_setting_off(
    client: TestClient, project: Path
) -> None:
    _adopt(client)
    assert _offered(client) is True


def test_not_offered_before_a_working_branch_is_chosen(client: TestClient, project: Path) -> None:
    assert _offered(client) is False


def test_not_offered_where_uv_is_installed(
    client: TestClient, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _adopt(client)
    monkeypatch.setattr(
        shutil,
        "which",
        lambda name, *a, **k: "/usr/bin/uv" if name == "uv" else _REAL_WHICH(name, *a, **k),
    )
    assert _offered(client) is False


def test_not_offered_in_a_hosted_session(
    client: TestClient, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from haute import _project_storage

    _adopt(client)
    monkeypatch.setattr(_project_storage, "state_volume_configured", lambda: True)
    assert _offered(client) is False


@pytest.mark.parametrize(
    ("swap", "why"),
    [
        (('provider = "github"', 'provider = "none"'), "no CI to make the lock"),
        (('provider = "github"\n', 'provider = "github"\nrequirements_lock = true\n'), "on"),
    ],
)
def test_not_offered_without_ci_or_with_the_setting_on(
    client: TestClient, project: Path, swap: tuple[str, str], why: str
) -> None:
    text = (project / "haute.toml").read_text(encoding="utf-8")
    assert swap[0] in text, why
    _write(project, "haute.toml", text.replace(swap[0], swap[1], 1))
    _adopt(client)
    assert _offered(client) is False


def _on_provider(project: Path, provider: str) -> None:
    """The project's ``[ci] provider`` changed to *provider*, committed."""
    text = (project / "haute.toml").read_text(encoding="utf-8")
    _write(
        project, "haute.toml", text.replace('provider = "github"', f'provider = "{provider}"', 1)
    )
    _git(project, "commit", "-qam", f"CI on {provider}")


def test_not_offered_and_refused_where_ci_cannot_make_the_lock(
    client: TestClient, project: Path
) -> None:
    """GitLab has no CI lock (specs/pipeline-config, ``[ci] requirements_lock``): the offer
    is not made, and Have CI make it, asked directly, is refused in words with nothing
    written."""
    _on_provider(project, "gitlab")
    _adopt(client)
    head = _git(project, "rev-parse", "HEAD")

    assert _offered(client) is False
    detail = " ".join(_refused(client).split())

    assert "CI cannot make the package lock on GitLab" in detail
    _nothing_written(project, head)
    assert _setting(project) is None


def test_offered_on_azure_devops_where_have_ci_make_it_writes_the_lock_run(
    client: TestClient, project: Path
) -> None:
    """Azure DevOps' runs keep a lock Push reads (Ralph, 2026-12-17): the offer is made, and
    Have CI make it writes the pipeline with its Package lock run."""
    _on_provider(project, "azure-devops")
    _adopt(client)

    assert _offered(client) is True
    _turn_on(client)

    assert _setting(project) is True
    expected = ci_files(
        "databricks",
        "azure-devops",
        python_version="3.11",
        production_environment="production",
        requirements_lock=True,
    )
    pipeline = (project / "azure-pipelines.yml").read_text(encoding="utf-8")
    assert pipeline == expected["azure-pipelines.yml"]
    assert "  - name: packageLock\n" in pipeline
    assert _offered(client) is False


def test_not_offered_where_the_settings_cannot_be_read(client: TestClient, project: Path) -> None:
    _adopt(client)
    _write(project, "haute.toml", "[ci\n")
    assert _offered(client) is False


def test_offered_while_the_deploy_settings_would_refuse_a_deploy(
    client: TestClient, project: Path
) -> None:
    """Second branch review X1-2: the offer read the whole deploy configuration for two
    ``[ci]`` settings, so a container target whose base image is not pinned, which that
    configuration refuses, failed every Git readiness request. The offer reads ``[ci]``
    alone; Have CI make it, which writes the CI files the deploy settings shape, is then
    refused in that setting's own words."""
    text = (project / "haute.toml").read_text(encoding="utf-8")
    assert 'target = "databricks"' in text
    container = text.replace('target = "databricks"', 'target = "container"', 1)
    _write(project, "haute.toml", container + '\n[deploy.container]\nbase_image = "python:3.11"\n')
    _adopt(client)

    assert _offered(client) is True
    assert "base_image" in _refused(client)


def test_have_ci_make_it_from_a_tab_the_project_has_moved_on_from_writes_nothing(
    client: TestClient, project: Path
) -> None:
    """Second branch review P06-1: the request named no branch, so a tab still showing the
    working branch another tab had switched away from recorded the CI files on the branch it
    switched to. The tab's branch is held to the project's under the repository lock, as a
    save's is, and the request is refused before anything is written."""
    _adopt(client)
    res = client.post(
        "/api/git/working-branch", json={"branch": "pricing/test-user/other", "create": True}
    )
    assert res.status_code == 200, res.text
    head = _git(project, "rev-parse", "HEAD")

    res = client.post("/api/git/ci-lock", json={"working_branch": DEV})

    assert res.status_code == 409, res.text
    assert res.json()["detail"]["error_code"] == "branch_changed"
    _nothing_written(project, head)
    assert _setting(project) is None


def test_not_now_hides_it_until_the_server_restarts(client: TestClient, project: Path) -> None:
    _adopt(client)
    res = client.post("/api/git/ci-lock/dismiss")
    assert res.status_code == 200, res.text
    assert res.json()["ci_lock_offer"] is False
    assert _offered(client) is False
    _ci_lock_offer.clear()  # what a restart forgets
    assert _offered(client) is True


# ---------------------------------------------------------------------------
# What Have CI make it writes
# ---------------------------------------------------------------------------


def test_the_setting_is_set_and_the_rest_of_haute_toml_kept_as_written(
    client: TestClient, project: Path
) -> None:
    before = (project / "haute.toml").read_text(encoding="utf-8")
    _adopt(client)
    _turn_on(client)
    after = (project / "haute.toml").read_text(encoding="utf-8")
    assert _setting(project) is True
    assert after.replace("requirements_lock = true\n", "", 1) == before
    assert _STAGING_AND_PRODUCTION in after


def test_settings_text_with_sets_one_key_of_a_table_with_sub_tables(project: Path) -> None:
    text = settings_text_with(project, "ci", "requirements_lock", True)
    ci_part = text[text.index("[ci]") :]
    assert ci_part.index("requirements_lock = true") < ci_part.index("[ci.staging]")
    assert _STAGING_AND_PRODUCTION in text


def test_the_ci_files_are_haute_ci_updates_with_the_setting_on(
    client: TestClient, project: Path
) -> None:
    _adopt(client)
    _turn_on(client)
    expected = ci_files(
        "databricks",
        "github",
        python_version="3.11",
        production_environment="production",
        requirements_lock=True,
    )
    for rel, text in expected.items():
        assert (project / rel).read_text(encoding="utf-8") == text, rel
    assert "haute ci lock" in (project / ".github/workflows/ci.yml").read_text(encoding="utf-8")


def test_the_files_are_recorded_as_one_save_the_next_commit_takes(
    client: TestClient, project: Path
) -> None:
    _adopt(client)
    body = _turn_on(client)
    assert _head_message(project) == "Have CI make the package lock"
    recorded = _changed_in(project)
    assert {"haute.toml", "pyproject.toml", ".github/workflows/ci.yml"} <= recorded
    assert set(body["files"]) == recorded  # type: ignore[arg-type]
    assert _unrecorded(project) == ""
    # A save on the ledger, not a milestone: the working branch has not moved.
    assert _git(project, "rev-parse", DEV) == _git(project, "rev-parse", "main")


def test_an_edit_not_yet_in_version_history_is_recorded_before_the_rewrite(
    client: TestClient, project: Path
) -> None:
    _adopt(client)
    ci_yml = project / ".github/workflows/ci.yml"
    edited = ci_yml.read_text(encoding="utf-8") + "# a line added by hand\n"
    _write(project, ".github/workflows/ci.yml", edited)
    _turn_on(client)
    assert _head_message(project, "HEAD~1") == "Updated project files"
    assert _git(project, "show", "HEAD~1:.github/workflows/ci.yml") + "\n" == edited
    assert "# a line added by hand" not in ci_yml.read_text(encoding="utf-8")


def test_a_ci_file_haute_wrote_that_the_new_set_does_not_hold_is_removed(
    client: TestClient, project: Path
) -> None:
    stale = ".github/workflows/release-dev.yml"
    _write(project, stale, f"{CI_FILE_MARK}\nname: release-dev\n")
    _git(project, "add", stale)
    _git(project, "commit", "-q", "-m", "a workbench workflow")
    _adopt(client)
    body = _turn_on(client)
    assert not (project / stale).exists()
    assert stale in body["files"]  # type: ignore[operator]
    assert _git(project, "ls-tree", "--name-only", "HEAD", stale) == ""


# ---------------------------------------------------------------------------
# The project's Haute
# ---------------------------------------------------------------------------


def _requirement(root: Path) -> str:
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    return str(project["dependencies"][0])


def test_an_older_locked_haute_is_raised_to_the_editors_with_its_extras_kept(
    client: TestClient, project: Path
) -> None:
    _adopt(client)
    body = _turn_on(client)
    assert _requirement(project) == f"haute[databricks]>={RUNNING}"
    assert body["haute_requirement"] == f"haute[databricks]>={RUNNING}"
    assert '"polars>=1"' in (project / "pyproject.toml").read_text(encoding="utf-8")


def test_a_lock_of_the_editors_haute_leaves_the_requirement(
    client: TestClient, project: Path
) -> None:
    _write(project, "uv.lock", _uv_lock(RUNNING))
    _git(project, "commit", "-qam", "locked")
    _adopt(client)
    before = (project / "pyproject.toml").read_bytes()
    body = _turn_on(client)
    assert (project / "pyproject.toml").read_bytes() == before
    assert body["haute_requirement"] is None
    assert "pyproject.toml" not in body["files"]  # type: ignore[operator]


def test_a_requirement_that_refuses_the_editors_haute_is_raised_though_the_lock_holds_it(
    client: TestClient, project: Path
) -> None:
    """Codex review R2-4: a pin edited below the locked Haute, never locked again, would have
    CI's ``uv lock`` go back to the old Haute, which has no ``haute ci lock``; the
    requirement is raised whatever the lock holds."""
    _write(project, "uv.lock", _uv_lock(RUNNING))
    _write(project, "pyproject.toml", _pyproject("haute==0.8.0"))
    _git(project, "commit", "-qam", "pinned below the lock")
    _adopt(client)
    body = _turn_on(client)
    assert body["haute_requirement"] == f"haute>={RUNNING}"
    assert _requirement(project) == f"haute>={RUNNING}"


@pytest.mark.parametrize(
    ("requirement", "raised"),
    [
        ("haute", None),
        ("haute==0.8.0", f"haute>={RUNNING}"),
    ],
)
def test_with_no_lock_the_requirement_is_raised_only_when_it_refuses_the_editors_haute(
    client: TestClient, project: Path, requirement: str, raised: str | None
) -> None:
    (project / "uv.lock").unlink()
    _write(project, "pyproject.toml", _pyproject(requirement))
    _git(project, "add", "-A")
    _git(project, "commit", "-q", "-m", "no lock")
    _adopt(client)
    body = _turn_on(client)
    assert body["haute_requirement"] == raised
    assert _requirement(project) == (raised or requirement)


# ---------------------------------------------------------------------------
# Refusals: nothing written
# ---------------------------------------------------------------------------


def _nothing_written(root: Path, head: str) -> None:
    assert _git(root, "rev-parse", "HEAD") == head
    assert _unrecorded(root) == ""


def test_a_newer_locked_haute_is_refused(client: TestClient, project: Path) -> None:
    _write(project, "uv.lock", _uv_lock("1.0.0"))
    _git(project, "commit", "-qam", "newer")
    _adopt(client)
    head = _git(project, "rev-parse", "HEAD")
    detail = _refused(client)
    assert "1.0.0" in detail and RUNNING in detail
    _nothing_written(project, head)


def test_a_development_build_is_refused(
    client: TestClient, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(haute, "__version__", "0.9.0.dev3+gabc1234")
    _adopt(client)
    head = _git(project, "rev-parse", "HEAD")
    assert "0.9.0.dev3+gabc1234" in _refused(client)
    _nothing_written(project, head)


def test_no_haute_requirement_is_refused(client: TestClient, project: Path) -> None:
    _write(project, "pyproject.toml", _pyproject(None))
    _git(project, "commit", "-qam", "no haute")
    _adopt(client)
    head = _git(project, "rev-parse", "HEAD")
    assert "haute" in _refused(client)
    _nothing_written(project, head)


def test_a_ci_file_haute_did_not_write_is_refused(client: TestClient, project: Path) -> None:
    _write(project, ".github/workflows/ci.yml", "name: our own checks\n")
    _git(project, "commit", "-qam", "our own CI")
    _adopt(client)
    head = _git(project, "rev-parse", "HEAD")
    assert ".github/workflows/ci.yml" in _refused(client)
    _nothing_written(project, head)
    assert _setting(project) is None


def test_a_refusal_haute_ci_update_makes_is_said_in_its_words(
    client: TestClient, project: Path
) -> None:
    text = (project / "haute.toml").read_text(encoding="utf-8")
    _write(
        project, "haute.toml", text.replace('endpoint_suffix = "-staging"', 'endpoint_suffix = ""')
    )
    _git(project, "commit", "-qam", "empty suffix")
    _adopt(client)
    head = _git(project, "rev-parse", "HEAD")
    assert "[ci.staging] endpoint_suffix in haute.toml" in _refused(client)
    _nothing_written(project, head)


def test_a_settings_file_linked_outside_the_project_is_refused_and_left_alone(
    client: TestClient, project: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """Codex review R2-1: Have CI make it writes through the project's path rules, as the
    editor's other writes of project files do: a ``haute.toml`` that is a hard link to a file
    outside the project is refused, and neither it nor anything else is written."""
    outside = tmp_path_factory.mktemp("outside") / "haute.toml"
    outside.write_bytes((project / "haute.toml").read_bytes())
    (project / "haute.toml").unlink()
    os.link(outside, project / "haute.toml")
    _adopt(client)
    head = _git(project, "rev-parse", "HEAD")
    before = outside.read_bytes()
    assert "haute.toml is a hard link" in _refused(client)
    assert outside.read_bytes() == before
    _nothing_written(project, head)


class _Stopped(BaseException):
    """A stop that is not an error, as a killed process makes: nothing catches it."""


def test_no_offer_while_the_clone_is_interrupted_and_again_once_retry_puts_it_back(
    client: TestClient, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Have CI make it stopped part-way leaves the clone interrupted (second branch review
    P04-2): the banner is not shown until Retry finishes the save or, as here, the ledger not
    having moved, puts it back, which offers it again. A file that cannot be written and a
    stop at each point are held by ``tests/test_git_operations.py``'s
    ``TestSavesThatWriteTheProjectsOwnFiles``."""
    from haute import _git_operation as git_operation
    from haute._git_state import read_operation

    _adopt(client)
    real = git_operation._perform

    def stops_before_the_first_step(step: Any, files: Any, project_root: Path, cwd: Any) -> None:
        record = read_operation(project_root)
        if record is not None and record.operation == "ci-lock":
            raise _Stopped
        real(step, files, project_root, cwd)

    monkeypatch.setattr(git_operation, "_perform", stops_before_the_first_step)
    with pytest.raises(_Stopped):
        _ci_lock_offer.turn_on_ci_lock(project)
    monkeypatch.setattr(git_operation, "_perform", real)

    assert _offered(client) is False
    readiness = client.get("/api/git/working-branch").json()
    assert readiness["state"] == "interrupted"
    assert readiness["errors"][0].startswith("Having CI make the package lock stopped part-way: ")

    retried = client.post("/api/git/interrupted/retry")

    assert retried.status_code == 200, retried.text
    assert _setting(project) is None
    assert _unrecorded(project) == ""
    assert _offered(client) is True


def test_the_files_are_worked_out_from_the_pending_saves_not_the_working_branch(
    client: TestClient, project: Path
) -> None:
    """Codex review R2-10: from the working branch, the plan was worked out from its files and
    the saves then checked out the save history, whose pending saves hold others, and wrote
    the plan over them. The save history is checked out first, so a pending save's change to
    haute.toml is kept beside the setting."""
    from haute._git import commit_save

    _adopt(client)
    text = (project / "haute.toml").read_text(encoding="utf-8")
    _write(project, "haute.toml", text.replace("[ci]\n", "[ci]\n# Kept from a pending save.\n"))
    commit_save(["haute.toml"], DEV, cwd=project)
    _git(project, "checkout", "-q", DEV)

    _turn_on(client)

    written = (project / "haute.toml").read_text(encoding="utf-8")
    assert "# Kept from a pending save." in written
    assert _setting(project) is True


def test_a_github_folder_linked_outside_the_project_is_left_as_it_is(
    project: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """Codex review R2-1, second round: the empty GitHub folders a project's CI files no
    longer need are removed under the project's path rules, so a ``.github`` that is a link
    or junction to a folder outside is never followed, and that folder's empty
    ``workflows`` survives. Have CI make it writes GitHub's files alone now (Azure DevOps
    and GitLab have no CI lock), so the shared step is held here as ``haute ci update``
    takes it for a GitLab project."""
    from haute._ci_update import remove_empty_github_folders

    _git(project, "rm", "-rq", ".github")
    outside = tmp_path_factory.mktemp("outside")
    (outside / "workflows").mkdir()
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(outside), str(project / ".github"))
    else:
        (project / ".github").symlink_to(outside, target_is_directory=True)

    remove_empty_github_folders(project, keep=[".gitlab-ci.yml"])

    assert (outside / "workflows").is_dir()
    assert (project / ".github").exists()


def test_no_git_identity_is_refused(
    client: TestClient, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _adopt(client)
    monkeypatch.setattr(_ci_lock_offer, "get_identity", lambda cwd=None: (None, None))
    head = _git(project, "rev-parse", "HEAD")
    assert "name and email" in _refused(client)
    _nothing_written(project, head)


# ---------------------------------------------------------------------------
# The [ci] table in every shape the settings take
# ---------------------------------------------------------------------------

_PROJECT_TABLE = '[project]\nname = "pricing"\n'


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        (_PROJECT_TABLE, _PROJECT_TABLE + "\n[ci]\nrequirements_lock = true\n"),
        (
            _PROJECT_TABLE + '\n[ci.staging]\nendpoint_suffix = "-staging"\n',
            _PROJECT_TABLE
            + '\n[ci]\nrequirements_lock = true\n\n[ci.staging]\nendpoint_suffix = "-staging"\n',
        ),
        (
            'ci = {provider = "github"}\n\n' + _PROJECT_TABLE,
            'ci = {provider = "github",requirements_lock = true}\n\n' + _PROJECT_TABLE,
        ),
        # Second branch review P05-6: [ci] split by another table was refused.
        (
            _PROJECT_TABLE
            + '\n[ci]\nprovider = "github"\n\n[safety]\nimpact_dataset = ""\n'
            + '\n[ci.staging]\nendpoint_suffix = "-staging"\n',
            _PROJECT_TABLE
            + '\n[ci]\nprovider = "github"\nrequirements_lock = true\n\n[safety]\n'
            + 'impact_dataset = ""\n\n[ci.staging]\nendpoint_suffix = "-staging"\n',
        ),
    ],
    ids=["no-table", "only-sub-tables", "inline", "split"],
)
def test_settings_text_with_sets_the_key_in_whatever_shape_the_table_has(
    tmp_path: Path, settings: str, expected: str
) -> None:
    _write(tmp_path, "haute.toml", settings)
    text = settings_text_with(tmp_path, "ci", "requirements_lock", True)
    assert text == expected


def test_a_project_with_no_ci_table_is_offered_and_turned_on(
    client: TestClient, project: Path
) -> None:
    """With no [ci] table the provider is GitHub's, as ``haute ci update`` reads it."""
    text = (project / "haute.toml").read_text(encoding="utf-8")
    head, _, _ = text.partition("[ci]")
    _write(project, "haute.toml", head)
    _git(project, "commit", "-qam", "no ci table")
    _adopt(client)
    assert _offered(client) is True
    _turn_on(client)
    assert _setting(project) is True


@pytest.mark.parametrize(
    ("requirement", "sources"),
    [
        ("haute @ https://example.com/haute-0.8.0-py3-none-any.whl", ""),
        ("haute>=0.8.0", '\n[tool.uv.sources]\nhaute = { path = "../haute", editable = true }\n'),
    ],
    ids=["link", "uv-source"],
)
def test_haute_from_a_path_or_a_link_is_refused(
    client: TestClient, project: Path, requirement: str, sources: str
) -> None:
    _write(project, "pyproject.toml", _pyproject(requirement) + sources)
    _git(project, "commit", "-qam", "haute from elsewhere")
    _adopt(client)
    head = _git(project, "rev-parse", "HEAD")
    assert "a path or a link" in _refused(client)
    _nothing_written(project, head)


def test_haute_from_a_package_index_the_project_names_is_turned_on(
    client: TestClient, project: Path
) -> None:
    """Codex review R2-7: a ``[tool.uv.sources]`` entry that only picks the index Haute comes
    from, a company's own, keeps a released package and a version bound."""
    index = (
        '\n[tool.uv.sources]\nhaute = { index = "company" }\n\n'
        '[[tool.uv.index]]\nname = "company"\nurl = "https://packages.example.com/simple"\n'
    )
    _write(project, "pyproject.toml", _pyproject("haute[databricks]>=0.8.0") + index)
    _git(project, "commit", "-qam", "haute from the company's index")
    _adopt(client)
    body = _turn_on(client)
    assert body["haute_requirement"] == f"haute[databricks]>={RUNNING}"
    assert _setting(project) is True


# ---------------------------------------------------------------------------
# Raising the haute requirement: the lower bound alone (second branch review P05-1, P05-2).
# The raise is haute._ci_update's, which haute ci update and haute init share (P05-3).
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("given", "clauses"),
    [
        ("haute==0.8.0", {">=0.9.0"}),
        ("haute~=0.8.0", {">=0.9.0"}),
        ("haute>=0.8,<2", {"<2", ">=0.9.0"}),
        ("haute>0.7,!=0.8.1", {"!=0.8.1", ">=0.9.0"}),
        ("haute~=0.9.0", {"~=0.9.0", ">=0.9.0"}),
    ],
)
def test_only_the_lower_bound_is_raised_and_the_rest_kept(given: str, clauses: set[str]) -> None:
    from packaging.requirements import Requirement
    from packaging.version import Version

    raised = _ci_update.raised_lower_bound(Requirement(given), Version(RUNNING))

    assert {str(clause) for clause in raised.specifier} == clauses


def test_extras_and_markers_are_kept_when_the_bound_is_raised() -> None:
    from packaging.requirements import Requirement
    from packaging.version import Version

    given = Requirement('haute[databricks]>=0.8 ; python_version >= "3.11"')

    raised = _ci_update.raised_lower_bound(given, Version(RUNNING))

    assert raised.extras == {"databricks"}
    assert str(raised.marker) == 'python_version >= "3.11"'


@pytest.mark.parametrize(
    ("given", "says"),
    [
        ("haute>=1.0.0", "newer than this Haute 0.9.0"),
        ("haute==1.2.0", "newer than this Haute 0.9.0"),
        ("haute>0.9.0", "newer than this Haute 0.9.0"),
        ("haute<0.9", "excludes this Haute 0.9.0 by more than its lower bound"),
        ("haute>=0.8,!=0.9.0", "excludes this Haute 0.9.0 by more than its lower bound"),
    ],
)
def test_a_requirement_raising_its_lower_bound_cannot_satisfy_is_refused(
    given: str, says: str
) -> None:
    """``haute>=1.0.0`` awaiting its lock was lowered to the editor's Haute, and an upper
    bound or an exclusion was dropped: neither is raising a lower bound."""
    from packaging.requirements import Requirement
    from packaging.version import Version

    with pytest.raises(_ci_update.HauteRequirementError, match=says):
        _ci_update.raised_lower_bound(Requirement(given), Version(RUNNING))


@pytest.mark.parametrize(
    ("requirement", "says"),
    [
        (
            "haute>=1.0.0",
            "asks for haute>=1.0.0, newer than this editor's Haute 0.9.0. Install that Haute on "
            "this computer and turn it on from there.",
        ),
        (
            "haute<0.9",
            "asks for haute<0.9, which excludes this editor's Haute 0.9.0 by more than its lower "
            "bound: change it to allow 0.9.0, then turn it on.",
        ),
    ],
)
def test_a_requirement_the_raise_cannot_ready_is_said_in_the_editors_words(
    client: TestClient, project: Path, requirement: str, says: str
) -> None:
    """The refusal is ``haute ci update``'s, said of the editor's Haute and of turning it on."""
    _write(project, "pyproject.toml", _pyproject(requirement))
    _git(project, "commit", "-qam", "a requirement the raise cannot ready")
    _adopt(client)
    head = _git(project, "rev-parse", "HEAD")

    assert says in _refused(client)
    _nothing_written(project, head)


def test_every_haute_requirement_a_project_splits_by_markers_is_raised(
    client: TestClient, project: Path
) -> None:
    # Markers in single quotes: _pyproject writes each requirement in a TOML string.
    text = _pyproject("haute>=0.8.0 ; sys_platform == 'win32'").replace(
        '    "polars>=1",\n',
        '    "haute[databricks]>=0.8.0 ; sys_platform != \'win32\'",\n    "polars>=1",\n',
    )
    _write(project, "pyproject.toml", text)
    _git(project, "commit", "-qam", "split by markers")
    _adopt(client)

    body = _turn_on(client)

    dependencies = tomllib.loads((project / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]["dependencies"]
    assert dependencies[:2] == [
        f'haute>={RUNNING}; sys_platform == "win32"',
        f'haute[databricks]>={RUNNING}; sys_platform != "win32"',
    ]
    assert body["haute_requirement"] == "; ".join(dependencies[:2])


def test_a_lock_split_by_markers_holding_a_newer_haute_is_refused(
    client: TestClient, project: Path
) -> None:
    _write(project, "uv.lock", _uv_lock("0.8.0") + _uv_lock("1.0.0").split("\n", 1)[1])
    _git(project, "commit", "-qam", "two locked")
    _adopt(client)

    assert "locks Haute 1.0.0, newer than this editor's" in _refused(client)
