"""Haute Deploy - package a pipeline as a live scoring API.

Public API::

    from haute.deploy import deploy, DeployConfig, DeployResult

    config = DeployConfig.from_project(Path.cwd())
    result = deploy(config)
    print(result.model_uri)
"""

from collections.abc import Callable
from pathlib import Path

from haute.deploy._config import (
    AwsEcsConfig,
    AzureContainerAppsConfig,
    CIConfig,
    ContainerConfig,
    DatabricksConfig,
    DeployConfig,
    GcpRunConfig,
    ResolvedDeploy,
    SafetyConfig,
    in_resolved_project,
    resolve_config,
)
from haute.deploy._mlflow import DeployResult, deploy_to_mlflow, get_deploy_status
from haute.deploy._validators import validate_deploy

__all__ = [
    "AwsEcsConfig",
    "AzureContainerAppsConfig",
    "CIConfig",
    "ContainerConfig",
    "DatabricksConfig",
    "DeployConfig",
    "DeployResult",
    "GcpRunConfig",
    "ResolvedDeploy",
    "SafetyConfig",
    "check_credentials",
    "deploy",
    "deploy_resolved",
    "deploy_to_mlflow",
    "get_deploy_status",
    "promote_staging",
    "resolve_config",
    "_SUPPORTED_TARGETS",
]


from haute.deploy._config import (
    _CONTAINER_PLATFORM_TARGETS,
    _SUPPORTED_TARGETS,
)


def check_credentials(config: DeployConfig) -> None:
    """Refuse a deploy whose target's credentials are not all set, before any other work.

    ``haute deploy`` calls it before parsing the pipeline, so a missing secret fails in
    seconds and names every gap at once. Databricks needs the MLflow destination and
    the serving pair (``_mlflow.check_databricks_credentials``); the container targets
    read theirs where they use them.
    """
    if config.target == "databricks":
        from haute.deploy._mlflow import check_databricks_credentials

        check_databricks_credentials()


@in_resolved_project
def _dispatch_resolved(
    resolved: ResolvedDeploy, *, progress: Callable[[str], None] | None, keep_build: bool
) -> DeployResult:
    """Ship an already validated deployment to its configured backend, which says each
    step it takes through *progress*."""
    target = resolved.config.target

    if target == "databricks":
        return deploy_to_mlflow(resolved, progress, keep_build=keep_build)

    if target == "container":
        from haute.deploy._container import deploy_to_container

        return deploy_to_container(resolved, progress, keep_build=keep_build)

    if target in _CONTAINER_PLATFORM_TARGETS:
        from haute.deploy._container import deploy_to_platform_container

        return deploy_to_platform_container(resolved, progress, keep_build=keep_build)

    raise ValueError(f"Unhandled deploy target '{target}'")  # pragma: no cover


def deploy_resolved(
    resolved: ResolvedDeploy,
    *,
    progress: Callable[[str], None] | None = None,
    keep_build: bool = False,
) -> DeployResult:
    """Deploy a resolved deployment object without resolving or validating again.

    Callers must have already run ``validate_deploy(resolved)``. This path is
    used by ``haute deploy`` after it resolves, validates, and scores test
    quotes so the backend receives that exact same resolved object. The backend
    says each step it takes through *progress*, as it takes it: a deploy builds,
    pushes and waits for minutes, and the caller's log is where it is watched.
    The build's own directory under the project's ``.haute_build`` is removed
    once it has shipped, unless *keep_build*.
    """
    try:
        return _dispatch_resolved(resolved, progress=progress, keep_build=keep_build)
    finally:
        resolved.close()


def promote_staging(
    config: DeployConfig,
    record_path: Path,
    *,
    release_code: str | None = None,
    progress: Callable[[str], None] | None = None,
) -> DeployResult:
    """Release to production the artefact the impact analysis's record at *record_path*
    names, building nothing: ``haute deploy --from-staging RECORD``, the production step of a
    target in ``PROMOTING_TARGETS`` (specs/deploy, Production releases what the approved run
    checked). Given *release_code* (GitLab's production job passes the one its starter
    typed), an empty code and one that is not the record's are refused before anything
    changes. Nothing is resolved, validated, built or logged here: the image or the model
    was, when staging was deployed, and the release refuses any other commit."""
    from haute._project_context import current_project
    from haute.deploy._config import PROMOTING_TARGETS, check_deploy_settings
    from haute.deploy._release_record import read_record
    from haute.errors import DeployError

    check_deploy_settings(config)
    if config.target not in PROMOTING_TARGETS:
        promoting = ", ".join(sorted(PROMOTING_TARGETS))
        raise DeployError(
            "--from-staging releases to production what staging's checks passed, which a "
            f"deploy to {config.target} does not hand on: it is for {promoting}."
        )
    record = read_record(
        record_path, written_by="checked", target=config.target, model=config.model_name
    )
    if release_code is not None:
        given = release_code.strip().lower()
        if not given:
            raise DeployError(
                "No release code was given, and this production step takes the one the "
                "impact report of the release shows: on GitLab, start the production job from "
                "its page with the variable HAUTE_RELEASE_CODE set to it (its Run button gives "
                "no variable)."
            )
        if given != record.release_code:
            raise DeployError(
                f"The release code {given} is not this release's ({record.release_code}): the "
                "staging job was run again since that report was made, or the code is of "
                "another pipeline. Read the impact report of the staging job this production "
                "job follows, and give its code."
            )
    project_root = config.project_dir or current_project().root
    if config.target == "databricks":
        from haute.deploy._databricks_promotion import promote_to_endpoint

        return promote_to_endpoint(config, project_root, record, progress)
    from haute.deploy._azure_container_apps import promote_to_container_app

    return promote_to_container_app(config, project_root, record, progress)


def deploy(config: DeployConfig, *, keep_build: bool = False) -> DeployResult:
    """Resolve config, validate the resolved deployment, and deploy it.

    Resolution checks the settings first (``check_deploy_settings``), so a bad target
    is refused before an unrelated error from the pipeline could be.
    """
    resolved = resolve_config(config)

    try:
        validate_deploy(resolved)
        return _dispatch_resolved(resolved, progress=None, keep_build=keep_build)
    finally:
        resolved.close()
