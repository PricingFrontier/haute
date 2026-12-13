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
    """Nothing is undone: the revision serves. A re-run finds the app on the image, changes
    nothing and records it."""
    host, api = FakeHost(), _Api()

    def refused(recorded: Recorded) -> None:
        raise RolloutError("Azure could not record the release on the Container App motor.")

    monkeypatch.setattr(host, "record", refused)

    with pytest.raises(DeployError) as failed:
        _update(host, api)

    message = str(failed.value)
    assert "Azure could not record the release" in message
    assert f"motor-staging runs {NEW}" in message
    assert "run the deploy again" in message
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
    # The release's three, and the two staging's checks record their passes in.
    assert "its release and its checks in 5 of the 50 Azure allows" in str(refused.value)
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


# ── production takes the image staging runs ──────────────────────────────────


def _staged(
    image: str = NEW, running: str | None = None, *, passed: bool = True, **record: str
) -> FakeHost:
    """The staging app after a deploy of ``COMMIT``: on *running* (*image* unless given),
    with *image* recorded as its release and, with *passed*, as what its checks, the smoke
    test then the impact analysis, passed."""
    host = FakeHost(running or image)
    host.record(
        Recorded(
            **{"image": image, "release": RELEASE, "commit": COMMIT, **record},
            smoke_passed=image if passed else None,
            checked=image if passed else None,
        )
    )
    host.calls.clear()
    return host


def _promote(
    staging: FakeHost, production: FakeHost, api: _Api | None = None, **settings: object
) -> tuple[object, list[str]]:
    said: list[str] = []
    with (
        patch.object(azure, "checked_out_commit", return_value=COMMIT) as head,
        patch("haute.deploy._container.build_and_push_image") as build,
    ):
        result = azure.promote_to_container_app(
            _config(endpoint_suffix=None, **settings),
            _PROJECT,
            said.append,
            staging_host=staging,
            host=production,
            get=api or _Api(),
            clock=FakeClock().clock(),
        )
    build.assert_not_called()
    # The commit staging's record is held to is the one checked out in the project.
    head.assert_called_once_with(_PROJECT)
    return result, said


def test_production_is_updated_to_the_image_staging_runs_and_nothing_is_built() -> None:
    """On the Azure rig (2026-12-11) staging and production ran two digests of one commit:
    each stage built its own image, so the one the smoke test and the impact analysis
    checked was never the one released. Ralph: "Prod should use staging." """
    staging, production = _staged(), FakeHost(OLD)

    result, said = _promote(staging, production)

    assert [call[1] for call in production.calls if call[0] == "set_image"] == [NEW]
    assert production.revisions[production.ready].image == NEW
    # Production records the same release, by the same digest.
    assert _recorded(production.tags) == Recorded(NEW, RELEASE, COMMIT)
    assert staging.calls == []
    assert (result.model_name, result.model_version, result.model_uri) == (  # type: ignore[attr-defined]
        "motor",
        RELEASE,
        NEW,
    )
    assert result.endpoint_url == f"https://{ADDRESS}"  # type: ignore[attr-defined]
    assert said[0] == f"  ✓ Staging (motor-staging) runs {NEW} for commit {COMMIT[:12]}"


def test_a_production_step_run_again_changes_nothing() -> None:
    staging, production = _staged(), FakeHost(OLD)
    _promote(staging, production)
    production.calls.clear()

    _, said = _promote(staging, production)

    assert production.calls == []
    assert "changing nothing" in said[1]


def test_an_image_staging_s_checks_have_not_passed_is_not_released() -> None:
    """Codex codebase audit A10-1: production took whatever image staging ran for the
    commit. A staging deploy run again for the same commit, whose checks failed, left an
    image the production workflow approved from the earlier passing run would release.
    Production takes only an image staging's checks recorded a pass on."""
    staging, production = _staged(passed=False), FakeHost(OLD)

    with pytest.raises(DeployError) as refused:
        _promote(staging, production)

    assert f"runs {NEW}, which staging's checks" in str(refused.value)
    assert production.calls == []


def test_a_deploy_s_new_release_clears_the_pass_its_checks_recorded() -> None:
    """The pass names the image it was recorded on, and a deploy writing a new release
    removes it, so the new image waits for its own checks."""
    host, api = FakeHost(OLD), _Api()
    host.record(Recorded(OLD, RELEASE, COMMIT, checked=OLD))

    _update(host, api)

    recorded = _recorded(host.tags)
    assert recorded is not None and (recorded.image, recorded.checked) == (NEW, None)


def test_staging_s_checks_record_their_passes_only_on_the_image_they_checked() -> None:
    staging = _staged(passed=False)
    with patch.object(azure, "checked_out_commit", return_value=COMMIT):
        for check in ("smoke", "impact"):
            checked = azure.staged_image(_config(), _PROJECT, check, staging_host=staging)
            assert azure.record_checked(_config(), _PROJECT, checked, check, staging_host=staging)
        recorded = _recorded(staging.tags)
        assert recorded is not None
        assert (recorded.smoke_passed, recorded.checked) == (NEW, NEW)

        # A deploy changed staging while a check ran: nothing is recorded.
        changed = _staged("acr.example/motor@sha256:" + "c" * 64, passed=False)
        assert not azure.record_checked(_config(), _PROJECT, NEW, "smoke", staging_host=changed)
        recorded = _recorded(changed.tags)
        assert recorded is not None and recorded.smoke_passed is None


def test_the_impact_analysis_checks_only_an_image_the_smoke_test_passed() -> None:
    """Codex review D2-5 and R1-6: a deploy landing between one run's smoke test and its
    impact analysis left an image no smoke test passed, which the impact analysis then
    checked and passed. It checks only an image carrying the smoke test's pass."""
    staging = _staged(OLD, passed=False)
    with patch.object(azure, "checked_out_commit", return_value=COMMIT):
        smoked = azure.staged_image(_config(), _PROJECT, "smoke", staging_host=staging)
        assert azure.record_checked(_config(), _PROJECT, smoked, "smoke", staging_host=staging)
        # Another run's deploy reaches staging with a new image.
        staging.set_image(NEW, "next", 60.0)
        staging.record(Recorded(NEW, RELEASE, COMMIT))

        with pytest.raises(DeployError, match="which the smoke test has not passed"):
            azure.staged_image(_config(), _PROJECT, "impact", staging_host=staging)


@pytest.mark.parametrize(
    ("staging", "said"),
    [
        (FakeHost(NEW), "staging's app records no release: deploy staging first"),
        (
            _staged(commit="b" * 40),
            f"staging runs commit {'b' * 12}, not {COMMIT[:12]}, the commit checked out",
        ),
        (_staged(running=OLD), f"does not run the release it records ({NEW})"),
        (_staged(TAG), "which names no image by digest"),
    ],
    ids=["never deployed", "another commit", "changed since", "recorded by tag"],
)
def test_a_staging_app_production_cannot_take_from_is_refused_and_nothing_changes(
    staging: FakeHost, said: str
) -> None:
    """Production is released from the commit staging runs: a commit that was never staged
    is not released on the strength of another one's checks."""
    production = FakeHost(OLD)

    with pytest.raises(DeployError) as refused:
        _promote(staging, production)

    assert said in str(refused.value)
    assert production.calls == []
    assert production.revisions[production.ready].image == OLD


def test_the_refusal_of_another_commit_says_what_to_do() -> None:
    with pytest.raises(DeployError) as refused:
        _promote(_staged(commit="b" * 40), FakeHost(OLD))

    message = str(refused.value)
    assert "release the commit staging runs" in message
    assert "or deploy this one to staging first" in message


def test_a_project_with_no_staging_app_has_nothing_to_take() -> None:
    from haute.deploy._config import CIConfig

    with pytest.raises(DeployError, match=r"\[ci\.staging\] endpoint_suffix is empty"):
        _promote(_staged(), FakeHost(OLD), ci=CIConfig(staging_endpoint_suffix=""))


def test_a_production_app_that_could_not_be_updated_is_refused_before_staging_is_read() -> None:
    staging = _staged()
    staging.on_state = lambda _host: pytest.fail("staging was read")

    with pytest.raises(DeployError, match="keeps several revisions active"):
        _promote(staging, FakeHost(OLD, single_revision=False))


def test_a_promotion_in_a_checkout_naming_no_commit_is_refused() -> None:
    with (
        patch.object(azure, "checked_out_commit", return_value=None),
        pytest.raises(DeployError, match="git names none here"),
    ):
        azure.promote_to_container_app(
            _config(endpoint_suffix=None),
            _PROJECT,
            staging_host=_staged(),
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
        promote_staging(config)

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


def test_production_that_could_not_pull_stagings_image_is_refused_and_not_changed() -> None:
    """The registry is the one staging's image is in, wherever haute.toml now points."""
    production = FakeHost(OLD, registries=())

    with pytest.raises(DeployError) as refused:
        _promote(_staged(), production)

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
