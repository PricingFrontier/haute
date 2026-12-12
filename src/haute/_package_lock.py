"""``haute ci lock``: CI's half of the package lock of a project whose computers bar uv
(specs/pipeline-config, ``[ci] requirements_lock``).

Only uv writes ``uv.lock``, and in such a project the one place uv runs is CI. The lint job
locks the packages and exports ``requirements.lock.txt``; when the commit does not hold both
as they come out, the two are published for the editor's Push to bring in
(``haute._git_package_lock``) and the check fails saying so. It installs nothing and reads
no published lock.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path

from haute._git_package_lock import (
    LOCK_FILES,
    PublishRefusedError,
    disk_blobs,
    head_blobs,
    lock_key,
    publish_lock,
)
from haute._scaffold import REQUIREMENTS_LOCK_EXPORT
from haute.deploy._lock import run_uv

__all__ = ["PUBLISH_NEEDS", "PackageLockError", "check_lock"]

#: What each provider needs set for CI to publish a lock, said when the remote refuses it.
PUBLISH_NEEDS = {
    "github": (
        "the lint job needs contents: write, which the workflows haute ci update writes give "
        "it, and the organisation must not limit the workflows' token to read"
    ),
    "gitlab": (
        "a Maintainer or Owner turns on Settings > CI/CD > Job token permissions > Allow Git "
        "push requests to the repository (GitLab 18.4 or later)"
    ),
    "azure-devops": (
        "a project administrator gives the project's build service, \"<project> Build Service "
        '(<organisation>)", Contribute and Create tag on the repository, under Project '
        "settings > Repositories > Security"
    ),
}

_PRESS_PUSH = (
    "Press Push in Haute's editor: it brings both in and commits them, and this check then "
    "passes. If Push brings nothing in, bring in the default branch first."
)


class PackageLockError(Exception):
    """The lock could not be made: no uv, nothing to lock, or uv's refusal."""


def _uv(uv: str, args: list[str], project_root: Path) -> None:
    """Run ``uv`` with *args*; its refusal raised with its words."""
    code, said = run_uv(uv, args, project_root)
    if code != 0:
        raise PackageLockError(f"uv {args[0]} failed: {said}")


def check_lock(project_root: Path, say: Callable[[str], None], *, provider: str) -> bool:
    """Lock and export, and pass when ``HEAD`` holds both files as they came out. Otherwise
    publish the two for the editor to bring in, say so, and fail. A remote that refuses them
    is named with what *provider* needs set (:data:`PUBLISH_NEEDS`)."""
    uv = shutil.which("uv")
    if uv is None:
        raise PackageLockError(
            "haute ci lock needs uv, which is not on PATH. It runs in CI, which installs uv."
        )
    committed = head_blobs(project_root)
    if committed[0] is None:
        raise PackageLockError("The commit checked out holds no pyproject.toml to lock.")
    _uv(uv, ["lock"], project_root)
    _uv(uv, REQUIREMENTS_LOCK_EXPORT.split()[1:], project_root)
    if disk_blobs(project_root)[1:] == committed[1:]:
        say(f"{' and '.join(LOCK_FILES)} match pyproject.toml.")
        return True
    stale = (
        f"{' or '.join(LOCK_FILES)} in this commit is missing or out of date with pyproject.toml."
    )
    try:
        made_now = publish_lock(project_root, lock_key(committed))
    except PublishRefusedError as refused:
        need = PUBLISH_NEEDS.get(provider)
        say(
            f"{stale} CI made both, and could not publish them for the editor to bring in: "
            f"{refused}" + (f" To let it, {need}." if need else "")
        )
        return False
    published = "has published them" if made_now else "published them on an earlier run"
    say(f"{stale} CI made both and {published}. {_PRESS_PUSH}")
    return False
