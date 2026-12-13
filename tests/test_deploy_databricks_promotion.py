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
    """Staging after a deploy of *commit*: version 7 of the staging model, served, and both
    workspaces' Unity Catalog giving every version its identity."""
    registry, workspace = _Registry(), _Workspace()
    registry.version(STAGING_MODEL, "7", **{promotion.COMMIT_TAG: commit})
    workspace.serve("motor-staging", (STAGING_MODEL, "7"))
    workspace.model_versions = _Catalog({})  # type: ignore[attr-defined]
    return registry, workspace


def _checked_record(commit: str = COMMIT, version: str = "7") -> Any:
    """The impact analysis's record of *version* of the staging model, for *commit*."""
    from haute.deploy._release_record import ModelVersion, passed, staged

    first = staged(
        target="databricks",
        model="motor",
        commit=commit,
        artefact=ModelVersion(
            endpoint="motor-staging",
            model=STAGING_MODEL,
            version=version,
            version_id=_Catalog.identity(STAGING_MODEL, version)[0],
            metastore_id="ms-1",
        ),
        environ={},
    )
    return passed(passed(first, "smoked", environ={}), "checked", environ={})


def _promote(
    registry: _Registry,
    workspace: _Workspace,
    *,
    record: Any = None,
    held: Any = None,
    **settings: object,
) -> tuple[Any, list[str], Any]:
    """The production step on the fakes, releasing *record* (the run's checked record of
    version 7 unless given); *held* is the registry's workspace, the serving one's Unity
    Catalog unless given."""
    said: list[str] = []

    def point(*, config: Any, uc_model_name: str, model_version: int, progress: Any) -> str:
        workspace.serve(config.effective_endpoint_name, (uc_model_name, str(model_version)))
        return f"https://dbx.example/serving-endpoints/{config.effective_endpoint_name}/invocations"

    in_registry = held or SimpleNamespace(model_versions=workspace.model_versions)  # type: ignore[attr-defined]
    with (
        patch.object(promotion, "checked_out_commit", return_value=COMMIT) as head,
        patch.object(promotion, "_resolve_mlflow_databricks", return_value=_ADDRESSES),
        patch.object(promotion, "_create_or_update_serving_endpoint", side_effect=point) as pointed,
    ):
        result = promotion.promote_to_endpoint(
            _config(**settings),
            _PROJECT,
            _checked_record() if record is None else record,
            said.append,
            client=registry,
            workspace=workspace,
            registry=in_registry,
        )
    head.assert_called_once_with(_PROJECT)
    return result, said, SimpleNamespace(pointed=pointed)


def test_production_serves_a_copy_of_the_version_the_run_checked() -> None:
    """Each deploy stage logged its own model, so production served a second log of the
    commit, never the version the smoke test and the impact analysis called. Production now
    serves a copy of the version the run's impact analysis recorded (second branch review
    X4-2), named by the identity Unity Catalog gives it."""
    from haute.deploy._release_record import ModelVersion

    registry, workspace = _staged()

    result, said, calls = _promote(registry, workspace)

    assert registry.copies == [(f"models:/{STAGING_MODEL}/7", PRODUCTION_MODEL)]
    assert registry.tags[(PRODUCTION_MODEL, "1")] == {
        promotion.COMMIT_TAG: COMMIT,
        promotion.SOURCE_TAG: f"{STAGING_MODEL}/7",
    }
    calls.pointed.assert_called_once()
    assert calls.pointed.call_args.kwargs["uc_model_name"] == PRODUCTION_MODEL
    assert calls.pointed.call_args.kwargs["model_version"] == 1
    assert calls.pointed.call_args.kwargs["config"].effective_endpoint_name == "motor"
    assert (result.model_name, result.model_version) == ("motor", "1")
    assert result.model_uri == f"models:/{PRODUCTION_MODEL}/1"
    assert result.endpoint_url.endswith("/serving-endpoints/motor/invocations")
    assert result.artefact == ModelVersion(
        endpoint="motor",
        model=PRODUCTION_MODEL,
        version="1",
        version_id=_Catalog.identity(PRODUCTION_MODEL, "1")[0],
        metastore_id="ms-1",
    )
    assert said[0] == (f"  ✓ The run checked version 7 of {STAGING_MODEL} for commit {COMMIT[:12]}")
    # Staging is never changed.
    assert registry.tags[(STAGING_MODEL, "7")] == {promotion.COMMIT_TAG: COMMIT}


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


def test_every_production_run_makes_a_new_copy_with_the_serving_settings_it_holds() -> None:
    """Second branch review X3-3 and P14-2: a copy found by its tags could be one anyone able
    to tag or make versions had made, and a run that reused it changed no serving setting.
    Every run makes its own copy, and serves it with the settings it then holds; the
    production model's versions are never searched."""
    from haute.deploy._config import DatabricksConfig

    registry, workspace = _staged()
    registry.search_model_versions = lambda _f: pytest.fail("the versions were searched")  # type: ignore[method-assign]

    _promote(registry, workspace)
    keeping = DatabricksConfig(catalog="pricing", schema="models", serving_scale_to_zero=False)
    _, _, calls = _promote(registry, workspace, databricks=keeping)

    assert [made for _, made in registry.copies] == [PRODUCTION_MODEL, PRODUCTION_MODEL]
    assert calls.pointed.call_args.kwargs["model_version"] == 2
    assert calls.pointed.call_args.kwargs["config"].databricks.serving_scale_to_zero is False


def test_production_takes_the_recorded_version_whatever_staging_serves_now() -> None:
    """A later run deployed staging again: the approved run's version is still the one
    released, and staging is neither read nor changed."""
    registry, workspace = _staged()
    registry.version(STAGING_MODEL, "8", **{promotion.COMMIT_TAG: COMMIT})
    workspace.serve("motor-staging", (STAGING_MODEL, "8"))

    _promote(registry, workspace)

    assert registry.copies == [(f"models:/{STAGING_MODEL}/7", PRODUCTION_MODEL)]
    assert promotion._served(workspace.get("motor-staging")) == [(STAGING_MODEL, "8")]


def _refused(registry: _Registry, workspace: _Workspace, **given: Any) -> str:
    """The production step refused, with no copy made and no endpoint changed."""
    before = dict(workspace.endpoints)
    with pytest.raises(DeployError) as refused:
        _promote(registry, workspace, **given)
    assert registry.copies == []
    assert workspace.endpoints == before
    return str(refused.value)


def test_a_record_of_another_commit_is_refused_before_any_copy() -> None:
    message = _refused(*_staged(), record=_checked_record(commit=OTHER))

    assert "production is released from the commit its run checked" in message


def test_a_production_endpoint_being_updated_is_refused_before_any_copy() -> None:
    """Second branch review, design round 1: a production run cancelled while it waited
    leaves Databricks' update going, and every run makes a copy: none is made beside it."""
    registry, workspace = _staged()
    workspace.serve("motor", (PRODUCTION_MODEL, "0"), updating=True)

    message = _refused(registry, workspace)

    assert "The endpoint motor is being updated" in message
    assert "Nothing was copied" in message


@pytest.mark.parametrize(
    ("served", "held", "says"),
    [
        (("mv-other", "ms-1"), ("mv-other", "ms-1"), "no longer the version the run checked"),
        (("mv-7", "ms-9"), ("mv-7", "ms-9"), "no longer the version the run checked"),
        (("mv-9", "ms-9"), None, "to different versions"),
    ],
    ids=["made again", "another metastore", "workspaces differ"],
)
def test_a_version_that_is_not_the_records_is_refused_before_any_copy(
    served: tuple[str, str], held: tuple[str, str] | None, says: str
) -> None:
    """Codex design review, round 1, finding 2: a name and a version number are no identity
    of their own; the version's id and metastore id, read through the registry's workspace
    and the serving one, must be the record's."""
    registry, workspace = _staged()
    serving = _Catalog({(STAGING_MODEL, "7"): served})
    workspace.model_versions = serving  # type: ignore[attr-defined]
    in_registry = SimpleNamespace(
        model_versions=_Catalog(
            {(STAGING_MODEL, "7"): held or _Catalog.identity(STAGING_MODEL, "7")}
        )
    )

    assert says in _refused(registry, workspace, held=in_registry)


def test_an_identity_that_changes_while_the_copy_runs_leaves_the_endpoint() -> None:
    registry, workspace = _staged()
    catalog = workspace.model_versions  # type: ignore[attr-defined]
    copy = registry.copy_model_version

    def renamed_meanwhile(src_model_uri: str, dst_name: str) -> Any:
        catalog.identities[(STAGING_MODEL, "7")] = ("mv-other", "ms-1")
        return copy(src_model_uri, dst_name)

    registry.copy_model_version = renamed_meanwhile  # type: ignore[method-assign]

    with pytest.raises(DeployError, match="changed while it was copied"):
        _promote(registry, workspace)

    assert "motor" not in workspace.endpoints


def test_a_copy_the_serving_workspace_resolves_otherwise_is_not_served() -> None:
    registry, workspace = _staged()
    in_registry = SimpleNamespace(
        model_versions=_Catalog({(PRODUCTION_MODEL, "1"): ("mv-copy-elsewhere", "ms-2")})
    )

    with pytest.raises(DeployError, match="to different versions"):
        _promote(registry, workspace, held=in_registry)

    assert registry.copies == [(f"models:/{STAGING_MODEL}/7", PRODUCTION_MODEL)]
    assert "motor" not in workspace.endpoints


def test_a_project_with_no_staging_suffix_has_nothing_to_take() -> None:
    message = _refused(*_staged(), ci=CIConfig(staging_endpoint_suffix=""))

    assert "[ci.staging] endpoint_suffix is empty" in message


def test_a_project_that_names_no_endpoint_has_nothing_to_release() -> None:
    assert "endpoint_name" in _refused(*_staged(), endpoint_name=None)


def test_a_checkout_naming_no_commit_is_refused() -> None:
    registry, workspace = _staged()

    with (
        patch.object(promotion, "checked_out_commit", return_value=None),
        pytest.raises(DeployError, match="git names none here"),
    ):
        promotion.promote_to_endpoint(
            _config(), _PROJECT, _checked_record(), client=registry, workspace=workspace
        )

    assert registry.copies == []


def test_a_production_endpoint_databricks_will_not_show_is_refused_with_its_reason() -> None:
    registry, workspace = _staged()
    workspace.refusing.add("motor")

    message = _refused(registry, workspace)

    assert "Databricks refused to read the endpoint motor" in message
    assert "User may not view the endpoint motor" in message


def test_a_version_unity_catalog_will_not_show_is_refused_with_its_reason() -> None:
    from databricks.sdk.errors import PermissionDenied

    class Unreadable:
        def get(self, full_name: str, version: int) -> Any:
            raise PermissionDenied("no EXECUTE")

    registry, workspace = _staged()
    workspace.model_versions = Unreadable()  # type: ignore[attr-defined]

    message = _refused(registry, workspace, held=SimpleNamespace(model_versions=Unreadable()))

    assert f"Version 7 of {STAGING_MODEL} could not be read from Unity Catalog" in message
    assert "no EXECUTE" in message


def test_a_copy_databricks_refuses_leaves_the_endpoint_and_names_where_to_look() -> None:
    class Uncopyable(_Registry):
        def copy_model_version(self, src_model_uri: str, dst_name: str) -> Any:
            raise RuntimeError("PERMISSION_DENIED: no CREATE MODEL VERSION")

    _, workspace = _staged()
    registry = Uncopyable()
    registry.version(STAGING_MODEL, "7", **{promotion.COMMIT_TAG: COMMIT})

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

    _, workspace = _staged()
    registry = Untaggable()
    registry.version(STAGING_MODEL, "7", **{promotion.COMMIT_TAG: COMMIT})

    with pytest.raises(DeployError, match="APPLY TAG privilege"):
        _promote(registry, workspace)

    assert registry.copies == [(f"models:/{STAGING_MODEL}/7", PRODUCTION_MODEL)]
    assert "motor" not in workspace.endpoints


def test_the_release_binds_mlflow_and_both_workspaces_as_a_deploy_does() -> None:
    """Every other test hands the registry and the workspaces in. Left to itself the release
    resolves the MLflow destination, checks the workspace answers, binds a client to the
    tracking and the registry address a deploy uses, opens the serving workspace with the
    serving credentials and the registry's with the MLflow destination's."""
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
        patch.object(
            promotion,
            "registry_workspace",
            return_value=SimpleNamespace(model_versions=workspace.model_versions),  # type: ignore[attr-defined]
        ) as held,
        patch.object(promotion, "_create_or_update_serving_endpoint", return_value="url"),
    ):
        result = promotion.promote_to_endpoint(_config(), _PROJECT, _checked_record())

    assert order == [
        "resolve to release staging's model",
        "connectivity",
        "client databricks databricks-uc",
    ]
    opened.assert_called_once_with("rating credentials")
    held.assert_called_once_with("databricks-uc")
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


def test_the_public_promotion_hands_a_databricks_project_the_record(tmp_path: Path) -> None:
    from haute.deploy import promote_staging
    from haute.deploy._release_record import write_record

    config = _config(project_dir=_PROJECT)
    record = _checked_record()
    write_record(tmp_path / "checked.json", record)

    with patch.object(promotion, "promote_to_endpoint") as promote:
        promote_staging(config, tmp_path / "checked.json", progress=print)

    promote.assert_called_once_with(config, _PROJECT, record, print)


# ── the run's release record ──────────────────────────────────────────────────

_IDENTITY = ("mv-7", "ms-1")


class _Catalog:
    """Unity Catalog's model versions as one workspace reads them: each version's identity,
    the one :meth:`identity` gives unless *identities* says otherwise."""

    def __init__(self, identities: dict[tuple[str, str], tuple[str, str]]) -> None:
        self.identities = dict(identities)

    @staticmethod
    def identity(model: str, version: str) -> tuple[str, str]:
        kind = "mv" if model == STAGING_MODEL else "mv-copy"
        return f"{kind}-{version}", "ms-1"

    def get(self, full_name: str, version: int) -> Any:
        key = (full_name, str(version))
        version_id, metastore_id = self.identities.get(key, self.identity(*key))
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


def test_production_is_held_to_the_commit_of_the_version_it_serves() -> None:
    """The production step reads the haute_commit of each version the production endpoint
    serves before it copies anything, and holds the record's commit to it (Never behind
    what production runs); a refusal copies nothing."""
    registry, workspace = _staged()
    registry.version(PRODUCTION_MODEL, "3", **{promotion.COMMIT_TAG: OTHER})
    workspace.serve("motor", (PRODUCTION_MODEL, "3"))
    refused = DeployError("Production runs commit bbbbbbbbbbbb, which comes after")

    with (
        patch.object(promotion, "not_behind", side_effect=refused) as held,
        pytest.raises(DeployError, match="which comes after"),
    ):
        _promote(registry, workspace)

    assert held.call_args.args[:3] == (COMMIT, [OTHER], _PROJECT)
    assert promotion.COMMIT_TAG in held.call_args.kwargs["untag"]
    assert registry.copies == []


def test_what_production_serves_is_read_by_its_commit_tags() -> None:
    registry, workspace = _staged()
    registry.version(PRODUCTION_MODEL, "3", **{promotion.COMMIT_TAG: OTHER})
    registry.version(PRODUCTION_MODEL, "4")
    workspace.serve("motor", (PRODUCTION_MODEL, "3"), (PRODUCTION_MODEL, "4"))

    assert promotion._running_commits(registry, workspace.get("motor")) == [OTHER]
    assert promotion._running_commits(registry, None) == []
