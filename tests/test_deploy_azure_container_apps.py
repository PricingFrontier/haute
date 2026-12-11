"""A pricing API's deploy to Azure Container Apps updates the container app (DPL-13).

Azure is the fake the workbench rollout's tests keep (``FakeHost``): a container app in
single revision mode, whose new revision starts beside the one serving and takes the
requests once Azure finds it ready. Nothing here reaches Azure itself.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from unittest.mock import patch

import click
import pytest

from haute.deploy import _azure_container_apps as azure
from haute.deploy._config import AzureContainerAppsConfig, ContainerConfig, DeployConfig
from haute.deploy._container import ContainerBuildResult, deploy_to_platform_container
from haute.errors import DeployError
from tests._deploy_helpers import make_resolved_deploy
from tests.test_workbench_rollout import ADDRESS, NEW, OLD, FakeClock, FakeHost, HttpAnswer

TAG = "acr.example.io/pricing/motor:abc1234"


def _config(**overrides: object) -> DeployConfig:
    settings: dict[str, object] = {
        "pipeline_file": Path("main.py"),
        "model_name": "motor",
        "target": "azure-container-apps",
        "container": ContainerConfig(
            base_image="python:3.11.9-slim", registry="acr.example.io/pricing"
        ),
        "azure_container_apps": AzureContainerAppsConfig(
            resource_group="rg-pricing", container_app_name="motor"
        ),
        "endpoint_suffix": "-staging",
    }
    settings.update(overrides)
    return DeployConfig(**settings)  # type: ignore[arg-type]


class _Api:
    """The pricing API as a revision's own address answers ``/health``: each request is
    listed, and answered with what the test set."""

    def __init__(self, *answers: HttpAnswer) -> None:
        self.asked: list[str] = []
        self.answers = list(answers)
        self.then = HttpAnswer(200, json.dumps({"status": "ok"}).encode())

    def __call__(self, url: str, headers: Mapping[str, str]) -> HttpAnswer:
        assert not headers, "the scoring app has no sign-in in front of it"
        self.asked.append(url)
        return self.answers.pop(0) if self.answers else self.then


def _update(host: FakeHost, api: _Api, image: str = NEW) -> tuple[str, list[str]]:
    said: list[str] = []
    address = azure.update_app(
        host, "motor-staging", image, say=said.append, get=api, clock=FakeClock().clock()
    )
    return address, said


# ── which app ─────────────────────────────────────────────────────────────────


def test_staging_is_the_app_named_with_the_staging_suffix_as_a_databricks_endpoint_is() -> None:
    assert azure.container_app_name(_config()) == "motor-staging"
    assert azure.container_app_name(_config(endpoint_suffix=None)) == "motor"


@pytest.mark.parametrize("suffix", ["_staging", "-Staging", "--staging", "-staging-", "-" * 40])
def test_a_name_azure_does_not_allow_is_refused_naming_what_made_it(suffix: str) -> None:
    """The staging suffix takes what a Databricks endpoint name takes, which is more than a
    container app's name does."""
    with pytest.raises(DeployError) as refused:
        azure.container_app_name(_config(endpoint_suffix=suffix))

    assert f"'motor{suffix}' is not a name Azure allows a container app" in str(refused.value)
    assert f"followed by the suffix {suffix!r}" in str(refused.value)


@pytest.mark.parametrize("key", ["resource_group", "container_app_name"])
def test_a_table_left_empty_is_refused_naming_the_key(key: str) -> None:
    named = {"resource_group": "rg-pricing", "container_app_name": "motor", key: ""}

    with pytest.raises(DeployError, match=rf"\[deploy\.azure-container-apps\] {key} is empty"):
        azure.container_app_name(_config(azure_container_apps=AzureContainerAppsConfig(**named)))


# ── an app a deploy could not update ──────────────────────────────────────────


@pytest.mark.parametrize(
    ("state", "said"),
    [
        ({"single_revision": False}, "keeps several revisions active"),
        ({"containers": 2}, "runs 2 containers"),
        ({"address": None}, "takes no requests from outside"),
    ],
)
def test_an_app_a_deploy_could_not_update_is_refused(state: dict[str, object], said: str) -> None:
    with pytest.raises(DeployError, match=said):
        azure.checked_app(FakeHost(**state), "motor-staging")


def test_nothing_is_built_for_an_app_a_deploy_could_not_update() -> None:
    resolved = make_resolved_deploy(config=_config())

    with (
        patch("haute.deploy._container.build_and_push_image") as build,
        pytest.raises(DeployError, match="keeps several revisions active"),
    ):
        azure.deploy_to_container_app(resolved, host=FakeHost(single_revision=False))

    build.assert_not_called()


# ── the update ────────────────────────────────────────────────────────────────


def test_the_app_is_updated_and_its_new_revision_asked_at_its_own_address() -> None:
    host, api = FakeHost(), _Api()

    address, said = _update(host, api)

    (made,) = [call for call in host.calls if call[0] == "set_image"]
    revision = f"motor--{made[2]}"
    assert made[1] == NEW
    assert address == f"https://{ADDRESS}"
    # The revision's own address reaches that revision alone, whichever one the app's
    # address is answered by: the app's own is never asked.
    assert api.asked == [f"https://{revision}.{ADDRESS}/health"]
    assert host.ready == revision
    assert host.limits[-1] is None
    assert said[-1] == f"  ✓ The revision {revision} answers /health"


def test_a_revision_that_starts_slowly_is_asked_again() -> None:
    host = FakeHost()
    api = _Api(HttpAnswer(0), HttpAnswer(503), HttpAnswer(200, b'{"status": "starting"}'))

    _update(host, api)

    assert len(api.asked) == 4 and len(set(api.asked)) == 1


def test_a_revision_that_never_answers_is_replaced_by_the_image_before_it() -> None:
    host, api = FakeHost(), _Api()
    api.then = HttpAnswer(503)

    with pytest.raises(DeployError) as failed:
        _update(host, api)

    message = str(failed.value)
    assert "did not answer" in message and "(last answer: HTTP 503)" in message
    assert f"The previous release ({OLD}) runs again" in message
    assert [call[1] for call in host.calls if call[0] == "set_image"] == [NEW, OLD]
    assert host.revisions[host.ready].image == OLD


def test_a_revision_azure_never_serves_is_replaced_too() -> None:
    host, api = FakeHost(), _Api()
    host.settles[NEW] = ("Failed", "Failed")

    with pytest.raises(DeployError, match="was not ready to take the app's requests"):
        _update(host, api)

    assert api.asked == []
    assert host.revisions[host.ready].image == OLD


def test_an_app_that_already_runs_the_image_is_checked_and_not_changed() -> None:
    host, api = FakeHost(NEW), _Api()

    address, said = _update(host, api)

    assert address == f"https://{ADDRESS}"
    assert host.calls == []
    assert api.asked == [f"https://motor--old.{ADDRESS}/health"]
    assert "changing nothing" in said[0]


def test_an_image_named_by_tag_is_refused_since_a_tag_can_be_moved() -> None:
    with pytest.raises(DeployError, match="names no image by digest"):
        _update(FakeHost(), _Api(), image=TAG)


def test_a_deploy_pushes_the_image_then_updates_the_app_to_its_digest() -> None:
    resolved = make_resolved_deploy(config=_config())
    host, api = FakeHost(), _Api()
    built = ContainerBuildResult(
        image_tag=TAG, model_name="motor", model_version="abc1234", build_dir=None
    )

    with (
        patch("haute.deploy._container.build_and_push_image", return_value=built),
        patch("haute.deploy._container._docker_repo_digest", return_value=NEW) as digest,
    ):
        result = azure.deploy_to_container_app(
            resolved, host=host, get=api, clock=FakeClock().clock()
        )

    digest.assert_called_once_with(TAG)
    assert [call[1] for call in host.calls if call[0] == "set_image"] == [NEW]
    assert (result.model_uri, result.model_version) == (TAG, "abc1234")
    assert result.endpoint_url == f"https://{ADDRESS}"


def test_the_platform_deploy_hands_an_azure_project_to_the_update() -> None:
    resolved = make_resolved_deploy(config=_config())

    with patch("haute.deploy._azure_container_apps.deploy_to_container_app") as update:
        deploy_to_platform_container(resolved)

    update.assert_called_once_with(resolved, None, keep_build=False)


def test_an_azure_project_needs_a_registry_before_anything_else() -> None:
    resolved = make_resolved_deploy(
        config=_config(container=ContainerConfig(base_image="python:3.11.9-slim"))
    )

    with (
        patch("haute.deploy._azure_container_apps.deploy_to_container_app") as update,
        pytest.raises(DeployError, match=r"updates its service to it, so it needs a registry"),
    ):
        deploy_to_platform_container(resolved)

    update.assert_not_called()


# ── signing in, and the addresses the checks call ─────────────────────────────


def test_a_job_with_no_sign_in_is_refused_naming_the_commands_and_the_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in (
        "AZURE_SUBSCRIPTION_ID",
        "AZURE_TENANT_ID",
        "AZURE_CLIENT_ID",
        "AZURE_CLIENT_SECRET",
    ):
        monkeypatch.delenv(name, raising=False)

    with pytest.raises(DeployError) as refused:
        azure.open_app(_config(), "motor-staging")

    message = str(refused.value)
    assert message.startswith("haute deploy, haute smoke and haute impact reach the container apps")
    assert "AZURE_SUBSCRIPTION_ID" in message


def test_a_project_without_azures_packages_is_told_how_to_add_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from haute import _workbench_rollout

    def missing(*_args: object, **_kwargs: object) -> None:
        raise ModuleNotFoundError("No module named 'azure.identity'", name="azure.identity")

    monkeypatch.setenv("AZURE_SUBSCRIPTION_ID", "00000000-0000-0000-0000-000000000000")
    for name in ("AZURE_TENANT_ID", "AZURE_CLIENT_ID", "AZURE_CLIENT_SECRET"):
        monkeypatch.setenv(name, "set")
    monkeypatch.setattr(_workbench_rollout, "AzureContainerApps", missing)

    with pytest.raises(DeployError, match=r"uv add 'haute\[azure\]'"):
        azure.open_app(_config(), "motor-staging")


def test_each_apps_address_is_read_from_azure() -> None:
    config = _config(endpoint_suffix=None)
    opened: list[str] = []

    def open_app(_config: DeployConfig, app: str) -> FakeHost:
        opened.append(app)
        return FakeHost()

    with patch.object(azure, "open_app", open_app):
        staging = azure.app_address(config, staging=True)
        production = azure.app_address(config, staging=False)

    assert staging == production == f"https://{ADDRESS}"
    assert opened == ["motor-staging", "motor"]


def test_smoke_and_impact_call_the_apps_azure_names_and_no_setting() -> None:
    from haute.cli._helpers import resolve_transport

    config = _config(endpoint_suffix=None)
    asked: list[bool] = []

    def app_address(_config: DeployConfig, *, staging: bool) -> str:
        asked.append(staging)
        return "https://staging.example" if staging else "https://production.example"

    with patch.object(azure, "app_address", app_address):
        both = resolve_transport(config)
        staging_alone = resolve_transport(config, production=False)

    assert (both.kind, both.staging_url, both.prod_url) == (
        "http",
        "https://staging.example",
        "https://production.example",
    )
    # A smoke test calls staging alone, so production's app is never read for it.
    assert (staging_alone.staging_url, staging_alone.prod_url) == ("https://staging.example", "")
    assert asked == [True, False, True]


@pytest.mark.parametrize("table", ["staging", "production"])
def test_an_address_set_in_haute_toml_is_refused_naming_it(table: str) -> None:
    from dataclasses import replace

    from haute.cli._helpers import resolve_transport

    config = _config(endpoint_suffix=None)
    ci = replace(config.ci, **{f"{table}_endpoint_url": "https://set-by-hand.example"})

    with pytest.raises(click.ClickException) as refused:
        resolve_transport(replace(config, ci=ci))

    assert f"[ci.{table}] endpoint_url is set" in refused.value.message


@pytest.mark.parametrize("command", ["smoke", "impact"])
def test_a_suffix_given_to_smoke_or_impact_is_answered_with_where_staging_is_named(
    tmp_path: Path, command: str
) -> None:
    """Every other HTTP target is sent to `[ci.staging] endpoint_url`, which this target
    refuses: its staging app is named in haute.toml and its address read from Azure."""
    from click.testing import CliRunner

    from haute.cli import cli
    from tests._project import use_project

    use_project(tmp_path)
    runner = CliRunner()
    made = runner.invoke(cli, ["init", "--target", "azure-container-apps", "--ci", "github"])
    assert made.exit_code == 0, made.output

    result = runner.invoke(cli, [command, "--endpoint-suffix", "-staging"])

    assert result.exit_code == 1
    assert "[ci.staging] endpoint_suffix" in result.output
    assert "endpoint_url" not in result.output
