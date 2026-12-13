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

from haute._workbench_rollout import Recorded, RolloutError, _recorded
from haute.deploy import _azure_container_apps as azure
from haute.deploy._config import AzureContainerAppsConfig, ContainerConfig, DeployConfig
from haute.deploy._container import ContainerBuildResult, deploy_to_platform_container
from haute.errors import DeployError
from tests._deploy_helpers import make_resolved_deploy
from tests.test_workbench_rollout import (
    ADDRESS,
    COMMIT,
    NEW,
    OLD,
    FakeClock,
    FakeHost,
    HttpAnswer,
)

TAG = "acr.example.io/pricing/motor:abc1234"
#: An image's version: its tag, the short form of the commit it was built from.
RELEASE = "abc1234"
#: The image IT's setup puts on a production app before its first release, as the docs
#: give it: of another repository than the project's, and recorded by nothing.
PLACEHOLDER = "mcr.microsoft.com/k8se/quickstart:latest"
#: The project a promotion is run in.
_PROJECT = Path("motor-pricing")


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


def _update(host: FakeHost, api: _Api, image: str = NEW) -> tuple[azure.Updated, list[str]]:
    said: list[str] = []
    updated = azure.update_app(
        host,
        "motor-staging",
        image,
        release=RELEASE,
        commit=COMMIT,
        say=said.append,
        get=api,
        clock=FakeClock().clock(),
    )
    return updated, said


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

    updated, said = _update(host, api)

    (made,) = [call for call in host.calls if call[0] == "set_image"]
    revision = f"motor--{made[2]}"
    assert made[1] == NEW
    # The app's address, and the revision that serves the image, which a release record names.
    assert updated == azure.Updated(f"https://{ADDRESS}", revision)
    # The revision's own address reaches that revision alone, whichever one the app's
    # address is answered by: the app's own is never asked.
    assert api.asked == [f"https://{revision}.{ADDRESS}/health"]
    assert host.ready == revision
    assert host.limits[-1] is None
    assert said[-2] == f"  ✓ The revision {revision} answers /health"


def test_a_deploy_records_its_release_on_the_app_once_the_revision_answers() -> None:
    """The record is what the production step takes the image from: the image by digest,
    its version and the commit it was built from, as Azure tags beside the app's own."""
    host, api = FakeHost(), _Api()

    _, said = _update(host, api)

    assert _recorded(host.tags) == Recorded(NEW, RELEASE, COMMIT)
    assert host.tags["owner"] == "pricing"
    # After the check, never before: a revision that fails is not a release.
    assert [call[0] for call in host.calls] == ["set_image", "record"]
    assert said[-1] == f"  ✓ Recorded release {RELEASE} on motor-staging"


def test_a_change_made_before_the_record_is_not_recorded_over() -> None:
    host = FakeHost()

    def another_writer(url: str, headers: Mapping[str, str]) -> HttpAnswer:
        host.latest = "motor--theirs"
        return HttpAnswer(200, json.dumps({"status": "ok"}).encode())

    with pytest.raises(DeployError) as failed:
        azure.update_app(
            host,
            "motor-staging",
            NEW,
            release=RELEASE,
            commit=COMMIT,
            say=lambda _line: None,
            get=another_writer,
            clock=FakeClock().clock(),
        )

    assert "motor--theirs" in str(failed.value)
    assert "nothing was recorded or undone" in str(failed.value)
    assert "haute-image" not in host.tags


def test_a_record_azure_refuses_fails_saying_the_app_runs_the_image_unrecorded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nothing is undone: the revision serves. The refusal says to run the deploy again,
    which builds an image of its own, since a build stamps its time into the image (second
    branch review P01-3: it said the re-run changed nothing)."""
    host, api = FakeHost(), _Api()

    def refused(recorded: Recorded) -> None:
        raise RolloutError("Azure could not record the release on the Container App motor.")

    monkeypatch.setattr(host, "record", refused)

    with pytest.raises(DeployError) as failed:
        _update(host, api)

    message = str(failed.value)
    assert "Azure could not record the release" in message
    assert f"motor-staging runs {NEW}" in message
    assert "Run the deploy again, which builds an image of its own" in message
    assert [call[1] for call in host.calls if call[0] == "set_image"] == [NEW]
    assert host.revisions[host.ready].image == NEW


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
    # A revision that failed is not a release: nothing is recorded.
    assert "haute-image" not in host.tags


def test_a_revision_azure_never_serves_is_replaced_too() -> None:
    host, api = FakeHost(), _Api()
    host.settles[NEW] = ("Failed", "Failed")

    with pytest.raises(DeployError, match="was not ready to take the app's requests"):
        _update(host, api)

    assert api.asked == []
    assert host.revisions[host.ready].image == OLD


def test_an_app_that_already_runs_the_image_is_checked_and_not_changed() -> None:
    host, api = FakeHost(NEW), _Api()

    updated, said = _update(host, api)

    assert updated == azure.Updated(f"https://{ADDRESS}", "motor--old")
    assert host.changes() == []
    assert api.asked == [f"https://motor--old.{ADDRESS}/health"]
    assert "changing nothing" in said[0]
    # A re-run after a record Azure refused finds the app on the image, and records it.
    assert host.calls == [("record", NEW, RELEASE, COMMIT)]


def test_a_release_already_recorded_is_not_written_again() -> None:
    host = FakeHost(NEW)
    host.record(Recorded(NEW, RELEASE, COMMIT))
    host.calls.clear()

    _update(host, _Api())

    assert host.calls == []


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
        patch.object(azure, "checked_out_commit", return_value=COMMIT) as head,
    ):
        result = azure.deploy_to_container_app(
            resolved, host=host, get=api, clock=FakeClock().clock()
        )

    digest.assert_called_once_with(TAG)
    head.assert_called_once_with(resolved.project_root)
    assert [call[1] for call in host.calls if call[0] == "set_image"] == [NEW]
    # The image's version and the commit checked out, for the production step to take.
    assert host.calls[-1] == ("record", NEW, "abc1234", COMMIT)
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


# ── a release that could not be recorded, refused before anything is built ────


def _deploy(resolved: object, host: FakeHost, commit: str | None = COMMIT) -> object:
    with patch.object(azure, "checked_out_commit", return_value=commit):
        return azure.deploy_to_container_app(
            resolved,  # type: ignore[arg-type]
            host=host,
            get=_Api(),
            clock=FakeClock().clock(),
        )


def test_an_app_with_no_room_for_the_record_is_refused_before_anything_is_built() -> None:
    """Azure allows a resource 50 tags. Found after the push, the app would run an image
    its record does not name."""
    host = FakeHost()
    host.tags = {f"team-tag-{number}": "x" for number in range(48)}

    with (
        patch("haute.deploy._container.build_and_push_image") as build,
        pytest.raises(DeployError) as refused,
    ):
        _deploy(make_resolved_deploy(config=_config()), host)

    assert "motor-staging has 48 Azure tags" in str(refused.value)
    # The release's three tags: the checks write none.
    assert "its release in 3 of the 50 Azure allows" in str(refused.value)
    build.assert_not_called()


def test_an_image_whose_name_no_tag_holds_is_refused_before_anything_is_built() -> None:
    registry = "acr.example.io/" + "p" * 200
    config = _config(container=ContainerConfig(base_image="python:3.11.9-slim", registry=registry))

    with (
        patch("haute.deploy._container.build_and_push_image") as build,
        pytest.raises(DeployError) as refused,
    ):
        _deploy(make_resolved_deploy(config=config), FakeHost())

    assert "past the 256 an Azure tag holds" in str(refused.value)
    assert "shorter registry path" in str(refused.value)
    build.assert_not_called()


def test_a_deploy_in_a_checkout_naming_no_commit_is_refused_before_anything_is_built() -> None:
    with (
        patch("haute.deploy._container.build_and_push_image") as build,
        pytest.raises(DeployError, match="git names none here"),
    ):
        _deploy(make_resolved_deploy(config=_config()), FakeHost(), commit=None)

    build.assert_not_called()


# ── production takes the image the run checked ───────────────────────────────


def _checked(image: str = NEW, commit: str = COMMIT) -> object:
    """The impact analysis's record of *image* on the staging app, for *commit*."""
    from haute.deploy._release_record import AppImage, passed, staged

    first = staged(
        target="azure-container-apps",
        model="motor",
        commit=commit,
        artefact=AppImage(app="motor-staging", image=image, version=RELEASE, revision="r1"),
        environ={},
    )
    return passed(passed(first, "smoked", environ={}), "checked", environ={})


def _promote(
    production: FakeHost, record: object = None, api: _Api | None = None, **settings: object
) -> tuple[object, list[str]]:
    said: list[str] = []
    with (
        patch.object(azure, "checked_out_commit", return_value=COMMIT) as head,
        patch("haute.deploy._container.build_and_push_image") as build,
        # Staging is never read: production takes the image the record names.
        patch.object(azure, "open_app", side_effect=AssertionError("an app was opened")),
    ):
        result = azure.promote_to_container_app(
            _config(endpoint_suffix=None, **settings),
            _PROJECT,
            _checked() if record is None else record,  # type: ignore[arg-type]
            said.append,
            host=production,
            get=api or _Api(),
            clock=FakeClock().clock(),
        )
    build.assert_not_called()
    head.assert_called_once_with(_PROJECT)
    return result, said


def test_production_is_updated_to_the_image_the_run_checked_and_nothing_is_built() -> None:
    """On the Azure rig (2026-12-11) staging and production ran two digests of one commit:
    each stage built its own image, so the one the smoke test and the impact analysis
    checked was never the one released. Now production takes the image the run's impact
    analysis recorded, whatever staging runs by then (second branch review X4-2)."""
    from haute.deploy._release_record import AppImage

    production = FakeHost(PLACEHOLDER)

    result, said = _promote(production)

    made = [call for call in production.calls if call[0] == "set_image"]
    assert [call[1] for call in made] == [NEW]
    assert production.revisions[production.ready].image == NEW
    # Production records the same release, by the same digest.
    assert _recorded(production.tags) == Recorded(NEW, RELEASE, COMMIT)
    assert (result.model_name, result.model_version, result.model_uri) == (  # type: ignore[attr-defined]
        "motor",
        RELEASE,
        NEW,
    )
    assert result.endpoint_url == f"https://{ADDRESS}"  # type: ignore[attr-defined]
    assert result.artefact == AppImage(  # type: ignore[attr-defined]
        app="motor", image=NEW, version=RELEASE, revision=f"motor--{made[0][2]}"
    )
    assert said[0] == f"  ✓ The run checked {NEW} for commit {COMMIT[:12]}"


def test_a_production_step_run_again_changes_nothing() -> None:
    production = FakeHost(PLACEHOLDER)
    _promote(production)
    production.calls.clear()

    _, said = _promote(production)

    assert production.calls == []
    assert "changing nothing" in said[1]


def test_a_record_of_another_commit_is_refused_and_nothing_changes() -> None:
    production = FakeHost(OLD)

    with pytest.raises(DeployError, match="production is released from the commit its run"):
        _promote(production, _checked(commit="b" * 40))

    assert production.calls == []


def test_a_project_with_no_staging_app_has_nothing_to_take() -> None:
    from haute.deploy._config import CIConfig

    with pytest.raises(DeployError, match=r"\[ci\.staging\] endpoint_suffix is empty"):
        _promote(FakeHost(OLD), ci=CIConfig(staging_endpoint_suffix=""))


def test_a_production_app_that_could_not_be_updated_is_refused() -> None:
    with pytest.raises(DeployError, match="keeps several revisions active"):
        _promote(FakeHost(OLD, single_revision=False))


def test_a_promotion_in_a_checkout_naming_no_commit_is_refused() -> None:
    with (
        patch.object(azure, "checked_out_commit", return_value=None),
        pytest.raises(DeployError, match="git names none here"),
    ):
        azure.promote_to_container_app(
            _config(endpoint_suffix=None),
            _PROJECT,
            _checked(),  # type: ignore[arg-type]
            host=FakeHost(OLD),
        )


@pytest.mark.parametrize("target", ["container", "aws-ecs", "gcp-run"])
def test_a_target_that_puts_nothing_into_service_has_nothing_to_release(target: str) -> None:
    from haute.deploy import promote_staging

    config = DeployConfig(
        pipeline_file=Path("main.py"),
        model_name="motor",
        target=target,
        container=ContainerConfig(base_image="python:3.11.9-slim", registry="acr.example.io"),
    )

    with pytest.raises(DeployError) as refused:
        promote_staging(config, Path("checked.json"))

    assert "--from-staging" in str(refused.value)
    assert "azure-container-apps" in str(refused.value)
    assert target in str(refused.value)


# ── an app that could not pull the image, refused before anything is built ────


@pytest.mark.parametrize(
    "registries",
    [(), ("other.azurecr.io",)],
    ids=["no registry set", "another registry set"],
)
def test_an_app_with_no_registry_set_on_it_is_refused_before_anything_is_built(
    registries: tuple[str, ...],
) -> None:
    """On the Azure rig (2026-12-11) an app IT had not let pull from the registry failed
    its first deploy only after the image was built and pushed, and the job then spent ten
    minutes putting back a placeholder that never served. Ralph, asked whether a deploy
    should look first: "Yes." """
    host = FakeHost(registries=registries)

    with (
        patch("haute.deploy._container.build_and_push_image") as build,
        pytest.raises(DeployError) as refused,
    ):
        _deploy(make_resolved_deploy(config=_config()), host)

    message = str(refused.value)
    assert "The container app motor-staging has no registry acr.example.io set on it" in message
    # What to ask IT for, with the app and its resource group named.
    assert "AcrPull" in message
    assert (
        "az containerapp registry set --name motor-staging --resource-group rg-pricing "
        "--server acr.example.io --identity system" in message
    )
    build.assert_not_called()
    assert host.calls == []


def test_the_registry_is_the_images_host_whatever_its_case_or_its_path() -> None:
    config = _config(
        container=ContainerConfig(
            base_image="python:3.11.9-slim", registry="ACR.Example.io/pricing/team"
        )
    )
    built = ContainerBuildResult(
        image_tag="acr.example.io/pricing/team/motor:abc1234",
        model_name="motor",
        model_version="abc1234",
        build_dir=None,
    )

    with (
        patch("haute.deploy._container.build_and_push_image", return_value=built),
        patch("haute.deploy._container._docker_repo_digest", return_value=NEW),
    ):
        _deploy(make_resolved_deploy(config=config), FakeHost())


def test_production_that_could_not_pull_the_checked_image_is_refused_and_not_changed() -> None:
    """The registry is the one the checked image is in, wherever haute.toml now points."""
    production = FakeHost(PLACEHOLDER, registries=())

    with pytest.raises(DeployError) as refused:
        _promote(production)

    assert "The container app motor has no registry acr.example.io set on it" in str(refused.value)
    assert production.calls == []


def test_the_smoke_test_and_the_impact_analysis_read_an_address_whatever_registry_is_set() -> None:
    """They change nothing and pull nothing: the check is the deploy's own."""
    state = azure.checked_app(FakeHost(registries=()), "motor-staging")

    assert state.address == ADDRESS


# ── the run's release record ──────────────────────────────────────────────────


def _record_of(revision: str = "motor--old", image: str = NEW) -> object:
    """The staging deploy's record of *image* on *revision* of the staging app."""
    from haute.deploy._release_record import AppImage, staged

    return staged(
        target="azure-container-apps",
        model="motor",
        commit=COMMIT,
        artefact=AppImage(app="motor-staging", image=image, version=RELEASE, revision=revision),
        environ={},
    )


def test_a_staging_deploys_result_names_the_image_and_the_revision_that_runs_it() -> None:
    """specs/deploy, Production releases what the approved run checked: the record a staging
    deploy writes names the app, the image by digest, its version and the revision."""
    from haute.deploy._release_record import AppImage

    resolved = make_resolved_deploy(config=_config())
    built = ContainerBuildResult(
        image_tag=TAG, model_name="motor", model_version="abc1234", build_dir=None
    )
    for host in (FakeHost(), FakeHost(NEW)):
        with (
            patch("haute.deploy._container.build_and_push_image", return_value=built),
            patch("haute.deploy._container._docker_repo_digest", return_value=NEW),
            patch.object(azure, "checked_out_commit", return_value=COMMIT),
        ):
            result = azure.deploy_to_container_app(
                resolved, host=host, get=_Api(), clock=FakeClock().clock()
            )
        made = [call[2] for call in host.calls if call[0] == "set_image"]
        # A deploy that changed nothing names the revision already running the image.
        revision = f"motor--{made[0]}" if made else "motor--old"
        assert result.artefact == AppImage(
            app="motor-staging", image=NEW, version="abc1234", revision=revision
        )


def test_staging_that_runs_the_recorded_revision_is_held() -> None:
    azure.runs_record(_record_of(), host=FakeHost(NEW))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("host", "record", "says"),
    [
        (FakeHost(NEW), _record_of(revision="motor--earlier"), "no longer runs the revision"),
        (FakeHost(OLD), _record_of(), "is not serving the image this run deployed"),
    ],
)
def test_staging_that_runs_anything_else_is_refused(
    host: FakeHost, record: object, says: str
) -> None:
    with pytest.raises(DeployError, match=says):
        azure.runs_record(record, host=host)  # type: ignore[arg-type]


@pytest.mark.parametrize(("active", "provisioning"), [(False, "Provisioned"), (True, "Failed")])
def test_a_recorded_revision_inactive_or_unprovisioned_is_refused(
    active: bool, provisioning: str
) -> None:
    from dataclasses import replace

    host = FakeHost(NEW)
    host.revisions["motor--old"] = replace(
        host.revisions["motor--old"], active=active, provisioning=provisioning
    )
    with pytest.raises(DeployError, match="is not serving the image this run deployed"):
        azure.runs_record(_record_of(), host=host)  # type: ignore[arg-type]


def test_a_check_scores_the_recorded_revision_at_its_own_address_never_the_apps() -> None:
    from dataclasses import replace

    host = FakeHost(NEW)
    address = azure.revision_address(_record_of(), host=host)  # type: ignore[arg-type]
    assert address == f"https://motor--old.{ADDRESS}"
    assert address != f"https://{ADDRESS}"

    host.revisions["motor--old"] = replace(host.revisions["motor--old"], address=None)
    with pytest.raises(DeployError, match="no address of its own"):
        azure.revision_address(_record_of(), host=host)  # type: ignore[arg-type]


def test_production_is_held_to_the_commit_its_app_records() -> None:
    """The production step reads the release recorded on the production app before it
    changes anything, and holds the record's commit to it (Never behind what production
    runs); a refusal changes nothing."""
    production = FakeHost(OLD)
    production.record(Recorded(OLD, "older", "c" * 40))
    refused = DeployError("Production runs commit cccccccccccc, which comes after")

    with (
        patch.object(azure, "not_behind", side_effect=refused) as held,
        pytest.raises(DeployError, match="which comes after"),
    ):
        _promote(production)

    assert held.call_args.args[:3] == (COMMIT, ("c" * 40,), _PROJECT)
    assert "haute-commit" in held.call_args.kwargs["untag"]
    assert not [call for call in production.calls if call[0] == "set_image"]


def test_production_with_no_recorded_release_is_held_to_nothing() -> None:
    production = FakeHost(PLACEHOLDER)

    with patch.object(azure, "not_behind") as held:
        _promote(production)

    assert held.call_args.args[:3] == (COMMIT, (), _PROJECT)


#: A later release than the record's, put into service by a production step that could not
#: record it.
LATER = "acr.example.io/pricing/motor@sha256:" + "b" * 64


def test_an_app_serving_a_release_its_record_does_not_name_is_refused() -> None:
    """Confirmation round of the second branch review, release finding 2: production ran A
    and recorded it; B went into service and its record could not be written, so the app
    serves B under A's record. Releasing A's run again passed the commit check against A's
    record and put B's older predecessor back. Now the app serving an image its record does
    not name is refused before anything is compared or changed."""
    from dataclasses import replace

    production = FakeHost(OLD)
    production.record(Recorded(OLD, "older", COMMIT))
    production.revisions["motor--old"] = replace(production.revisions["motor--old"], image=LATER)
    production.calls.clear()

    with (
        patch.object(azure, "not_behind", side_effect=AssertionError("compared")),
        pytest.raises(DeployError) as refused,
    ):
        _promote(production, _checked(image=OLD))

    said = str(refused.value)
    assert f"serves {LATER}, which its record does not name (it names {OLD})" in said
    assert "Run the production step that released it again, which records it" in said
    assert production.calls == []


def test_an_app_serving_an_unrecorded_release_of_the_project_is_refused() -> None:
    """The first production release whose record could not be written leaves the app serving
    an image with no record: that is not Microsoft's placeholder, whatever its repository.
    A later release may move the project's images (the confirmation round's resumed review:
    a repository other than the released image's was read as the placeholder, so the older
    run went back in)."""
    moved = "acr.example.io/pricing/motor-v2@sha256:" + "b" * 64
    for serving in (LATER, moved):
        production = FakeHost(serving)

        with pytest.raises(DeployError) as refused:
            _promote(production)

        said = str(refused.value)
        assert f"serves {serving}, which no record on it names" in said
        assert f"put Microsoft's sample image ({azure.PLACEHOLDER_IMAGE}) on the app" in said
        assert production.calls == []


@pytest.mark.parametrize(
    "placeholder",
    [PLACEHOLDER, "mcr.microsoft.com/azuredocs/containerapps-helloworld:latest"],
)
def test_microsofts_sample_image_with_no_record_runs_nothing_recorded(placeholder: str) -> None:
    production = FakeHost(placeholder)

    with patch.object(azure, "not_behind") as held:
        _promote(production)

    assert held.call_args.args[:3] == (COMMIT, (), _PROJECT)
    assert _recorded(production.tags) == Recorded(NEW, RELEASE, COMMIT)


def test_the_setup_puts_on_the_app_the_placeholder_production_knows() -> None:
    """The image the Azure page's setup gives a new app is one production reads as running
    nothing recorded, and the one its refusal names."""
    import re

    page = Path(__file__).parents[1] / "docs" / "deployment" / "targets" / "azure.md"
    given = re.findall(r"--image (\S+)", page.read_text(encoding="utf-8"))
    assert given == [azure.PLACEHOLDER_IMAGE]
    assert azure._repository(given[0]) in azure.PLACEHOLDER_REPOSITORIES


def test_the_production_step_that_could_not_record_run_again_records_it() -> None:
    """The way out the refusal names: the step that released the image the app serves, run
    again, finds it serving, changes nothing and records it."""
    production = FakeHost(NEW)
    production.record(Recorded(OLD, "older", "c" * 40))
    production.calls.clear()

    with patch.object(azure, "not_behind"):
        _, said = _promote(production)

    assert [call[0] for call in production.calls] == ["record"]
    assert _recorded(production.tags) == Recorded(NEW, RELEASE, COMMIT)
    assert "changing nothing" in said[1]
