"""Production released from staging: what the targets that do it share (specs/deploy).

A target in ``PROMOTING_TARGETS`` releases to production what its staging service runs, an
Azure container app's image or the model version a Databricks endpoint serves, in place of
building it again. Each holds staging to the commit checked out and says the same things
when it cannot.
"""

from __future__ import annotations

from haute._workbench_rollout import PromotionRemedies
from haute.errors import DeployError

__all__ = ["REMEDIES", "STAGING", "commit_or_refuse"]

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
