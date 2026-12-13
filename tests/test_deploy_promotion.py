"""What the targets that release production from what staging's checks passed share
(``haute.deploy._promotion``): the artefact a staging deploy records, staging held to a
record, and where a check scores it, dispatched to each target's own (specs/deploy,
Production releases what the approved run checked). Each target's side is a stand-in here;
its own module's tests hold it."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest

from haute.deploy import _promotion
from haute.deploy._config import (
    AzureContainerAppsConfig,
    CIConfig,
    ContainerConfig,
    DatabricksConfig,
    DeployConfig,
)
from haute.deploy._mlflow import DeployResult
from haute.deploy._release_record import AppImage, ModelVersion, staged
from haute.errors import DeployError

COMMIT = "e" * 40
IMAGE = "acr.example.io/motor@sha256:" + "a" * 64
APP = AppImage(app="motor-staging", image=IMAGE, version="eeeeeee", revision="motor-staging--r1")
VERSION = ModelVersion(
    endpoint="motor-staging",
    model="pricing.models.motor-staging",
    version="7",
    version_id="mv-7",
    metastore_id="ms-1",
)


def _azure(**ci: object) -> DeployConfig:
    return DeployConfig(
        pipeline_file=Path("main.py"),
        model_name="motor",
        target="azure-container-apps",
        container=ContainerConfig(base_image="python:3.11.9-slim", registry="acr.example.io"),
        azure_container_apps=AzureContainerAppsConfig(
            resource_group="rg-pricing", container_app_name="motor"
        ),
        ci=CIConfig(**ci),  # type: ignore[arg-type]
    )


def _databricks() -> DeployConfig:
    return DeployConfig(
        pipeline_file=Path("main.py"),
        model_name="motor",
        endpoint_name="motor",
        target="databricks",
        databricks=DatabricksConfig(catalog="pricing", schema="models"),
    )


def _record(artefact: AppImage | ModelVersion) -> Any:
    target = "azure-container-apps" if isinstance(artefact, AppImage) else "databricks"
    return staged(target=target, model="motor", commit=COMMIT, artefact=artefact, environ={})


def _result(artefact: AppImage | ModelVersion | None) -> DeployResult:
    return DeployResult(
        model_name="motor", model_version="1", model_uri="u", endpoint_url=None, artefact=artefact
    )


def test_a_staging_deploys_artefact_is_what_its_result_names() -> None:
    assert _promotion.staged_artefact(_azure(), _result(APP)) == APP
    assert _promotion.staged_artefact(_databricks(), _result(VERSION)) == VERSION


@pytest.mark.parametrize(
    ("config", "artefact"),
    [
        (
            DeployConfig(
                pipeline_file=Path("main.py"),
                model_name="motor",
                target="container",
                container=ContainerConfig(base_image="python:3.11.9-slim"),
            ),
            APP,
        ),
        (_azure(), None),
    ],
    ids=["a target that builds in production", "a deploy that named nothing"],
)
def test_a_deploy_that_hands_no_record_on_is_refused(
    config: DeployConfig, artefact: AppImage | None
) -> None:
    with pytest.raises(DeployError, match="writes no release record"):
        _promotion.staged_artefact(config, _result(artefact))


def test_staging_on_azure_is_held_through_the_records_app() -> None:
    host = object()
    with (
        patch("haute.deploy._azure_container_apps.open_app", return_value=host) as opened,
        patch("haute.deploy._azure_container_apps.runs_record") as runs,
    ):
        _promotion.hold_staging(_azure(), _record(APP))

    opened.assert_called_once()
    assert opened.call_args.args[1] == "motor-staging"
    runs.assert_called_once()
    assert runs.call_args.kwargs == {"host": host}


def test_a_record_of_another_app_than_the_projects_staging_is_refused() -> None:
    other = AppImage(app="motor-candidate", image=IMAGE, version="eeeeeee", revision="r1")
    with (
        patch("haute.deploy._azure_container_apps.open_app") as opened,
        pytest.raises(DeployError, match="the container app motor-candidate, and this project's"),
    ):
        _promotion.hold_staging(_azure(), _record(other))
    opened.assert_not_called()


def test_a_project_whose_staging_and_production_are_one_app_is_refused() -> None:
    with pytest.raises(DeployError, match=r"\[ci\.staging\] endpoint_suffix is empty"):
        _promotion.hold_staging(_azure(staging_endpoint_suffix=""), _record(APP))


def test_staging_on_databricks_is_held_through_both_workspaces() -> None:
    serving, registry = SimpleNamespace(name="serving"), SimpleNamespace(name="registry")
    with (
        patch(
            "haute.deploy._mlflow._resolve_mlflow_databricks",
            return_value=("databricks", "databricks-uc"),
        ),
        patch("haute.deploy._databricks_serving.serving_workspace_client", return_value=serving),
        patch(
            "haute.deploy._databricks_promotion.registry_workspace", return_value=registry
        ) as held,
        patch("haute.deploy._databricks_promotion.serves_record") as serves,
    ):
        record = _record(VERSION)
        _promotion.hold_staging(_databricks(), record)

    held.assert_called_once_with("databricks-uc")
    serves.assert_called_once_with(record, workspace=serving, registry=registry)


def test_a_check_scores_azure_at_the_recorded_revisions_address() -> None:
    host = object()
    with (
        patch("haute.deploy._azure_container_apps.open_app", return_value=host) as opened,
        patch(
            "haute.deploy._azure_container_apps.revision_address",
            return_value="https://motor-staging--r1.example",
        ) as address,
    ):
        assert (
            _promotion.check_address(_azure(), _record(APP)) == "https://motor-staging--r1.example"
        )

    assert opened.call_args.args[1] == "motor-staging"
    assert address.call_args.kwargs == {"host": host}


def test_a_check_scores_databricks_at_the_recorded_endpoint() -> None:
    assert _promotion.check_address(_databricks(), _record(VERSION)) == "motor-staging"


# -- never behind what production runs ------------------------------------------------------

_GIT = (
    "git",
    "-c",
    "user.name=Test",
    "-c",
    "user.email=test@example.invalid",
    "-c",
    "commit.gpgsign=false",
    "-c",
    "init.defaultBranch=main",
)
_UNTAG = "the haute-commit tag from the container app motor"


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        [*_GIT, *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


def _commit(repo: Path, name: str) -> str:
    (repo / f"{name}.txt").write_text(name, encoding="utf-8")
    _git(repo, "add", f"{name}.txt")
    _git(repo, "commit", "-q", "-m", name)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def history(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """main: a, b, c; and d, a commit on another history from a (as after a rewrite)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    commits = {"a": _commit(repo, "a")}
    commits["b"] = _commit(repo, "b")
    commits["c"] = _commit(repo, "c")
    _git(repo, "checkout", "-q", "-b", "rewritten", commits["a"])
    commits["d"] = _commit(repo, "d")
    _git(repo, "checkout", "-q", "main")
    return repo, commits


@pytest.mark.parametrize(
    ("running", "released"),
    [((), "b"), (("b",), "b"), (("a",), "b"), (("a", "b"), "c")],
    ids=["production runs nothing", "the same commit", "a commit before it", "two before"],
)
def test_a_release_at_or_after_what_production_runs_goes_ahead(
    history: tuple[Path, dict[str, str]], running: tuple[str, ...], released: str
) -> None:
    repo, commits = history
    _promotion.not_behind(
        commits[released], [commits[each] for each in running], repo, untag=_UNTAG
    )


def test_a_run_behind_what_production_runs_is_refused_naming_the_revert(
    history: tuple[Path, dict[str, str]],
) -> None:
    """On the rig (builds 72 and 73) the earlier of two waiting runs, approved after the
    later was released, put its own older build back."""
    repo, commits = history
    with pytest.raises(DeployError) as refused:
        _promotion.not_behind(commits["b"], [commits["c"]], repo, untag=_UNTAG)
    said = str(refused.value)
    assert f"Production runs commit {commits['c'][:12]}, which comes after this run's" in said
    assert commits["b"][:12] in said
    assert "revert the change on main" in said


def test_a_run_on_another_history_is_refused_naming_the_tag_to_remove(
    history: tuple[Path, dict[str, str]],
) -> None:
    repo, commits = history
    with pytest.raises(DeployError, match="is on another history") as refused:
        _promotion.not_behind(commits["b"], [commits["d"]], repo, untag=_UNTAG)
    assert f"remove {_UNTAG}" in str(refused.value)


def test_a_commit_the_history_does_not_hold_is_refused(
    history: tuple[Path, dict[str, str]],
) -> None:
    repo, commits = history
    with pytest.raises(DeployError, match="does not hold"):
        _promotion.not_behind(commits["b"], ["f" * 40], repo, untag=_UNTAG)


def test_a_checkout_of_the_latest_commit_alone_is_refused(
    history: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    """A provider's default checkout holds the commit built and nothing before it."""
    repo, commits = history
    shallow = tmp_path / "shallow"
    _git(tmp_path, "clone", "-q", "--depth", "1", repo.as_uri(), str(shallow))
    with pytest.raises(DeployError, match="check the repository out with its whole history"):
        _promotion.not_behind(commits["c"], [commits["a"]], shallow, untag=_UNTAG)


def test_a_comparison_git_cannot_make_is_refused_not_read_as_no(
    history: tuple[Path, dict[str, str]],
) -> None:
    repo, commits = history
    with pytest.raises(DeployError, match="git could not compare commits"):
        _promotion._is_ancestor("f" * 40, commits["a"], repo)
