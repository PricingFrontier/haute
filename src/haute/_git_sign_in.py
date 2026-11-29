"""A remote's access, and signing in to it: the one remote command that may ask the analyst.

The git panel checks the selected remote with :func:`remote_access`, a prompt-free read of
its ``HEAD`` advertisement that fetches nothing and moves no ref. :func:`sign_in` runs the
same read with the credential helper's interaction allowed (Git Credential Manager opens
its sign-in window), so the helper keeps the credential the remote takes and every later
remote command finds it. Neither takes the repository lock or the fetch lock.
"""

from __future__ import annotations

import threading
from pathlib import Path

from haute._git_core import (
    GitDomainError,
    GitRemoteUnavailableError,
    GitSignInRequiredError,
    _assert_git_repo,
    _GitProcessTimeoutError,
    _remote_env,
    _run_git_process,
    refresh_failed,
    remote_host,
)
from haute._git_remote import _configured
from haute._logging import get_logger
from haute._project_context import current_project
from haute.schemas import GitRemoteAccess

logger = get_logger(component="git.sign_in")

# The panel's check reads one advertisement and answers whatever it finds, so it is short.
_ACCESS_TIMEOUT_SECONDS: float = 20.0
# Sign in waits on the analyst: a window that may have opened behind the browser, and a
# multi-factor sign-in in it.
_SIGN_IN_TIMEOUT_SECONDS: float = 300.0

# One sign-in at a time: a second would open a second window for the same credential.
_signing_in = threading.Lock()


class _TimedOutError(Exception):
    """The sign-in's read ran out of time with the helper still waiting on the analyst."""


def _read_head(remote: str, cwd: Path | None, *, interactive: bool, timeout: float) -> None:
    """``git ls-remote --symref <remote> HEAD``: nothing once the remote answers, else the
    failure raised as :func:`refresh_failed` says it (a sign-in when Git says one is needed).
    A timeout raises :class:`_TimedOutError` for Sign in to say in its own words."""
    try:
        result = _run_git_process(
            "ls-remote",
            "--symref",
            remote,
            "HEAD",
            errors="replace",
            cwd=cwd or current_project().root,
            env=_remote_env(cwd, interactive=interactive),
            timeout=timeout,
        )
    except _GitProcessTimeoutError as exc:
        logger.warning("git_remote_access_timed_out", remote=remote, interactive=interactive)
        raise _TimedOutError from exc
    except OSError as exc:
        logger.warning("git_remote_access_failed", remote=remote, error=str(exc))
        raise refresh_failed(remote) from exc
    if result.returncode != 0:
        logger.info("git_remote_access_failed", remote=remote, stderr=result.stderr.strip())
        raise refresh_failed(remote, result.stderr, cwd)


def _answer(
    remote: str, cwd: Path | None, failure: GitRemoteUnavailableError | None
) -> GitRemoteAccess:
    host = remote_host(remote, cwd)
    if failure is None:
        return GitRemoteAccess(remote=remote, host=host, state="ready")
    if isinstance(failure, GitSignInRequiredError):
        return GitRemoteAccess(remote=remote, host=host, state="sign_in", message=str(failure))
    return GitRemoteAccess(remote=remote, host=host, state="unreachable", message=str(failure))


def remote_access(remote: str, cwd: Path | None = None) -> GitRemoteAccess:
    """Whether *remote* answers, needs the analyst to sign in, or could not be reached:
    a read that cannot prompt, under its own short deadline."""
    _assert_git_repo(cwd)
    _configured(remote, cwd)
    try:
        _read_head(remote, cwd, interactive=False, timeout=_ACCESS_TIMEOUT_SECONDS)
    except _TimedOutError:
        return _answer(remote, cwd, refresh_failed(remote))
    except GitRemoteUnavailableError as failure:
        return _answer(remote, cwd, failure)
    return _answer(remote, cwd, None)


def sign_in(remote: str, cwd: Path | None = None) -> GitRemoteAccess:
    """Sign in to *remote*: its read with the credential helper allowed to ask the analyst,
    answered as :func:`remote_access` answers. A sign-in that does not finish (the window
    closed, a helper with no window to open, the deadline) answers ``sign_in`` saying so."""
    from haute.hosted import databricks_app_environment

    if databricks_app_environment() is not None:
        raise GitDomainError(
            "This hosted app reaches its repository with its deployment's token, so there is "
            "no sign-in to make here."
        )
    _assert_git_repo(cwd)
    _configured(remote, cwd)
    if not _signing_in.acquire(blocking=False):
        raise GitDomainError("Haute is already signing in. Finish in the sign-in window.")
    try:
        _read_head(remote, cwd, interactive=True, timeout=_SIGN_IN_TIMEOUT_SECONDS)
    except _TimedOutError:
        return _unfinished(
            remote,
            cwd,
            f"took longer than {int(_SIGN_IN_TIMEOUT_SECONDS // 60)} minutes, so Haute stopped "
            "waiting. Press Sign in to try again.",
        )
    except GitSignInRequiredError:
        return _unfinished(
            remote,
            cwd,
            "did not finish. If no sign-in window opened, sign in once from a terminal in the "
            f"project folder: git ls-remote {remote}",
        )
    except GitRemoteUnavailableError as failure:
        return _answer(remote, cwd, failure)
    finally:
        _signing_in.release()
    logger.info("git_signed_in", remote=remote)
    return _answer(remote, cwd, None)


def _unfinished(remote: str, cwd: Path | None, what: str) -> GitRemoteAccess:
    host = remote_host(remote, cwd)
    where = f" to {host}" if host else ""
    return GitRemoteAccess(
        remote=remote, host=host, state="sign_in", message=f"Signing in{where} {what}"
    )
