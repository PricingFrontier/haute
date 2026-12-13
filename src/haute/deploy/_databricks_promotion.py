"""Production released to a copy of the staging version the run checked: ``haute deploy
--from-staging RECORD`` on Databricks (specs/deploy, Production releases what the approved run
checked).

A staging deploy names the version it registered by the identity Unity Catalog gives it, read
through the registry's own workspace and the serving one alike (:func:`staged_model_version`);
the run's checks hold staging to that record (:func:`serves_record`). The production step
logs nothing: it takes the version the impact analysis's record names, whatever staging serves
now, checks its identity in both workspaces before and after copying it into the production
registered model with MLflow's ``copy_model_version``, and points the production endpoint at
the copy. Every production run makes a new copy: a copy's tags, ``source`` and ``run_id`` are
written by whoever makes the version, so none could show a re-run its own. Everything is
refused before the endpoint changes, as a :class:`~haute.errors.DeployError`.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from haute._mlflow_utils import mlflow_fluent_operation, set_tracking_uri_preserving_env
from haute.deploy._databricks_serving import (
    endpoint_update_state,
    refusal_reason,
    serving_credentials,
    serving_workspace_client,
)
from haute.deploy._mlflow import (
    DeployResult,
    _check_databricks_connectivity,
    _create_or_update_serving_endpoint,
    _resolve_mlflow_databricks,
    build_uc_model_name,
)
from haute.deploy._promotion import STAGING, commit_or_refuse, not_behind
from haute.deploy._utils import checked_out_commit
from haute.errors import DeployError

if TYPE_CHECKING:
    from haute.deploy._config import DeployConfig
    from haute.deploy._release_record import ModelVersion, ReleaseRecord

__all__ = [
    "COMMIT_TAG",
    "SOURCE_TAG",
    "promote_to_endpoint",
    "registry_workspace",
    "same_identity",
    "serves_record",
    "staged_model_version",
    "tag_commit",
    "version_identity",
]

#: The model-version tag naming the commit a version was logged from, for people reading the
#: registry. Unity Catalog allows a tag's name none of ``. , - = / :``.
COMMIT_TAG = "haute_commit"
#: The tag naming the staging version a production version was copied from, likewise.
SOURCE_TAG = "haute_source"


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
    from, for people reading the registry."""
    _tag(client, name, version, COMMIT_TAG, commit)


def _served(endpoint: Any) -> list[tuple[str, str]]:
    """The (registered model, version) pairs *endpoint* serves."""
    config = getattr(endpoint, "config", None)
    return [
        (str(entity.entity_name), str(entity.entity_version))
        for entity in getattr(config, "served_entities", None) or []
    ]


def _running_commits(client: Any, endpoint: Any | None) -> list[str]:
    """The commit each version *endpoint* serves was released from, its ``haute_commit``;
    none for no endpoint or a version without the tag."""
    if endpoint is None:
        return []
    commits = []
    for model, version in _served(endpoint):
        tags = getattr(client.get_model_version(model, version), "tags", None) or {}
        if tags.get(COMMIT_TAG):
            commits.append(str(tags[COMMIT_TAG]))
    return commits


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
    say(f"  \u2713 Copied it to version {made} of {model}")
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


def promote_to_endpoint(
    config: DeployConfig,
    project_root: Path,
    record: ReleaseRecord,
    progress: Callable[[str], None] | None = None,
    *,
    client: Any = None,
    workspace: Any = None,
    registry: Any = None,
) -> DeployResult:
    """Serve on the production endpoint a new copy of the staging version the impact
    analysis's *record* names, whatever staging serves now: nothing is logged, and nothing
    changes unless the record's commit is the one checked out in *project_root*, the
    production endpoint is not being updated, and the version is still the one the record
    names in both workspaces. *client*, *workspace* and *registry* stand in for MLflow, the
    serving workspace and the registry's workspace in tests."""
    from haute.deploy._release_record import ModelVersion

    def say(message: str) -> None:
        if progress:
            progress(message)

    endpoint_name = config.effective_endpoint_name
    if not endpoint_name:
        raise DeployError(
            "[deploy] endpoint_name is not set, so there is no production endpoint to "
            "release to: name it in haute.toml."
        )
    if not config.ci.staging_endpoint_suffix:
        raise DeployError(
            "[ci.staging] endpoint_suffix is empty, so staging and production are one "
            "endpoint: there is no staging model to release from."
        )
    staged = _recorded_version(record)
    commit = commit_or_refuse(checked_out_commit(project_root))
    if record.commit != commit:
        raise DeployError(
            f"The release record is of commit {record.commit[:12]}, and {commit[:12]} is "
            "checked out: production is released from the commit its run checked."
        )
    tracking_uri, registry_uri = _resolve_mlflow_databricks("to release staging's model")
    if client is None:
        client = _registry_client(tracking_uri, registry_uri, say)
    if workspace is None:
        workspace = serving_workspace_client(serving_credentials())
    if registry is None:
        registry = registry_workspace(registry_uri)
    model = build_uc_model_name(config)

    # A production run cancelled while it waited leaves Databricks' update going: no copy
    # is made beside it.
    endpoint = _production_endpoint(workspace, endpoint_name)
    if endpoint is not None and endpoint_update_state(endpoint) == "IN_PROGRESS":
        raise DeployError(
            f"The endpoint {endpoint_name} is being updated, by an earlier production run or "
            "in the workspace: wait until that update ends, then run this step again. Nothing "
            "was copied."
        )
    not_behind(
        commit,
        _running_commits(client, endpoint),
        project_root,
        untag=f"the {COMMIT_TAG} tag from the version of {model} the endpoint {endpoint_name} "
        "serves",
    )
    recorded = (staged.version_id, staged.metastore_id)
    if (
        same_identity(staged.model, staged.version, registry=registry, workspace=workspace)
        != recorded
    ):
        raise DeployError(
            f"Version {staged.version} of {staged.model} is no longer the version the run "
            f"checked ({staged.version_id}): the model was renamed, or the version made "
            "again. Nothing was copied: release a new run."
        )
    say(
        f"  \u2713 The run checked version {staged.version} of {staged.model} for commit "
        f"{commit[:12]}"
    )
    source = f"{staged.model}/{staged.version}"
    made = _copied(client, tracking_uri, registry_uri, source, model, commit, say)
    if (
        same_identity(staged.model, staged.version, registry=registry, workspace=workspace)
        != recorded
    ):
        raise DeployError(
            f"Version {staged.version} of {staged.model} changed while it was copied, so "
            f"version {made} of {model} may hold another version's files: the endpoint was "
            "not changed. Release a new run."
        )
    copy_id, copy_metastore = same_identity(
        model, str(made), registry=registry, workspace=workspace
    )
    endpoint_url = _create_or_update_serving_endpoint(
        config=config, uc_model_name=model, model_version=made, progress=say
    )
    return DeployResult(
        model_name=config.model_name,
        model_version=str(made),
        model_uri=f"models:/{model}/{made}",
        endpoint_url=endpoint_url,
        artefact=ModelVersion(
            endpoint=endpoint_name,
            model=model,
            version=str(made),
            version_id=copy_id,
            metastore_id=copy_metastore,
        ),
    )
