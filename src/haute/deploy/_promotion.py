"""Production released from what staging's checks passed: what the targets that do it share
(specs/deploy, Production releases what the approved run checked).

A target in ``PROMOTING_TARGETS`` releases to production the artefact a run's staging job
checked, an Azure container app's image or a Databricks model version, in place of building it
again. The run's release record names it: the staging deploy's (:func:`staged_artefact`),
then each check's, which holds staging to it before and after it scores
(:func:`hold_staging`) at the address where it alone answers (:func:`check_address`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from haute.errors import DeployError

if TYPE_CHECKING:
    from haute.deploy._config import DeployConfig
    from haute.deploy._mlflow import DeployResult
    from haute.deploy._release_record import AppImage, ModelVersion, ReleaseRecord

__all__ = [
    "STAGING",
    "Check",
    "check_address",
    "commit_or_refuse",
    "hold_staging",
    "staged_artefact",
]

#: Staging's two checks, in the order they run: each writes its own record.
Check = Literal["smoke", "impact"]

#: The staging service, as a refusal names it.
STAGING = "staging"


def commit_or_refuse(commit: str | None) -> str:
    """*commit*, the commit checked out, which a deploy records beside what it puts into
    service and a release from staging holds staging's record to; refused when git named
    none."""
    if commit is None:
        raise DeployError(
            "A deploy records the commit it puts into service, and git names none here: run "
            "it in a clone of the project with git installed and a commit checked out."
        )
    return commit


def staged_artefact(config: DeployConfig, result: DeployResult) -> ModelVersion | AppImage:
    """What a staging deploy put into service, as its *result* names it, for the staging
    deploy's release record; refused for a target whose production step builds its own,
    which writes no record."""
    from haute.deploy._config import PROMOTING_TARGETS

    if config.target not in PROMOTING_TARGETS or result.artefact is None:
        promoting = ", ".join(sorted(PROMOTING_TARGETS))
        raise DeployError(
            f"A {config.target} deploy writes no release record: only a target whose "
            f"production step releases what staging's checks passed ({promoting}) hands "
            "one on."
        )
    return result.artefact


def hold_staging(config: DeployConfig, record: ReleaseRecord) -> None:
    """Refuse unless staging serves exactly the artefact *record* names: what a check calls
    before it scores and again once scoring ends, so an answer from anything else is never
    taken for the recorded artefact's."""
    from haute.deploy._release_record import AppImage

    if isinstance(record.staging, AppImage):
        from haute.deploy._azure_container_apps import (
            _staging_app,
            open_app,
            runs_record,
        )

        app = _staging_app(config)
        if record.staging.app != app:
            raise DeployError(
                f"The release record is of the container app {record.staging.app}, and this "
                f"project's staging app is {app}."
            )
        runs_record(record, host=open_app(config, app))
        return
    from haute.deploy._databricks_promotion import registry_workspace, serves_record
    from haute.deploy._databricks_serving import serving_workspace_client
    from haute.deploy._mlflow import _resolve_mlflow_databricks

    _, registry_uri = _resolve_mlflow_databricks("to check staging's model")
    serves_record(
        record, workspace=serving_workspace_client(), registry=registry_workspace(registry_uri)
    )


def check_address(config: DeployConfig, record: ReleaseRecord) -> str:
    """Where a check scores the artefact *record* names: the recorded revision's own
    address on Azure, never the app's; the staging endpoint the record names on
    Databricks."""
    from haute.deploy._release_record import AppImage

    if isinstance(record.staging, AppImage):
        from haute.deploy._azure_container_apps import open_app, revision_address

        return revision_address(record, host=open_app(config, record.staging.app))
    return record.staging.endpoint
