"""A remote's access, and signing in to it: the one remote command that may ask the analyst.

The git panel checks the selected remote with :func:`remote_access`: a read of its ``HEAD``
advertisement and, when the clone has a commit to offer, the dry run of a push, which asks
the remote's push service for the advertisement a Push starts from and sends nothing. Both
are prompt-free, fetch nothing and move no ref. :func:`sign_in` runs the same two with the
credential helper's interaction allowed (Git Credential Manager opens its sign-in window),
so the helper keeps the credential each takes and every later remote command finds it.
Neither takes the repository lock or the fetch lock.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from pathlib import Path

from haute._git_core import (
    NO_HOOKS,
    GitDomainError,
    GitRemoteUnavailableError,
    GitSignInRequiredError,
    _assert_git_repo,
    _GitProcessTimeoutError,
    _remote_env,
    _rev_parse,
    _run_git_process,
    push_forbidden,
    refresh_failed,
    remote_failure,
    remote_host,
)
from haute._git_remote import _configured
from haute._logging import get_logger
from haute._process_tree import ProcessEndedError
from haute._project_context import current_project
from haute._sign_in_waits import SignInStoppedError, server_stopping
from haute.schemas import GitRemoteAccess

logger = get_logger(component="git.sign_in")

# The panel's check answers whatever it finds, so it is short: the read and the dry run of a
# push share it, and the browser's own deadline is longer.
_ACCESS_TIMEOUT_SECONDS: float = 20.0
# Sign in waits on the analyst: a multi-factor sign-in, in a window that a helper taking no
# parent may have opened behind the browser. Its two commands share the one wait.
_SIGN_IN_TIMEOUT_SECONDS: float = 300.0

# One sign-in at a time: a second would open a second window for the same credential.
_signing_in = threading.Lock()

# The branch the dry run of a push offers the remote. Nothing is sent, so none is ever made.
_OFFERED_REF = "refs/heads/haute-sign-in-check"
# Git's mark, under ``_GIT_LOCALE_ENV``, on a ref it would not send after comparing it with
# what the push service advertised, and the status it ends with when that is all that went
# wrong: it ran to the end and every push address answered. A push address that does not
# answer ends git at once with another status (128), whatever an earlier address said.
_REF_JUDGED = "[rejected]"
_SOME_REFS_NOT_SENT = 1


@dataclass(frozen=True)
class _Ask:
    """One command of a check, and what the analyst types in a terminal to be asked for the
    credential it needs. *push* is the one that goes to the remote's push address."""

    args: tuple[str, ...]
    by_hand: str
    push: bool = False


@dataclass(frozen=True)
class _Stopped:
    """The command a check stopped at. *failure* is what its failure says, a sign-in or a
    remote that could not be reached; ``None`` when the deadline passed with it waiting."""

    ask: _Ask
    failure: GitRemoteUnavailableError | None


@dataclass(frozen=True)
class _Found:
    """What a check found: where it *stopped*, or with every command answered, the *caution*
    of a remote that refused permission to push."""

    stopped: _Stopped | None = None
    caution: str | None = None


def _asks(remote: str, cwd: Path | None) -> tuple[_Ask, ...]:
    """A check's commands, in order.

    The read answers for everything that fetches. The dry run of a push answers for Push,
    whose service a host may guard apart from its reads (a repository anyone may read) and
    at another address (``remote.<name>.pushurl``): it asks for the advertisement a push
    starts from, runs no hook, signs nothing and sends nothing. A clone with no commit has
    nothing to offer, and no Push to make yet."""
    read = _Ask(("ls-remote", "--symref", remote, "HEAD"), f"git ls-remote {remote}")
    if _rev_parse("HEAD", cwd=cwd) is None:
        return (read,)
    offer = (
        *NO_HOOKS,
        "push",
        "--dry-run",
        "--no-signed",
        "--no-follow-tags",
        "--recurse-submodules=no",
        remote,
        f"HEAD:{_OFFERED_REF}",
    )
    return (read, _Ask(offer, f"git push --dry-run {remote} HEAD", push=True))


def _check(remote: str, cwd: Path | None, *, interactive: bool, seconds: float) -> _Found:
    """Run a check's commands under one deadline of *seconds*, stopping at the first that
    fails or outlasts it.

    The read's failure is said as every deliberate read says it (:func:`refresh_failed`).
    The dry run's is a sign-in the push address needs, a host that refused permission to
    push, which is a caution and no failure, or a push service that did not answer
    (:func:`_unreached`): a connection, a certificate or an ssh key refused there is no
    sign-in made. Only git's own refusal of the offered ref passes, and only as the whole of
    what went wrong (``_SOME_REFS_NOT_SENT`` with ``_REF_JUDGED``), since every push address
    then answered for git to judge it.

    *interactive* alone, which may wait minutes for the analyst, is also ended when the server
    is told to stop, and its helper's window with it: a :class:`GitDomainError`."""
    deadline = time.monotonic() + seconds
    caution: str | None = None
    for ask in _asks(remote, cwd):
        left = deadline - time.monotonic()
        if left <= 0:
            return _Found(_Stopped(ask, None))
        try:
            result = _run_git_process(
                *ask.args,
                errors="replace",
                cwd=cwd or current_project().root,
                env=_remote_env(cwd, interactive=interactive),
                timeout=left,
                ended=server_stopping if interactive else None,
            )
        except ProcessEndedError as exc:
            raise GitDomainError(str(SignInStoppedError())) from exc
        except _GitProcessTimeoutError:
            logger.warning(
                "git_remote_access_timed_out", remote=remote, push=ask.push, interactive=interactive
            )
            return _Found(_Stopped(ask, None))
        except OSError as exc:
            logger.warning("git_remote_access_failed", remote=remote, push=ask.push, error=str(exc))
            return _Found(_Stopped(ask, _unreached(remote, ask)))
        if result.returncode == 0:
            continue
        logger.info(
            "git_remote_access_failed", remote=remote, push=ask.push, stderr=result.stderr.strip()
        )
        if not ask.push:
            return _Found(_Stopped(ask, refresh_failed(remote, result.stderr, cwd)))
        failure = remote_failure(remote, result.stderr, _unreached(remote, ask), cwd, push=True)
        if isinstance(failure, GitSignInRequiredError):
            return _Found(_Stopped(ask, failure))
        caution = push_forbidden(remote, result.stderr, cwd)
        judged = result.returncode == _SOME_REFS_NOT_SENT and _REF_JUDGED in result.stderr
        if caution is None and not judged:
            return _Found(_Stopped(ask, failure))
    return _Found(caution=caution)


def _unreached(remote: str, ask: _Ask) -> GitRemoteUnavailableError:
    """*remote* could not be reached by *ask*: the words every deliberate read shares, or for
    the dry run of a push, whose address may be another, words that say which."""
    if not ask.push:
        return refresh_failed(remote)
    return GitRemoteUnavailableError(
        f"Could not reach '{remote}' for a push. Check your connection or credentials and "
        "try again."
    )


def _answer(remote: str, cwd: Path | None, found: _Found) -> GitRemoteAccess:
    """*found* as the panel reads it. ``ready`` says the remote answered and nothing asked
    for a sign-in, not that it will take a Push: a host may refuse one only as it is sent."""
    stopped = found.stopped
    if stopped is not None and isinstance(stopped.failure, GitSignInRequiredError):
        failure = stopped.failure
        return GitRemoteAccess(
            remote=remote, host=failure.host, state="sign_in", message=str(failure)
        )
    host = remote_host(remote, cwd)
    if stopped is not None:
        said = stopped.failure or _unreached(remote, stopped.ask)
        return GitRemoteAccess(remote=remote, host=host, state="unreachable", message=str(said))
    caution = f"{found.caution}, so a Push will be refused." if found.caution else None
    return GitRemoteAccess(remote=remote, host=host, state="ready", message=caution)


def remote_access(remote: str, cwd: Path | None = None) -> GitRemoteAccess:
    """Whether *remote* answers, needs the analyst to sign in, or could not be reached: a
    check that cannot prompt, under its own short deadline."""
    _assert_git_repo(cwd)
    _configured(remote, cwd)
    found = _check(remote, cwd, interactive=False, seconds=_ACCESS_TIMEOUT_SECONDS)
    return _answer(remote, cwd, found)


def sign_in(remote: str, cwd: Path | None = None) -> GitRemoteAccess:
    """Sign in to *remote*: its check with the credential helper allowed to ask the analyst,
    answered as :func:`remote_access` answers. A sign-in that does not finish (the window
    closed, a helper with no window to open, the deadline) answers ``sign_in`` saying so,
    with the command that asks for the same credential in a terminal."""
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
        found = _check(remote, cwd, interactive=True, seconds=_SIGN_IN_TIMEOUT_SECONDS)
    finally:
        _signing_in.release()
    stopped = found.stopped
    if stopped is not None and stopped.failure is None:
        return _unfinished(
            remote,
            cwd,
            stopped.ask,
            f"took longer than {int(_SIGN_IN_TIMEOUT_SECONDS // 60)} minutes, so Haute stopped "
            "waiting. Press Sign in to try again.",
        )
    if stopped is not None and isinstance(stopped.failure, GitSignInRequiredError):
        return _unfinished(
            remote,
            cwd,
            stopped.ask,
            "did not finish. If no sign-in window opened, sign in once from a terminal in the "
            f"project folder: {stopped.ask.by_hand}",
        )
    if stopped is None:
        logger.info("git_signed_in", remote=remote)
    return _answer(remote, cwd, found)


def _unfinished(remote: str, cwd: Path | None, ask: _Ask, what: str) -> GitRemoteAccess:
    host = remote_host(remote, cwd, push=ask.push)
    where = f" to {host}" if host else ""
    return GitRemoteAccess(
        remote=remote, host=host, state="sign_in", message=f"Signing in{where} {what}"
    )
