"""Production serves the model version staging serves, on Databricks (specs/deploy).

The registry and the workspace are fakes: a registered model's versions with their tags,
and serving endpoints with the one version each serves. Nothing here reaches Databricks.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from databricks.sdk.errors import NotFound, PermissionDenied

from haute.deploy import _databricks_promotion as promotion
from haute.deploy._config import CIConfig, DatabricksConfig, DeployConfig
from haute.errors import DeployError

COMMIT = "c0ffee" + "0" * 34
OTHER = "b" * 40
STAGING_MODEL = "pricing.models.motor-staging"
PRODUCTION_MODEL = "pricing.models.motor"
_PROJECT = Path("motor-pricing")
#: The tracking and registry addresses of the MLflow destination, as a deploy resolves them.
_ADDRESSES = ("databricks", "databricks-uc")
#: A staging version's record once a deploy of COMMIT logged it and staging's checks, the
#: smoke test then the impact analysis, passed it.
_PASSED = {
    promotion.COMMIT_TAG: COMMIT,
    promotion.SMOKE_TAG: COMMIT,
    promotion.CHECKED_TAG: COMMIT,
}


def _config(**overrides: object) -> DeployConfig:
    settings: dict[str, object] = {
        "pipeline_file": Path("main.py"),
        "model_name": "motor",
        "endpoint_name": "motor",
        "target": "databricks",
        "databricks": DatabricksConfig(catalog="pricing", schema="models"),
    }
    settings.update(overrides)
    return DeployConfig(**settings)  # type: ignore[arg-type]


class _Registry:
    """The model registry as the promotion reads and changes it: each version's tags, and
    each copy made."""

    def __init__(self) -> None:
        self.tags: dict[tuple[str, str], dict[str, str]] = {}
        self.copies: list[tuple[str, str]] = []
        #: MLflow's process-global tracking and registry addresses as each copy began.
        self.addresses: list[tuple[str, str]] = []

    def version(self, model: str, version: str, **tags: str) -> None:
        self.tags[(model, version)] = dict(tags)

    def get_model_version(self, name: str, version: str) -> Any:
        return SimpleNamespace(name=name, version=version, tags=dict(self.tags[(name, version)]))

    def copy_model_version(self, src_model_uri: str, dst_name: str) -> Any:
        import mlflow

        self.addresses.append((mlflow.get_tracking_uri(), mlflow.get_registry_uri()))
        self.copies.append((src_model_uri, dst_name))
        source_name, source_version = src_model_uri.removeprefix("models:/").rsplit("/", 1)
        made = str(1 + sum(1 for model, _ in self.tags if model == dst_name))
        # MLflow's copy carries the source version's tags over.
        self.tags[(dst_name, made)] = dict(self.tags[(source_name, source_version)])
        return SimpleNamespace(name=dst_name, version=made)

    def set_model_version_tag(self, name: str, version: str, key: str, value: str) -> None:
        self.tags[(name, str(version))][key] = value

    def search_model_versions(self, filter_string: str) -> list[Any]:
        """The versions of the one model ``name='<model>'`` names, without their tags, as
        Unity Catalog's search answers them."""
        name = filter_string.removeprefix("name='").removesuffix("'")
        return [SimpleNamespace(name=name, version=v) for model, v in self.tags if model == name]


class _Workspace:
    """Serving endpoints by name: each the registered model and version it serves."""

    def __init__(self) -> None:
        self.endpoints: dict[str, Any] = {}
        self.refusing: set[str] = set()
        self.serving_endpoints = self

    @staticmethod
    def _entities(entities: tuple[tuple[str, str], ...]) -> Any:
        return SimpleNamespace(
            served_entities=[
                SimpleNamespace(
                    name=f"{model.rsplit('.', 1)[-1]}-{version}",
                    entity_name=model,
                    entity_version=version,
                    state=None,
                )
                for model, version in entities
            ]
        )

    def serve(self, name: str, *entities: tuple[str, str], updating: bool = False) -> None:
        self.endpoints[name] = SimpleNamespace(
            name=name,
            state=SimpleNamespace(
                ready="READY", config_update="IN_PROGRESS" if updating else "NOT_UPDATING"
            ),
            config=self._entities(entities),
            pending_config=None,
        )

    def moving_to(self, name: str, *entities: tuple[str, str]) -> None:
        """An update of *name* under way: what it serves now, and what it is moving to."""
        endpoint = self.endpoints[name]
        endpoint.state.config_update = "IN_PROGRESS"
        endpoint.pending_config = self._entities(entities)

    def failed_moving_to(self, name: str, *entities: tuple[str, str], pending_kept: bool) -> None:
        """An update of *name* to *entities* that failed: Databricks may keep the config it
        was moving to as pending, or clear it; both are covered, since which it does has not
        been seen on a workspace (DPL-18)."""
        endpoint = self.endpoints[name]
        endpoint.state.config_update = "UPDATE_FAILED"
        endpoint.pending_config = self._entities(entities) if pending_kept else None

    def get(self, name: str) -> Any:
        if name in self.refusing:
            raise PermissionDenied(f"User may not view the endpoint {name}")
        if name not in self.endpoints:
            raise NotFound(f"Endpoint {name} does not exist")
        return self.endpoints[name]


def _staged(commit: str = COMMIT) -> tuple[_Registry, _Workspace]:
    """Staging after a deploy of *commit*: version 7 of the staging model, served."""
    registry, workspace = _Registry(), _Workspace()
    registry.version(
        STAGING_MODEL,
        "7",
        **{
            promotion.COMMIT_TAG: commit,
            promotion.SMOKE_TAG: commit,
            promotion.CHECKED_TAG: commit,
        },
    )
    workspace.serve("motor-staging", (STAGING_MODEL, "7"))
    return registry, workspace


def _promote(
    registry: _Registry, workspace: _Workspace, *, real_waiter: bool = False, **settings: object
) -> tuple[Any, list[str], Any]:
    """The production step on the fakes; with *real_waiter*, the endpoint is waited on by the
    real ``wait_for_endpoint`` against the fake workspace, so what it would refuse, it does."""
    said: list[str] = []

    def point(*, config: Any, uc_model_name: str, model_version: int, progress: Any) -> str:
        workspace.serve(config.effective_endpoint_name, (uc_model_name, str(model_version)))
        return f"https://dbx.example/serving-endpoints/{config.effective_endpoint_name}/invocations"

    waiter = (
        patch.object(promotion, "wait_for_endpoint", wraps=promotion.wait_for_endpoint)
        if real_waiter
        else patch.object(promotion, "wait_for_endpoint")
    )
    with (
        patch.object(promotion, "checked_out_commit", return_value=COMMIT) as head,
        patch.object(promotion, "_resolve_mlflow_databricks", return_value=_ADDRESSES),
        patch.object(promotion, "_create_or_update_serving_endpoint", side_effect=point) as pointed,
        waiter as waited,
        patch.dict(
            "os.environ",
            {"DATABRICKS_RATING_HOST": "https://dbx.example", "DATABRICKS_RATING_TOKEN": "t"},
        ),
    ):
        result = promotion.promote_to_endpoint(
            _config(**settings), _PROJECT, said.append, client=registry, workspace=workspace
        )
    head.assert_called_once_with(_PROJECT)
    return result, said, SimpleNamespace(pointed=pointed, waited=waited)


def test_production_serves_a_copy_of_the_version_staging_serves() -> None:
    """Each deploy stage logged its own model, so production served a second log of the
    commit, never the version the smoke test and the impact analysis called. Ralph
    (2026-12-11), asked whether Databricks should release what staging tested: "Yes." """
    registry, workspace = _staged()

    result, said, calls = _promote(registry, workspace)

    assert registry.copies == [(f"models:/{STAGING_MODEL}/7", PRODUCTION_MODEL)]
    assert registry.tags[(PRODUCTION_MODEL, "1")] == {
        **_PASSED,
        promotion.SOURCE_TAG: f"{STAGING_MODEL}/7",
    }
    calls.pointed.assert_called_once()
    assert calls.pointed.call_args.kwargs["uc_model_name"] == PRODUCTION_MODEL
    assert calls.pointed.call_args.kwargs["model_version"] == 1
    assert calls.pointed.call_args.kwargs["config"].effective_endpoint_name == "motor"
    assert (result.model_name, result.model_version) == ("motor", "1")
    assert result.model_uri == f"models:/{PRODUCTION_MODEL}/1"
    assert result.endpoint_url.endswith("/serving-endpoints/motor/invocations")
    assert said[0] == (
        f"  ✓ Staging (motor-staging) serves version 7 of {STAGING_MODEL} for commit {COMMIT[:12]}"
    )
    # Staging is read and never changed.
    assert registry.tags[(STAGING_MODEL, "7")] == _PASSED


def test_the_copy_runs_with_mlflow_s_own_addresses_set_to_the_destination() -> None:
    """MLflow copies a Unity Catalog version by downloading its files and uploading them,
    and its download finds the registry through MLflow's process-global address, not the
    client's (``_local_model_dir`` in its Unity Catalog store). A CI job has none set, so
    the copy would look for the staging version in a registry on the runner's disk."""
    import mlflow

    before = (mlflow.get_tracking_uri(), mlflow.get_registry_uri())
    registry, workspace = _staged()

    _promote(registry, workspace)

    assert registry.addresses == [_ADDRESSES]
    # And they are put back: another call in the process is not left on this destination.
    assert (mlflow.get_tracking_uri(), mlflow.get_registry_uri()) == before


def test_a_production_step_run_again_copies_nothing() -> None:
    registry, workspace = _staged()
    _promote(registry, workspace)
    registry.copies.clear()

    result, said, calls = _promote(registry, workspace)

    assert registry.copies == []
    calls.pointed.assert_not_called()
    # The endpoint is still waited on: the first run may have ended while it was updating.
    calls.waited.assert_called_once()
    assert calls.waited.call_args.kwargs["version"] == "1"
    assert result.model_version == "1"
    assert "changing nothing" in said[1]


def test_a_later_staging_version_of_the_same_commit_is_released_as_a_new_copy() -> None:
    """A staging deploy run again logs another version: production follows what staging
    serves now, not what it served when production was last released."""
    registry, workspace = _staged()
    _promote(registry, workspace)
    registry.version(STAGING_MODEL, "8", **_PASSED)
    workspace.serve("motor-staging", (STAGING_MODEL, "8"))
    registry.copies.clear()

    result, _, _ = _promote(registry, workspace)

    assert registry.copies == [(f"models:/{STAGING_MODEL}/8", PRODUCTION_MODEL)]
    assert result.model_version == "2"


def _refused(registry: _Registry, workspace: _Workspace, **settings: object) -> str:
    with pytest.raises(DeployError) as refused:
        _promote(registry, workspace, **settings)
    assert registry.copies == []
    assert "motor" not in workspace.endpoints
    return str(refused.value)


def test_a_commit_staging_does_not_serve_is_refused_saying_what_to_do() -> None:
    """Production is released from the commit staging serves: a commit that was never
    staged is not released on the strength of another one's checks."""
    message = _refused(*_staged(commit=OTHER))

    assert f"staging runs commit {OTHER[:12]}, not {COMMIT[:12]}, the commit checked out" in (
        message
    )
    assert "release the commit staging runs" in message
    assert "or deploy this one to staging first" in message


def test_a_staging_endpoint_that_does_not_exist_is_refused() -> None:
    registry, workspace = _Registry(), _Workspace()

    message = _refused(registry, workspace)

    assert "staging's endpoint motor-staging does not exist: deploy staging first" in message


def test_a_staging_endpoint_being_updated_is_refused() -> None:
    registry, workspace = _staged()
    workspace.serve("motor-staging", (STAGING_MODEL, "7"), updating=True)

    assert "is being updated" in _refused(registry, workspace)


@pytest.mark.parametrize(
    ("entities", "said"),
    [
        ((), "serves no model version"),
        (((STAGING_MODEL, "7"), (STAGING_MODEL, "6")), "serves 2 model versions"),
        ((("pricing.models.someone-elses", "3"),), "serves pricing.models.someone-elses"),
    ],
    ids=["none", "two", "another model"],
)
def test_a_staging_endpoint_that_does_not_serve_one_version_of_staging_is_refused(
    entities: tuple[tuple[str, str], ...], said: str
) -> None:
    registry, workspace = _staged()
    registry.version("pricing.models.someone-elses", "3", **{promotion.COMMIT_TAG: COMMIT})
    registry.version(STAGING_MODEL, "6", **{promotion.COMMIT_TAG: COMMIT})
    workspace.serve("motor-staging", *entities)

    assert said in _refused(registry, workspace)


def test_a_version_logged_before_commits_were_recorded_is_refused() -> None:
    registry, workspace = _staged()
    registry.tags[(STAGING_MODEL, "7")] = {}

    message = _refused(registry, workspace)

    assert "records no commit: deploy staging again" in message


def test_a_project_with_no_staging_suffix_has_nothing_to_take() -> None:
    registry, workspace = _staged()

    message = _refused(registry, workspace, ci=CIConfig(staging_endpoint_suffix=""))

    assert "[ci.staging] endpoint_suffix is empty" in message


def test_a_project_that_names_no_endpoint_has_nothing_to_release() -> None:
    registry, workspace = _staged()

    message = _refused(registry, workspace, endpoint_name=None)

    assert "endpoint_name" in message


def test_a_checkout_naming_no_commit_is_refused() -> None:
    registry, workspace = _staged()

    with (
        patch.object(promotion, "checked_out_commit", return_value=None),
        pytest.raises(DeployError, match="git names none here"),
    ):
        promotion.promote_to_endpoint(_config(), _PROJECT, client=registry, workspace=workspace)

    assert registry.copies == []


@pytest.mark.parametrize(
    ("endpoint", "said"),
    [
        ("motor-staging", "Databricks refused to read staging's endpoint motor-staging"),
        ("motor", "Databricks refused to read the endpoint motor"),
    ],
    ids=["staging", "production"],
)
def test_an_endpoint_databricks_will_not_show_is_refused_with_its_reason(
    endpoint: str, said: str
) -> None:
    registry, workspace = _staged()
    workspace.refusing.add(endpoint)

    message = _refused(registry, workspace)

    assert said in message
    assert f"User may not view the endpoint {endpoint}" in message


def test_a_version_databricks_will_not_show_is_refused_with_its_reason() -> None:
    class Unreadable(_Registry):
        def get_model_version(self, name: str, version: str) -> Any:
            raise RuntimeError("PERMISSION_DENIED: no EXECUTE")

    registry, workspace = Unreadable(), _Workspace()
    workspace.serve("motor-staging", (STAGING_MODEL, "7"))

    message = _refused(registry, workspace)

    assert f"Databricks refused to read version 7 of {STAGING_MODEL}" in message
    assert "PERMISSION_DENIED: no EXECUTE" in message


def test_a_copy_databricks_refuses_leaves_the_endpoint_and_names_where_to_look() -> None:
    class Uncopyable(_Registry):
        def copy_model_version(self, src_model_uri: str, dst_name: str) -> Any:
            raise RuntimeError("PERMISSION_DENIED: no CREATE MODEL VERSION")

    registry, workspace = Uncopyable(), _Workspace()
    registry.version(STAGING_MODEL, "7", **_PASSED)
    workspace.serve("motor-staging", (STAGING_MODEL, "7"))

    message = _refused(registry, workspace)

    assert f"Databricks refused to copy version 7 of {STAGING_MODEL} to {PRODUCTION_MODEL}" in (
        message
    )
    assert "PERMISSION_DENIED: no CREATE MODEL VERSION" in message
    # The privileges are where to look, not what Databricks said.
    assert "If that is a missing permission" in message
    for privilege in ("EXECUTE", "CREATE MODEL VERSION", "APPLY TAG", "CREATE MODEL on the"):
        assert privilege in message


def test_a_copy_that_cannot_be_tagged_is_not_put_into_service() -> None:
    """The copy exists by then, as a version no endpoint serves: the endpoint is pointed at
    a version only once it records the commit and where it came from."""

    class Untaggable(_Registry):
        def set_model_version_tag(self, name: str, version: str, key: str, value: str) -> None:
            raise RuntimeError("PERMISSION_DENIED: User does not have APPLY TAG")

    registry, workspace = Untaggable(), _Workspace()
    registry.version(STAGING_MODEL, "7", **_PASSED)
    workspace.serve("motor-staging", (STAGING_MODEL, "7"))

    with pytest.raises(DeployError, match="APPLY TAG privilege"):
        _promote(registry, workspace)

    assert registry.copies == [(f"models:/{STAGING_MODEL}/7", PRODUCTION_MODEL)]
    assert "motor" not in workspace.endpoints


def test_a_step_run_again_while_production_is_still_moving_waits_on_that_update() -> None:
    """The first run may be cut off while the endpoint is still being pointed at the copy:
    the copy is then what the endpoint is moving to, not yet what it serves."""
    registry, workspace = _staged()
    _promote(registry, workspace)
    registry.version(PRODUCTION_MODEL, "0", **{promotion.COMMIT_TAG: OTHER})
    workspace.serve("motor", (PRODUCTION_MODEL, "0"))
    workspace.moving_to("motor", (PRODUCTION_MODEL, "1"))
    registry.copies.clear()

    result, _, calls = _promote(registry, workspace)

    assert registry.copies == []
    calls.pointed.assert_not_called()
    assert calls.waited.call_args.kwargs["version"] == "1"
    assert result.model_version == "1"


def test_production_serving_the_copy_beside_another_version_is_pointed_at_the_copy_alone() -> None:
    """Codex review R1-1: production serving the copy and another version beside it (a
    second entity someone added, taking traffic) was taken as released, so the step
    reported success while quotes were priced by the other version. Production serves the
    copy alone after the step, and no second copy is made."""
    registry, workspace = _staged()
    _promote(registry, workspace)
    registry.version(PRODUCTION_MODEL, "2", **{promotion.COMMIT_TAG: OTHER})
    workspace.serve("motor", (PRODUCTION_MODEL, "1"), (PRODUCTION_MODEL, "2"))
    registry.copies.clear()

    result, _, calls = _promote(registry, workspace, real_waiter=True)

    assert registry.copies == []
    calls.pointed.assert_called_once()
    assert calls.pointed.call_args.kwargs["model_version"] == 1
    assert promotion._served(workspace.get("motor")) == [(PRODUCTION_MODEL, "1")]
    assert result.model_version == "1"


@pytest.mark.parametrize("pending_kept", [True, False], ids=["pending-kept", "pending-cleared"])
def test_a_step_run_again_after_production_s_update_failed_points_it_at_the_copy_again(
    pending_kept: bool,
) -> None:
    """Codex review R1-2: after the endpoint's update to the copy failed (fixed since, say a
    quota raised), a step run again found the copy in the failed update's pending config,
    waited on it, and the wait failed at once on the failed update: every re-run did the same.
    The copy is found in the registry by its record, whatever the endpoint kept, and the
    endpoint is pointed at it again."""
    registry, workspace = _staged()
    _promote(registry, workspace)
    registry.version(PRODUCTION_MODEL, "0", **{promotion.COMMIT_TAG: OTHER})
    workspace.serve("motor", (PRODUCTION_MODEL, "0"))
    workspace.failed_moving_to("motor", (PRODUCTION_MODEL, "1"), pending_kept=pending_kept)
    registry.copies.clear()

    result, _, calls = _promote(registry, workspace, real_waiter=True)

    assert registry.copies == []
    calls.pointed.assert_called_once()
    assert calls.pointed.call_args.kwargs["model_version"] == 1
    assert promotion._served(workspace.get("motor")) == [(PRODUCTION_MODEL, "1")]
    assert result.model_version == "1"


def test_a_staging_version_its_checks_have_not_passed_is_not_released() -> None:
    """Codex codebase audit A10-1: production took whatever staging served for the commit.
    Version 7 passed staging's checks and was released; staging was deployed again for the
    same commit (an alias moved), its checks failed, and the production workflow approved
    from the earlier, passing run released the unchecked version 8. Production takes only a
    version staging's checks recorded a pass on."""
    registry, workspace = _staged()
    _promote(registry, workspace)
    registry.version(STAGING_MODEL, "8", **{promotion.COMMIT_TAG: COMMIT})
    workspace.serve("motor-staging", (STAGING_MODEL, "8"))
    registry.copies.clear()

    with pytest.raises(DeployError) as refused:
        _promote(registry, workspace)

    message = str(refused.value)
    assert f"version 8 of {STAGING_MODEL}" in message
    assert "staging's checks (the smoke test, then the impact analysis) have not passed" in (
        message
    )
    assert registry.copies == []
    assert promotion._served(workspace.get("motor")) == [(PRODUCTION_MODEL, "1")]


def _checks(registry: _Registry, workspace: _Workspace) -> Any:
    """Staging's checks reading staging and recording their pass, on the fakes."""
    return patch.multiple(
        promotion,
        checked_out_commit=lambda _root: COMMIT,
        _resolve_mlflow_databricks=lambda _why: _ADDRESSES,
    )


def _check(
    registry: _Registry, workspace: _Workspace, check: str, *, then: Any = None
) -> tuple[str, bool]:
    """One of staging's checks on the fakes: what it reads, *then* (a deploy landing while it
    runs), and whether its pass was recorded."""
    with _checks(registry, workspace):
        checked = promotion.staged_for_checks(
            _config(), _PROJECT, check, client=registry, workspace=workspace
        )
        if then is not None:
            then()
        recorded = promotion.record_checked(
            _config(), _PROJECT, checked, check, client=registry, workspace=workspace
        )
    return checked, recorded


def _deployed(registry: _Registry, workspace: _Workspace, version: str) -> None:
    """A staging deploy of COMMIT: *version* logged with its commit, and served."""
    registry.version(STAGING_MODEL, version, **{promotion.COMMIT_TAG: COMMIT})
    workspace.serve("motor-staging", (STAGING_MODEL, version))


def test_staging_s_checks_record_their_passes_on_the_version_they_checked() -> None:
    registry, workspace = _staged()
    _deployed(registry, workspace, "8")

    assert _check(registry, workspace, "smoke") == ("8", True)
    assert _check(registry, workspace, "impact") == ("8", True)
    assert registry.tags[(STAGING_MODEL, "8")] == _PASSED


def test_no_pass_is_recorded_when_staging_changed_while_its_check_ran() -> None:
    registry, workspace = _staged()
    _deployed(registry, workspace, "8")
    _check(registry, workspace, "smoke")

    _, recorded = _check(
        registry, workspace, "impact", then=lambda: _deployed(registry, workspace, "9")
    )

    assert recorded is False
    assert promotion.CHECKED_TAG not in registry.tags[(STAGING_MODEL, "8")]
    assert promotion.CHECKED_TAG not in registry.tags[(STAGING_MODEL, "9")]


def test_the_impact_analysis_checks_only_a_version_the_smoke_test_passed() -> None:
    """Codex review D2-5 and R1-6: the impact analysis read what staging ran as it began, so a
    deploy landing between one run's smoke test and its impact analysis (another run of the
    pipeline, whose own smoke test failed or had not run) had its version checked and passed
    on the strength of a smoke test of another. The impact analysis checks only a version
    carrying the smoke test's pass."""
    registry, workspace = _staged()
    _deployed(registry, workspace, "8")
    _check(registry, workspace, "smoke")
    _deployed(registry, workspace, "9")

    with _checks(registry, workspace), pytest.raises(DeployError) as refused:
        promotion.staged_for_checks(
            _config(), _PROJECT, "impact", client=registry, workspace=workspace
        )

    assert f"version 9 of {STAGING_MODEL}, which the smoke test has not passed" in str(
        refused.value
    )
    assert registry.tags[(STAGING_MODEL, "9")] == {promotion.COMMIT_TAG: COMMIT}


def test_a_first_release_with_no_production_model_yet_makes_the_copy() -> None:
    """Before the first release the production model does not exist, and MLflow refuses to
    search its versions; that is no copy yet, not a refusal. Any other refusal stops."""
    from mlflow.exceptions import MlflowException
    from mlflow.protos.databricks_pb2 import PERMISSION_DENIED, RESOURCE_DOES_NOT_EXIST

    class _Refusing(_Registry):
        refusal = RESOURCE_DOES_NOT_EXIST

        def search_model_versions(self, filter_string: str) -> list[Any]:
            raise MlflowException(f"refused: {filter_string}", error_code=self.refusal)

    def staged(refusal: int) -> tuple[_Refusing, _Workspace]:
        registry, workspace = _staged()
        refusing = _Refusing()
        refusing.tags = registry.tags
        refusing.refusal = refusal
        return refusing, workspace

    refusing, workspace = staged(RESOURCE_DOES_NOT_EXIST)
    result, _, _ = _promote(refusing, workspace)

    assert refusing.copies == [(f"models:/{STAGING_MODEL}/7", PRODUCTION_MODEL)]
    assert result.model_version == "1"
    assert "refused to list the versions of" in _refused(*staged(PERMISSION_DENIED))


def test_production_serving_another_model_is_no_release_of_this_one() -> None:
    """An endpoint someone pointed at another registered model is not this commit's
    release, whatever that model's versions record: the copy is made and served."""
    registry, workspace = _staged()
    registry.version(
        "pricing.models.someone-elses",
        "3",
        **{promotion.COMMIT_TAG: COMMIT, promotion.SOURCE_TAG: f"{STAGING_MODEL}/7"},
    )
    workspace.serve("motor", ("pricing.models.someone-elses", "3"))

    result, _, calls = _promote(registry, workspace)

    assert registry.copies == [(f"models:/{STAGING_MODEL}/7", PRODUCTION_MODEL)]
    calls.pointed.assert_called_once()
    assert result.model_uri == f"models:/{PRODUCTION_MODEL}/1"


def test_the_release_binds_mlflow_and_the_workspace_as_a_deploy_does() -> None:
    """Every other test hands the registry and the workspace in. Left to itself the release
    resolves the MLflow destination, checks the workspace answers, binds a client to the
    tracking and the registry address a deploy uses, and opens the workspace with the
    serving credentials."""
    registry, workspace = _staged()
    order: list[str] = []

    def bound(*, tracking_uri: str, registry_uri: str) -> _Registry:
        order.append(f"client {tracking_uri} {registry_uri}")
        return registry

    with (
        patch.object(promotion, "checked_out_commit", return_value=COMMIT),
        patch.object(
            promotion,
            "_resolve_mlflow_databricks",
            side_effect=lambda purpose: order.append(f"resolve {purpose}") or _ADDRESSES,
        ),
        patch.object(
            promotion,
            "_check_databricks_connectivity",
            side_effect=lambda say: order.append("connectivity"),
        ),
        patch("mlflow.tracking.MlflowClient", side_effect=bound),
        patch.object(promotion, "serving_credentials", return_value="rating credentials"),
        patch.object(promotion, "serving_workspace_client", return_value=workspace) as opened,
        patch.object(promotion, "_create_or_update_serving_endpoint", return_value="url"),
    ):
        result = promotion.promote_to_endpoint(_config(), _PROJECT)

    assert order == [
        "resolve to release staging's model",
        "connectivity",
        "client databricks databricks-uc",
    ]
    opened.assert_called_once_with("rating credentials")
    assert registry.copies == [(f"models:/{STAGING_MODEL}/7", PRODUCTION_MODEL)]
    assert result.endpoint_url == "url"


def test_a_tag_databricks_refuses_names_the_privilege() -> None:
    class Refusing(_Registry):
        def set_model_version_tag(self, name: str, version: str, key: str, value: str) -> None:
            raise RuntimeError("PERMISSION_DENIED: User does not have APPLY TAG")

    registry = Refusing()
    registry.version(STAGING_MODEL, "7")

    with pytest.raises(DeployError) as refused:
        promotion.tag_commit(registry, STAGING_MODEL, 7, COMMIT)

    message = str(refused.value)
    assert f"version 7 of {STAGING_MODEL}" in message
    assert "APPLY TAG" in message and "PERMISSION_DENIED" in message


def test_the_tag_names_are_ones_unity_catalog_allows() -> None:
    """Unity Catalog allows a tag's name none of ``. , - = / :`` (Databricks, "Apply tags
    to Unity Catalog securable objects"), so the Azure record's ``haute-commit`` would be
    refused here."""
    for name in (promotion.COMMIT_TAG, promotion.SOURCE_TAG):
        assert not set(name) & set(".,-=/: ")


def test_the_public_promotion_hands_a_databricks_project_to_the_endpoint() -> None:
    from haute.deploy import promote_staging

    config = _config(project_dir=_PROJECT)

    with patch.object(promotion, "promote_to_endpoint") as promote:
        promote_staging(config, progress=print)

    promote.assert_called_once_with(config, _PROJECT, print)


# ── the run's release record ──────────────────────────────────────────────────

_IDENTITY = ("mv-7", "ms-1")


class _Catalog:
    """Unity Catalog's model versions as one workspace reads them: each version's identity."""

    def __init__(self, identities: dict[tuple[str, str], tuple[str, str]]) -> None:
        self.identities = identities

    def get(self, full_name: str, version: int) -> Any:
        version_id, metastore_id = self.identities[(full_name, str(version))]
        return SimpleNamespace(id=version_id, metastore_id=metastore_id)


def _reads(
    served: tuple[str, str] = _IDENTITY, held: tuple[str, str] = _IDENTITY
) -> tuple[_Workspace, Any]:
    """The serving workspace, staging serving version 7, and the registry's workspace,
    each giving version 7 of the staging model the identity it is given."""
    _, workspace = _staged()
    workspace.model_versions = _Catalog({(STAGING_MODEL, "7"): served})  # type: ignore[attr-defined]
    registry = SimpleNamespace(model_versions=_Catalog({(STAGING_MODEL, "7"): held}))
    return workspace, registry


def _version_record() -> Any:
    from haute.deploy._release_record import ModelVersion, staged

    return staged(
        target="databricks",
        model="motor",
        commit=COMMIT,
        artefact=ModelVersion(
            endpoint="motor-staging",
            model=STAGING_MODEL,
            version="7",
            version_id=_IDENTITY[0],
            metastore_id=_IDENTITY[1],
        ),
        environ={},
    )


def test_a_staging_deploy_names_its_version_by_the_identity_both_workspaces_give() -> None:
    workspace, registry = _reads()

    version = promotion.staged_model_version(
        "motor-staging", STAGING_MODEL, "7", registry=registry, workspace=workspace
    )

    assert (version.version, version.version_id, version.metastore_id) == ("7", *_IDENTITY)


@pytest.mark.parametrize("empty", [("", "ms-1"), ("mv-7", "")])
def test_a_version_unity_catalog_gives_no_identity_is_refused(empty: tuple[str, str]) -> None:
    workspace, registry = _reads(served=empty, held=empty)

    with pytest.raises(DeployError, match="no id or metastore id"):
        promotion.staged_model_version(
            "motor-staging", STAGING_MODEL, "7", registry=registry, workspace=workspace
        )


def test_staging_serving_the_recorded_version_alone_is_held() -> None:
    workspace, registry = _reads()
    promotion.serves_record(_version_record(), workspace=workspace, registry=registry)


@pytest.mark.parametrize(
    ("change", "says"),
    [
        (lambda ws: ws.endpoints.pop("motor-staging"), "does not exist"),
        (
            lambda ws: ws.serve("motor-staging", (STAGING_MODEL, "7"), updating=True),
            "being updated",
        ),
        (lambda ws: ws.serve("motor-staging", (STAGING_MODEL, "8")), "serves version 8"),
        (
            lambda ws: ws.serve("motor-staging", (STAGING_MODEL, "7"), (STAGING_MODEL, "8")),
            "not version 7 of .* alone",
        ),
        (
            lambda ws: ws.serve("motor-staging", ("pricing.models.other", "7")),
            "serves version 7 of pricing.models.other",
        ),
    ],
)
def test_staging_serving_anything_else_is_refused(change: Any, says: str) -> None:
    workspace, registry = _reads()
    change(workspace)

    with pytest.raises(DeployError, match=says):
        promotion.serves_record(_version_record(), workspace=workspace, registry=registry)


def test_a_version_made_again_under_the_recorded_number_is_refused() -> None:
    """The model renamed and another made under its name: version 7 is another version."""
    workspace, registry = _reads(served=("mv-other", "ms-1"), held=("mv-other", "ms-1"))

    with pytest.raises(DeployError, match="no longer the version this run deployed"):
        promotion.serves_record(_version_record(), workspace=workspace, registry=registry)


def test_workspaces_resolving_the_version_differently_are_refused_before_scoring() -> None:
    """Codex design review X2: the endpoint resolves the name in the serving workspace's
    metastore; one that gives another version than the registry's is refused."""
    workspace, registry = _reads(served=("mv-9", "ms-9"))

    with pytest.raises(DeployError, match="to different versions"):
        promotion.serves_record(_version_record(), workspace=workspace, registry=registry)
