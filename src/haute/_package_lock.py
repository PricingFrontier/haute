"""``haute ci lock``: CI's half of the package lock of a project whose computers bar uv
(specs/pipeline-config, ``[ci] requirements_lock``).

Only uv writes ``uv.lock``, and in such a project the one place uv runs is CI. The lint job
and the Package lock workflow lock the packages and export ``requirements.lock.txt``; when the
commit does not hold both as they come out, the two are written with their key to
:data:`CI_LOCK_FOLDER`, which the Package lock workflow keeps with its run as an artifact for
the editor's Push to read (``haute._ci_lock_run``), and the check fails saying so. It installs
nothing, pushes nothing and reads no kept lock. Only GitHub's runs can be read by the editor
(:data:`~haute._scaffold.CI_LOCK_PROVIDERS`), so another provider is refused.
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
#: workflow to keep as its run's artifact (``haute-lock-<attempt>``).
CI_LOCK_FOLDER = "haute-lock"
#: The file in :data:`CI_LOCK_FOLDER` that holds the lock's key and a newline.
KEY_FILE = "key"

#: What the lint job's check and the Package lock workflow's say alike of a stale lock.
_STALE = (
    f"{' or '.join(LOCK_FILES)} in this commit is missing or out of date with pyproject.toml. "
    "CI's Package lock workflow makes both on each push that changes them: once it has run, "
    "press Push in Haute's editor, which brings both in and commits them, and this check then "
    "passes. If Push brings nothing in, bring in the default branch first."
)


class PackageLockError(Exception):
    """The lock could not be made: a provider with no CI lock, no uv, nothing to lock, or
    uv's refusal."""


def _uv(uv: str, args: list[str], project_root: Path) -> None:
    """Run ``uv`` with *args*; its refusal raised with its words."""
    code, said = run_uv(uv, args, project_root)
    if code != 0:
        raise PackageLockError(f"uv {args[0]} failed: {said}")


def _write_folder(project_root: Path, key: str) -> None:
    """:data:`CI_LOCK_FOLDER` afresh: the two files as they were made, and *key*. One there
    already, or a file or a link at its path, is removed first, never written through."""
    folder = project_root / CI_LOCK_FOLDER
    if folder.is_symlink() or folder.is_file():
        folder.unlink()
    elif folder.exists():
        shutil.rmtree(folder)
    folder.mkdir()
    for name in LOCK_FILES:
        (folder / name).write_bytes((project_root / name).read_bytes())
    (folder / KEY_FILE).write_bytes(f"{key}\n".encode("ascii"))


def check_lock(project_root: Path, say: Callable[[str], None], *, provider: str) -> bool:
    """Lock and export, and pass when ``HEAD`` holds both files as they came out. Otherwise
    write the two with their key to :data:`CI_LOCK_FOLDER` for the Package lock workflow to
    keep with its run, say what to press in the editor, and fail. A *provider* whose runs the
    editor cannot read is refused before uv runs."""
    if provider not in CI_LOCK_PROVIDERS:
        raise PackageLockError(
            ci_lock_refused(provider)
            or f"haute ci lock runs in GitHub's checks, not with [ci] provider {provider!r}."
        )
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
    say(_STALE)
    return False
