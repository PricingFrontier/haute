"""Production released from what staging's checks passed: what the targets that do it share
(specs/deploy, Production releases what the approved run checked).

A target in ``PROMOTING_TARGETS`` releases to production the artefact a run's staging job
checked, an Azure container app's image or a Databricks model version, in place of building it
again. The run's release record names it: the staging deploy's (:func:`staged_artefact`),
then each check's, which holds staging to it before and after it scores
(:func:`hold_staging`) at the address where it alone answers (:func:`check_address`). The
production step never releases a commit behind the one production runs (:func:`not_behind`).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Literal

from haute.errors import DeployError

if TYPE_CHECKING:
    from pathlib import Path

    from haute.deploy._config import DeployConfig
    from haute.deploy._mlflow import DeployResult
    from haute.deploy._release_record import AppImage, ModelVersion, ReleaseRecord

__all__ = [
    "STAGING",
    "Check",
    "check_address",
    "commit_or_refuse",
    "hold_staging",
    "not_behind",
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


def _is_ancestor(older: str, newer: str, project_root: Path) -> bool:
    """Whether *older* is an ancestor of *newer* in *project_root*'s history (a commit is its
    own); a failure to tell is raised, never read as no."""
    from haute._git_core import _run_git_rc

    code, _ = _run_git_rc("merge-base", "--is-ancestor", older, newer, cwd=project_root)
    if code not in (0, 1):
        raise DeployError(
            f"git could not compare commits {older[:12]} and {newer[:12]} in {project_root}: "
            "nothing was changed."
        )
    return code == 0


def not_behind(commit: str, running: Sequence[str], project_root: Path, *, untag: str) -> None:
    """Refuse to release *commit* when production runs a commit it is behind (specs/deploy,
    Never behind what production runs). *running* is the commits production runs now, none
    when it runs nothing recorded: each must be *commit* or an ancestor of it, in the history
    checked out in *project_root*. *untag* names the tag to remove when production's commit
    is on another history on purpose."""
    from haute._git_core import _run_git_ok

    others = [each for each in dict.fromkeys(running) if each != commit]
    if not others:
        return
    _, shallow = _run_git_ok("rev-parse", "--is-shallow-repository", cwd=project_root)
    for production in others:
        known, _ = _run_git_ok("cat-file", "-e", f"{production}^{{commit}}", cwd=project_root)
        if shallow.strip() == "true" or not known:
            raise DeployError(
                f"Production runs commit {production[:12]}, which the history checked out here "
                f"does not hold, so whether this run's commit {commit[:12]} comes after it "
                "cannot be told: check the repository out with its whole history, as the "
                "generated production jobs do, then run this step again. Nothing was changed."
            )
        if _is_ancestor(production, commit, project_root):
            continue
        if _is_ancestor(commit, production, project_root):
            raise DeployError(
                f"Production runs commit {production[:12]}, which comes after this run's "
                f"commit {commit[:12]}: releasing this run would put an older release back. "
                "To go back, revert the change on main and release the run that revert "
                "starts. Nothing was changed."
            )
        raise DeployError(
            f"Production runs commit {production[:12]}, and this run's commit {commit[:12]} "
            "is on another history: neither comes after the other, as after main's history "
            f"was rewritten. If that is meant, remove {untag}, then run this step again. "
            "Nothing was changed."
        )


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
