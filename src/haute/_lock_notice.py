"""Whether a git action in the editor changed the project's ``requirements.lock.txt``.

A computer that installs with pip from that file (one whose policy bars uv) is left behind
it when a Bring in, a switch, a restore or any other action that rewrites the files changes
it, and nothing else says so. The routes that rewrite the files all run inside
``haute.routes.git._rewriting_tree``, which reads the file before and after (``look``) and
records what changed (``notice_for``, ``record``); the readiness answer carries the notice
(``pending``) until the analyst dismisses it or the server stops, which reinstalling needs.

It says only that the file changed. It never compares what is installed with the file: a
branch can carry an export that lags its ``uv.lock``, and ``haute gpu-setup`` swaps one
locked package for another, so a difference would not say what to do.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

from haute._scaffold_files import REQUIREMENTS_LOCK_FILE
from haute.schemas import GitLockNotice


@dataclass(frozen=True)
class LockFileSeen:
    """The file as read once: its bytes, ``None`` when there is none, or the reason it could
    not be read."""

    content: bytes | None
    unreadable: str | None = None


def look(project_root: Path) -> LockFileSeen:
    """The project's ``requirements.lock.txt`` as it is on disk now; never raises."""
    path = project_root / REQUIREMENTS_LOCK_FILE
    try:
        return LockFileSeen(path.read_bytes())
    except FileNotFoundError:
        return LockFileSeen(None)
    except OSError as exc:
        return LockFileSeen(None, unreadable=f"{type(exc).__name__}: {exc.strerror or exc}")


def notice_for(before: LockFileSeen, after: LockFileSeen) -> GitLockNotice | None:
    """What an action that found *before* and left *after* changed, or ``None``: the same
    bytes, absent both times, or unreadable both times for the same reason."""
    if after.unreadable is not None:
        if before == after:
            return None
        return GitLockNotice(state="unreadable", detail=after.unreadable)
    if before.unreadable is None and before.content == after.content:
        return None
    if after.content is None:
        return GitLockNotice(state="removed")
    return GitLockNotice(state="changed")


_lock = threading.Lock()
_pending: dict[str, GitLockNotice] = {}


def _key(project_root: Path) -> str:
    return str(project_root.resolve())


def record(project_root: Path, notice: GitLockNotice) -> None:
    """Keep *notice* for the project until it is dismissed or the server stops; a later one
    replaces it, since it says what the file is now."""
    with _lock:
        _pending[_key(project_root)] = notice


def pending(project_root: Path) -> GitLockNotice | None:
    """The project's notice still to be dismissed, or ``None``."""
    with _lock:
        return _pending.get(_key(project_root))


def dismiss(project_root: Path) -> None:
    """Forget the project's notice: the analyst has read it."""
    with _lock:
        _pending.pop(_key(project_root), None)


def clear() -> None:
    """Forget every notice (the test suite's reset)."""
    with _lock:
        _pending.clear()
