"""Production released from staging: what the targets that do it share (specs/deploy).

A target in ``PROMOTING_TARGETS`` releases to production what its staging service runs, an
Azure container app's image or the model version a Databricks endpoint serves, in place of
building it again. Each holds staging to the commit checked out and says the same things
when it cannot.

Production takes only what staging's checks passed, the smoke test then the impact
analysis, both on the one artefact. Each reads what staging runs before it calls it
(:func:`staging_under_check`) and, once it has passed, records its pass on that artefact
while staging still runs it (:func:`record_staging_pass`): a model version's tag on
Databricks, the app's tag on Azure, which a deploy's new release clears. The impact analysis
checks only an artefact that carries the smoke test's pass, so a deploy landing between the
two (another run of the pipeline) leaves the new artefact unchecked. A staging deploy run
again whose checks fail, or are not run, leaves its artefact without the final pass, and the
production step refuses it (:func:`unchecked`), whichever earlier run's approval releases it.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Literal

from haute._workbench_rollout import PromotionRemedies
from haute.errors import DeployError

if TYPE_CHECKING:
    from haute.deploy._config import DeployConfig

__all__ = [
    "REMEDIES",
    "STAGING",
    "Check",
    "commit_or_refuse",
    "record_staging_pass",
    "smoke_not_passed",
    "staging_under_check",
    "unchecked",
]

#: Staging's two checks, in the order they run: each records its own pass.
Check = Literal["smoke", "impact"]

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


def smoke_not_passed(runs: str) -> DeployError:
    """The refusal of an impact analysis whose staging runs what the smoke test has not
    passed: *runs* says what staging runs."""
    return DeployError(
        f"{runs}, which the smoke test has not passed: the impact analysis checks only what "
        "it passed, so a deploy that reached staging after the smoke test is not taken for "
        "the one it checked. Run the staging pipeline again."
    )


def staging_under_check(config: DeployConfig, project_root: Path, check: Check) -> str | None:
    """What staging runs as *check* begins, for a target whose production step releases it
    (``PROMOTING_TARGETS``): the image by digest on Azure, the model version on Databricks,
    each held to the commit checked out as the production step holds it; for the impact
    analysis, refused (:func:`smoke_not_passed`) unless it carries the smoke test's pass. None
    for another target, whose production step builds its own."""
    from haute.deploy._config import PROMOTING_TARGETS

    if config.target not in PROMOTING_TARGETS:
        return None
    if config.target == "databricks":
        from haute.deploy._databricks_promotion import staged_for_checks

        return staged_for_checks(config, project_root, check)
    from haute.deploy._azure_container_apps import staged_image

    return staged_image(config, project_root, check)


def record_staging_pass(
    config: DeployConfig, project_root: Path, checked: str, check: Check
) -> bool:
    """Record on staging that *check* passed *checked*, what :func:`staging_under_check` read
    as it began: True when staging still runs it, and False, with nothing recorded, when a
    deploy changed staging while it ran."""
    if config.target == "databricks":
        from haute.deploy._databricks_promotion import record_checked

        return record_checked(config, project_root, checked, check)
    from haute.deploy._azure_container_apps import record_checked as record_checked_image

    return record_checked_image(config, project_root, checked, check)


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
