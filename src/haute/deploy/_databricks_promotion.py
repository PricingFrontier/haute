"""Production served the model version staging serves: ``haute deploy --from-staging`` on
Databricks (specs/deploy, Production serves the model version staging serves).

Every deploy tags the version it registers with the commit it was logged from
(:func:`tag_commit`). The production step then logs nothing: it reads the one version the
staging endpoint serves, holds its commit to the one checked out, copies it into the
production registered model with MLflow's ``copy_model_version`` and points the production
endpoint at the copy, so the model the smoke test and the impact analysis called is the one
released. Everything is refused before anything changes, as a
:class:`~haute.errors.DeployError`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from haute._mlflow_utils import mlflow_fluent_operation, set_tracking_uri_preserving_env
from haute.deploy._databricks_serving import (
    endpoint_update_state,
    refusal_reason,
    serving_credentials,
    serving_workspace_client,
    wait_for_endpoint,
)
from haute.deploy._mlflow import (
    DeployResult,
    _check_databricks_connectivity,
    _create_or_update_serving_endpoint,
    _resolve_mlflow_databricks,
    build_uc_model_name,
)
from haute.deploy._promotion import (
    REMEDIES,
    STAGING,
    Check,
    commit_or_refuse,
    smoke_not_passed,
    unchecked,
)
from haute.deploy._utils import checked_out_commit
from haute.errors import DeployError

if TYPE_CHECKING:
    from haute.deploy._config import DeployConfig
    from haute.deploy._release_record import ModelVersion, ReleaseRecord

__all__ = [
    "CHECKED_TAG",
    "COMMIT_TAG",
    "SMOKE_TAG",
    "SOURCE_TAG",
    "promote_to_endpoint",
    "record_checked",
    "staged_for_checks",
    "staged_version",
    "tag_commit",
]

#: The model-version tag naming the commit a version was logged from. Unity Catalog allows
#: a tag's name none of ``. , - = / :``, so it is not the Azure record's ``haute-commit``.
COMMIT_TAG = "haute_commit"
#: The tag naming the staging version a production version was copied from.
SOURCE_TAG = "haute_source"
#: The tags staging's checks record on the staging version as each passes, naming the commit:
#: the smoke test's, and the impact analysis's, the last of them, which checks only a version
#: carrying the smoke test's. A production step releases no version without the last.
SMOKE_TAG = "haute_smoke_passed"
CHECKED_TAG = "haute_checked"


def _tag(client: Any, name: str, version: int | str, key: str, value: str) -> None:
    try:
        client.set_model_version_tag(name, str(version), key, value)
    except Exception as exc:  # MLflow's refusals and the SDK's alike
        raise DeployError(
            f"Databricks refused to record {key} on version {version} of {name}: "
            f"{refusal_reason(exc)} If that is a missing permission, the MLflow token's user "
            "needs the APPLY TAG privilege on the registered model, which the model's owner "
            "has. A release to production holds the version staging serves to this record."
        ) from exc


def tag_commit(client: Any, name: str, version: int | str, commit: str) -> None:
    """Record on version *version* of the registered model *name* the commit it was logged
    from: what the production step holds the version staging serves to."""
    _tag(client, name, version, COMMIT_TAG, commit)


def _served(endpoint: Any, *, pending: bool = False) -> list[tuple[str, str]]:
    """The (registered model, version) pairs *endpoint* serves, or with *pending* the ones
    an update under way is moving it to."""
    config = getattr(endpoint, "pending_config" if pending else "config", None)
    return [
        (str(entity.entity_name), str(entity.entity_version))
        for entity in getattr(config, "served_entities", None) or []
    ]


def _tags(client: Any, name: str, version: str) -> dict[str, str]:
    try:
        found = client.get_model_version(name, version)
    except Exception as exc:  # MLflow's refusals and the SDK's alike
        raise DeployError(
            f"Databricks refused to read version {version} of {name}: {refusal_reason(exc)}"
        ) from exc
    return dict(getattr(found, "tags", None) or {})


def staged_version(workspace: Any, client: Any, endpoint_name: str, model: str, commit: str) -> str:
    """The one version of *model* the staging endpoint *endpoint_name* serves, held to
    *commit*. Refused when the endpoint does not exist, is being updated, serves no version
    or more than one, serves another registered model, or serves a version that records no
    commit or another one."""
    from databricks.sdk.errors import DatabricksError, NotFound

    first, again, other = (
        each.format(source=STAGING)
        for each in (REMEDIES.first, REMEDIES.again, REMEDIES.other_commit)
    )
    try:
        endpoint = workspace.serving_endpoints.get(endpoint_name)
    except NotFound as exc:
        raise DeployError(f"{STAGING}'s endpoint {endpoint_name} does not exist: {first}") from exc
    except DatabricksError as exc:
        raise DeployError(
            f"Databricks refused to read {STAGING}'s endpoint {endpoint_name}: "
            f"{refusal_reason(exc)}"
        ) from exc
    if endpoint_update_state(endpoint) == "IN_PROGRESS":
        raise DeployError(
            f"{STAGING}'s endpoint {endpoint_name} is being updated: wait until it serves, "
            "then run this step again."
        )
    served = _served(endpoint)
    if len(served) != 1:
        count = "no model version" if not served else f"{len(served)} model versions"
        raise DeployError(
            f"{STAGING}'s endpoint {endpoint_name} serves {count}: production takes the one "
            f"version a deploy puts there, so {again}"
        )
    ((name, version),) = served
    if name != model:
        raise DeployError(
            f"{STAGING}'s endpoint {endpoint_name} serves {name}, not {model}, this project's "
            f"staging model: {again}"
        )
    recorded = _tags(client, name, version).get(COMMIT_TAG)
    if not recorded:
        raise DeployError(
            f"Version {version} of {model}, which {STAGING}'s endpoint serves, records no "
            f"commit: {again}"
        )
    if recorded != commit:
        raise DeployError(
            f"{STAGING} runs commit {recorded[:12]}, not {commit[:12]}, the commit checked "
            f"out: {other}"
        )
    return version


def _production_endpoint(workspace: Any, endpoint_name: str) -> Any | None:
    """The production endpoint as Databricks shows it, or None while it does not exist."""
    from databricks.sdk.errors import DatabricksError, NotFound

    try:
        return workspace.serving_endpoints.get(endpoint_name)
    except NotFound:
        return None
    except DatabricksError as exc:
        raise DeployError(
            f"Databricks refused to read the endpoint {endpoint_name}: {refusal_reason(exc)}"
        ) from exc


def _existing_copy(client: Any, model: str, commit: str, source: str) -> int | None:
    """The version of *model* a production step made of *source* for *commit*, read from the
    registry by the record each copy carries, whatever the endpoint shows of it: a step run
    again finds its own copy, after an update that failed or an endpoint changed by hand, and
    copies nothing. None when there is none."""
    try:
        found = client.search_model_versions(f"name='{model}'")
    except Exception as exc:  # MLflow's refusals and the SDK's alike
        if _missing(exc):
            return None
        raise DeployError(
            f"Databricks refused to list the versions of {model}: {refusal_reason(exc)}"
        ) from exc
    # The registry answers each version's number, newest first.
    for version in sorted((int(each.version) for each in found), reverse=True):
        tags = _tags(client, model, str(version))
        if tags.get(COMMIT_TAG) == commit and tags.get(SOURCE_TAG) == source:
            return version
    return None


def _missing(exc: Exception) -> bool:
    """Whether *exc* is MLflow's refusal of a registered model that does not exist yet, as
    before the first release (its ``error_code``)."""
    return getattr(exc, "error_code", None) == "RESOURCE_DOES_NOT_EXIST"


def _serves_only(endpoint: Any, model: str, version: int, *, pending: bool = False) -> bool:
    """Whether *endpoint* serves version *version* of *model* and nothing beside it, or with
    *pending* is being moved to that alone."""
    return _served(endpoint, pending=pending) == [(model, str(version))]


def _registry_client(tracking_uri: str, registry_uri: str, say: Callable[[str], None]) -> Any:
    """A client bound to the Databricks MLflow destination, as a deploy binds its own."""
    from mlflow.tracking import MlflowClient

    _check_databricks_connectivity(say)
    return MlflowClient(tracking_uri=tracking_uri, registry_uri=registry_uri)


def _copy(client: Any, tracking_uri: str, registry_uri: str, source: str, model: str) -> Any:
    """Version *source* (``<registered model>/<version>``) copied into the registered model
    *model*, which MLflow makes when it is not there yet.

    MLflow copies a Unity Catalog version by downloading its files to this machine and
    uploading them as the new version, and that download finds the registry through
    MLflow's process-global address, not *client*'s. So the copy runs with the global
    addresses set to the destination, and put back after, as a deploy's one logging call
    does: left unset, as in a CI job, the download looks in a registry on this machine's
    disk."""
    import mlflow

    with mlflow_fluent_operation():
        set_tracking_uri_preserving_env(mlflow, tracking_uri)
        mlflow.set_registry_uri(registry_uri)
        return client.copy_model_version(f"models:/{source}", model)


def _copied(
    client: Any,
    tracking_uri: str,
    registry_uri: str,
    source: str,
    model: str,
    commit: str,
    say: Callable[[str], None],
) -> int:
    """*source* copied into *model* and the copy tagged with *commit* and *source*: the new
    version's number."""
    try:
        copied = _copy(client, tracking_uri, registry_uri, source, model)
    except Exception as exc:  # MLflow's refusals and the SDK's alike
        staging_model, version = source.rsplit("/", 1)
        raise DeployError(
            f"Databricks refused to copy version {version} of {staging_model} to {model}: "
            f"{refusal_reason(exc)} If that is a missing permission, the MLflow token's user "
            "needs EXECUTE on the staging model, CREATE MODEL VERSION and APPLY TAG on the "
            "production one, and CREATE MODEL on the schema when the production model is not "
            "there yet; a model's owner has the first three."
        ) from exc
    # The registry answers the new version's number.
    made = int(copied.version)
    say(f"  ✓ Copied it to version {made} of {model}")
    _tag(client, model, made, COMMIT_TAG, commit)
    _tag(client, model, made, SOURCE_TAG, source)
    return made


def registry_workspace(registry_uri: str) -> Any:
    """The Databricks SDK client of the MLflow destination's own credentials (the
    ``DATABRICKS_MLFLOW_HOST`` and ``DATABRICKS_MLFLOW_TOKEN`` pair, or the destination's
    profile): the workspace the registry, and a copy's download, are reached through."""
    from mlflow.utils.databricks_utils import get_databricks_host_creds

    from haute.deploy._databricks_serving import pat_workspace_client

    creds = get_databricks_host_creds(registry_uri)
    if not creds.host or not creds.token:
        raise DeployError(
            "The MLflow destination has no personal access token to read a model version's "
            "identity with: set DATABRICKS_MLFLOW_HOST and DATABRICKS_MLFLOW_TOKEN."
        )
    return pat_workspace_client(creds.host.rstrip("/"), creds.token)


def version_identity(workspace: Any, model: str, version: str) -> tuple[str, str]:
    """The ``id`` and ``metastore_id`` Unity Catalog gives version *version* of *model*, as
    *workspace* reads it; refused when either is empty or the version cannot be read."""
    from databricks.sdk.errors import DatabricksError

    try:
        found = workspace.model_versions.get(model, int(version))
    except DatabricksError as exc:
        raise DeployError(
            f"Version {version} of {model} could not be read from Unity Catalog: "
            f"{refusal_reason(exc)}"
        ) from exc
    version_id = str(getattr(found, "id", "") or "")
    metastore_id = str(getattr(found, "metastore_id", "") or "")
    if not version_id or not metastore_id:
        raise DeployError(
            f"Unity Catalog gives version {version} of {model} no id or metastore id, so "
            "nothing could show a later step that it is the version this run deployed."
        )
    return version_id, metastore_id


def same_identity(model: str, version: str, *, registry: Any, workspace: Any) -> tuple[str, str]:
    """Version *version* of *model*'s identity, read through the registry's workspace and
    through the serving workspace, where the endpoints resolve the name; refused when the
    two differ, since what the endpoint serves would then not be what the registry holds."""
    held = version_identity(registry, model, version)
    served = version_identity(workspace, model, version)
    if held != served:
        raise DeployError(
            f"The MLflow workspace and the serving workspace resolve version {version} of "
            f"{model} to different versions ({held[0]} in metastore {held[1]}, {served[0]} in "
            f"metastore {served[1]}): the two must share a metastore, so the endpoints serve "
            "what the registry holds."
        )
    return held


def staged_model_version(
    endpoint: str, model: str, version: str, *, registry: Any, workspace: Any
) -> ModelVersion:
    """The ``ModelVersion`` a staging deploy registered, for the run's release record: its
    endpoint, model, version and identity, read through both workspaces."""
    from haute.deploy._release_record import ModelVersion

    version_id, metastore_id = same_identity(model, version, registry=registry, workspace=workspace)
    return ModelVersion(
        endpoint=endpoint,
        model=model,
        version=version,
        version_id=version_id,
        metastore_id=metastore_id,
    )


def _recorded_version(record: ReleaseRecord) -> ModelVersion:
    from haute.deploy._release_record import ModelVersion

    if not isinstance(record.staging, ModelVersion):
        raise DeployError(
            f"The release record names an image on a container app, not a model version: it "
            f"is a record of a {record.target} release."
        )
    return record.staging


def serves_record(record: ReleaseRecord, *, workspace: Any, registry: Any) -> None:
    """Refuse unless the staging endpoint the record names serves exactly the record's
    version: there, not updating, that version of that model and nothing beside it, whose
    identity, read through both workspaces, is still the record's."""
    from databricks.sdk.errors import NotFound

    staged = _recorded_version(record)
    try:
        endpoint = workspace.serving_endpoints.get(staged.endpoint)
    except NotFound:
        raise DeployError(
            f"{STAGING} ({staged.endpoint}) does not exist, so it serves nothing this run deployed."
        ) from None
    if endpoint_update_state(endpoint) == "IN_PROGRESS":
        raise DeployError(
            f"{STAGING} ({staged.endpoint}) is being updated, by another deploy or in the "
            "workspace: start a new run to deploy and check staging again."
        )
    served = _served(endpoint)
    if served != [(staged.model, staged.version)]:
        shown = ", ".join(f"version {v} of {m}" for m, v in served) or "nothing"
        raise DeployError(
            f"{STAGING} ({staged.endpoint}) serves {shown}, not version {staged.version} of "
            f"{staged.model} alone, which this run deployed: another deploy changed it. Start "
            "a new run to deploy and check staging again."
        )
    identity = same_identity(staged.model, staged.version, registry=registry, workspace=workspace)
    if identity != (staged.version_id, staged.metastore_id):
        raise DeployError(
            f"Version {staged.version} of {staged.model} is no longer the version this run "
            f"deployed ({staged.version_id}): the model was renamed, or the version made "
            "again. Start a new run."
        )


@dataclass(frozen=True)
class _Staging:
    """Staging as a production step and staging's checks read it: the commit checked out,
    the staging endpoint and model, the MLflow addresses, and the clients bound to them."""

    commit: str
    endpoint: str
    model: str
    tracking_uri: str
    registry_uri: str
    client: Any
    workspace: Any


def _staging(
    config: DeployConfig,
    project_root: Path,
    say: Callable[[str], None],
    *,
    client: Any = None,
    workspace: Any = None,
) -> _Staging:
    """Staging, refused when there is no staging suffix to name its endpoint with."""
    suffix = config.ci.staging_endpoint_suffix
    if not suffix:
        raise DeployError(
            "[ci.staging] endpoint_suffix is empty, so staging and production are one "
            "endpoint: there is no staging endpoint to take the model version from."
        )
    commit = commit_or_refuse(checked_out_commit(project_root))
    staging = config.override(endpoint_suffix=suffix)
    tracking_uri, registry_uri = _resolve_mlflow_databricks("to release staging's model")
    if client is None:
        client = _registry_client(tracking_uri, registry_uri, say)
    if workspace is None:
        workspace = serving_workspace_client(serving_credentials())
    return _Staging(
        commit=commit,
        endpoint=str(staging.effective_endpoint_name),
        model=build_uc_model_name(staging),
        tracking_uri=tracking_uri,
        registry_uri=registry_uri,
        client=client,
        workspace=workspace,
    )


def staged_for_checks(
    config: DeployConfig,
    project_root: Path,
    check: Check,
    *,
    client: Any = None,
    workspace: Any = None,
) -> str:
    """The version of the staging model the staging endpoint serves for the commit checked
    out in *project_root*: what *check* checks (``haute._promotion``). For the impact
    analysis, refused unless the smoke test passed that version (:data:`SMOKE_TAG`)."""
    stage = _staging(config, project_root, _quiet, client=client, workspace=workspace)
    version = staged_version(
        stage.workspace, stage.client, stage.endpoint, stage.model, stage.commit
    )
    if (
        check == "impact"
        and _tags(stage.client, stage.model, version).get(SMOKE_TAG) != stage.commit
    ):
        raise smoke_not_passed(
            f"{STAGING} ({stage.endpoint}) serves version {version} of {stage.model}"
        )
    return version


def record_checked(
    config: DeployConfig,
    project_root: Path,
    version: str,
    check: Check,
    *,
    client: Any = None,
    workspace: Any = None,
) -> bool:
    """Record on version *version* of the staging model that *check* passed it
    (:data:`SMOKE_TAG`, or for the impact analysis :data:`CHECKED_TAG`, each the commit),
    when the staging endpoint still serves it: True; False, recording nothing, when a deploy
    changed staging while the check ran."""
    stage = _staging(config, project_root, _quiet, client=client, workspace=workspace)
    serving = staged_version(
        stage.workspace, stage.client, stage.endpoint, stage.model, stage.commit
    )
    if serving != version:
        return False
    tag = SMOKE_TAG if check == "smoke" else CHECKED_TAG
    _tag(stage.client, stage.model, version, tag, stage.commit)
    return True


def _quiet(_message: str) -> None:
    """Staging's checks say nothing of binding the registry."""


def promote_to_endpoint(
    config: DeployConfig,
    project_root: Path,
    progress: Callable[[str], None] | None = None,
    *,
    client: Any = None,
    workspace: Any = None,
) -> DeployResult:
    """Serve on the production endpoint the model version the staging endpoint serves, by
    copying it into the production registered model: nothing is logged, and nothing changes
    unless staging serves one version of this project's staging model for the commit
    checked out in *project_root*. *client* and *workspace* stand in for MLflow and the
    workspace in tests."""

    def say(message: str) -> None:
        if progress:
            progress(message)

    endpoint_name = config.effective_endpoint_name
    if not endpoint_name:
        raise DeployError(
            "[deploy] endpoint_name is not set, so there is no production endpoint to "
            "release to: name it in haute.toml."
        )
    stage = _staging(config, project_root, say, client=client, workspace=workspace)
    commit, staging_model, client, workspace = (
        stage.commit,
        stage.model,
        stage.client,
        stage.workspace,
    )
    tracking_uri, registry_uri = stage.tracking_uri, stage.registry_uri
    model = build_uc_model_name(config)

    version = staged_version(workspace, client, stage.endpoint, staging_model, commit)
    say(
        f"  ✓ Staging ({stage.endpoint}) serves version {version} of {staging_model} "
        f"for commit {commit[:12]}"
    )
    if _tags(client, staging_model, version).get(CHECKED_TAG) != commit:
        raise unchecked(f"{STAGING} ({stage.endpoint}) serves version {version} of {staging_model}")
    source = f"{staging_model}/{version}"
    copy = _existing_copy(client, model, commit, source)
    endpoint = _production_endpoint(workspace, endpoint_name)
    if copy is not None and endpoint is not None:
        update = endpoint_update_state(endpoint)
        # Production serves the copy and nothing beside it, or an update to that alone is
        # under way (a run cut off while it moved): nothing to change but to wait on it.
        settled = update in ("", "NOT_UPDATING") and _serves_only(endpoint, model, copy)
        moving = update == "IN_PROGRESS" and _serves_only(endpoint, model, copy, pending=True)
        if settled or moving:
            say(
                f"  ✓ {endpoint_name} already serves version {copy} of {model}, copied from "
                "it: checking it, changing nothing"
            )
            wait_for_endpoint(workspace, endpoint_name, version=str(copy), progress=say)
            return DeployResult(
                model_name=config.model_name,
                model_version=str(copy),
                model_uri=f"models:/{model}/{copy}",
                endpoint_url=(
                    f"{serving_credentials().host}/serving-endpoints/{endpoint_name}/invocations"
                ),
            )
    if copy is None:
        made = _copied(client, tracking_uri, registry_uri, source, model, commit, say)
    else:
        # The copy is there and production does not serve it alone: an update that failed,
        # or a version added beside it by hand. Production is pointed at it again.
        made = copy
        say(f"  ✓ Version {made} of {model} is already a copy of it: serving it alone")
    endpoint_url = _create_or_update_serving_endpoint(
        config=config, uc_model_name=model, model_version=made, progress=say
    )
    return DeployResult(
        model_name=config.model_name,
        model_version=str(made),
        model_uri=f"models:/{model}/{made}",
        endpoint_url=endpoint_url,
    )
