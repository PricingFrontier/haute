"""Production released from staging: what the targets that do it share (specs/deploy).

A target in ``PROMOTING_TARGETS`` releases to production what its staging service runs, an
Azure container app's image or the model version a Databricks endpoint serves, in place of
building it again. Each holds staging to the commit checked out and says the same things
when it cannot.

Production takes only what staging's checks passed. ``haute impact``, the last of them,
reads what staging runs before it scores (:func:`staging_under_check`) and, once it has
passed, records the pass on that artefact while staging still runs it
(:func:`record_staging_checked`): the model version's tag on Databricks, the app's tag on
Azure, which a deploy's new release clears. A staging deploy run again whose checks fail, or
are not run, leaves its artefact unchecked, and the production step refuses it
(:func:`unchecked`), whichever earlier run's approval releases it.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from haute._workbench_rollout import PromotionRemedies
from haute.errors import DeployError

if TYPE_CHECKING:
    from haute.deploy._config import DeployConfig

__all__ = [
    "REMEDIES",
    "STAGING",
    "commit_or_refuse",
    "record_staging_checked",
    "staging_under_check",
    "unchecked",
]

#: The staging service, as a refusal to release from it names it.
STAGING = "staging"
#: What a refusal to release from staging tells its reader to do: a deploy is what puts a
#: release on staging, and the production step of a commit's pipeline releases it.
REMEDIES = PromotionRemedies(
    first="deploy {source} first, which a merge to the main branch does.",
    again="deploy {source} again.",
    other_commit=(
        "release the commit {source} runs (the production step of the pipeline that "
        "deployed it), or deploy this one to {source} first."
    ),
)


def unchecked(runs: str) -> DeployError:
    """The refusal of a production step whose staging runs what its checks have not passed:
    *runs* says what staging runs."""
    return DeployError(
        f"{runs}, which staging's checks (the smoke test, then the impact analysis) have not "
        "passed: production takes only what they passed. Run the staging pipeline's checks "
        "again, or deploy staging again, which runs them."
    )


def staging_under_check(config: DeployConfig, project_root: Path) -> str | None:
    """What staging runs as its checks begin, for a target whose production step releases
    it (``PROMOTING_TARGETS``): the image by digest on Azure, the model version on
    Databricks, each held to the commit checked out as the production step holds it. None
    for another target, whose production step builds its own."""
    from haute.deploy._config import PROMOTING_TARGETS

    if config.target not in PROMOTING_TARGETS:
        return None
    if config.target == "databricks":
        from haute.deploy._databricks_promotion import staged_for_checks

        return staged_for_checks(config, project_root)
    from haute.deploy._azure_container_apps import staged_image

    return staged_image(config, project_root)


def record_staging_checked(config: DeployConfig, project_root: Path, checked: str) -> bool:
    """Record on staging that its checks passed *checked*, what :func:`staging_under_check`
    read as they began: True when staging still runs it, and False, with nothing recorded,
    when a deploy changed staging while they ran."""
    if config.target == "databricks":
        from haute.deploy._databricks_promotion import record_checked

        return record_checked(config, project_root, checked)
    from haute.deploy._azure_container_apps import record_checked as record_checked_image

    return record_checked_image(config, project_root, checked)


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
