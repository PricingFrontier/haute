"""``haute ci lock``: CI's half of the package lock of a project whose computers bar uv
(specs/pipeline-config, ``[ci] requirements_lock``).

Only uv writes ``uv.lock``, and in such a project the one place uv runs is CI. The lint job
and the Package lock run (GitHub's workflow of that name, the Azure DevOps pipeline's stage)
lock the packages and export ``requirements.lock.txt``; when the commit does not hold both as
they come out, the two are written with their key to :data:`CI_LOCK_FOLDER`, which the
Package lock run keeps as an artifact for the editor's Push to read
(``haute._ci_lock_run``, ``haute._azure_lock_run``), and the check fails saying so. It
installs nothing, pushes nothing and reads no kept lock. The editor reads GitHub's runs and
Azure DevOps' (:data:`~haute._scaffold.CI_LOCK_PROVIDERS`), so another provider is refused.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path

from haute._git_package_lock import LOCK_FILES, disk_blobs, head_blobs, lock_key
from haute._scaffold import CI_LOCK_PROVIDERS, REQUIREMENTS_LOCK_EXPORT, ci_lock_refused
from haute.deploy._lock import run_uv

__all__ = ["CI_LOCK_FOLDER", "KEY_FILE", "PackageLockError", "check_lock"]

#: The folder ``haute ci lock`` writes a lock to, in the checkout, for the Package lock
#: run to keep as its artifact (``haute-lock-<attempt>``).
CI_LOCK_FOLDER = "haute-lock"
#: The file in :data:`CI_LOCK_FOLDER` that holds the lock's key and a newline.
KEY_FILE = "key"

_STALE_FILES = (
    f"{' or '.join(LOCK_FILES)} in this commit is missing or out of date with pyproject.toml. "
)
_STALE_THEN = (
    "which brings both in and commits them, and this check then passes. If Push brings "
    "nothing in, bring in the default branch first."
)
#: What the lint job's check and the Package lock run's say alike of a stale lock, by the
#: provider whose run makes it: GitHub's on a push, Azure DevOps' when the editor's Push
#: starts it.
_STALE = {
    "github": (
        f"{_STALE_FILES}CI's Package lock workflow makes both on each push that changes "
        f"them: once it has run, press Push in Haute's editor, {_STALE_THEN}"
    ),
    "azure-devops": (
        f"{_STALE_FILES}CI's Package lock run makes both, and Push in Haute's editor starts "
        f"it: once it has finished, press Push again, {_STALE_THEN}"
    ),
}


class PackageLockError(Exception):
    """The lock could not be made: a provider with no CI lock, no uv, nothing to lock, or
    uv's refusal."""


def _uv(uv: str, args: list[str], project_root: Path) -> None:
    """Run ``uv`` with *args*; its refusal raised with its words."""
    code, said = run_uv(uv, args, project_root)
    if code != 0:
        raise PackageLockError(f"uv {args[0]} failed: {said}")


def _remove_folder(project_root: Path) -> Path:
    """:data:`CI_LOCK_FOLDER`'s path, with a folder there, or a file or a link at its path,
    removed, never written through."""
    folder = project_root / CI_LOCK_FOLDER
    if folder.is_symlink() or folder.is_file():
        folder.unlink()
    elif folder.exists():
        shutil.rmtree(folder)
    return folder


def _write_folder(project_root: Path, key: str) -> None:
    """:data:`CI_LOCK_FOLDER` afresh: the two files as they were made, and *key*."""
    folder = _remove_folder(project_root)
    folder.mkdir()
    for name in LOCK_FILES:
        (folder / name).write_bytes((project_root / name).read_bytes())
    (folder / KEY_FILE).write_bytes(f"{key}\n".encode("ascii"))


def check_lock(project_root: Path, say: Callable[[str], None], *, provider: str) -> bool:
    """Lock and export, and pass when ``HEAD`` holds both files as they came out. Otherwise
    write the two with their key to :data:`CI_LOCK_FOLDER` for the Package lock run to keep,
    say what to press in the editor, and fail. A *provider* whose runs the editor cannot read
    is refused before uv runs. The folder an earlier run left on a build machine that keeps
    its checkout is removed first, so a run that fails before making a lock keeps none."""
    if provider not in CI_LOCK_PROVIDERS:
        raise PackageLockError(
            ci_lock_refused(provider)
            or "haute ci lock runs in GitHub's and Azure DevOps' checks, not with [ci] "
            f"provider {provider!r}."
        )
    _remove_folder(project_root)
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
    _write_folder(project_root, lock_key(committed))
    say(_STALE[provider])
    return False
