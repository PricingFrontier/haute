"""Git repository primitives and the sole subprocess boundary for Haute."""

from __future__ import annotations

import contextlib
import contextvars
import hashlib
import inspect
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache, wraps
from pathlib import Path
from typing import Generic, Literal, ParamSpec, TypeVar, overload

from haute._credential_security import redact_sensitive_text
from haute._git_lock import holds_repository_lock, repository_mutation
from haute._git_state import OperationRecord, name_files, read_operation
from haute._logging import get_logger
from haute._project_context import current_project
from haute._project_layout import VERSIONED_FILE_LIMIT_BYTES
from haute.errors import HauteError
from haute.schemas import (
    GitBranchItem,
    GitBranchListResponse,
    GitMilestoneFork,
    GitPushRejection,
    GitRemoteLeg,
)

logger = get_logger(component="git")

DEFAULT_PROTECTED_BRANCHES = frozenset({"main", "master", "develop", "production"})

_ARCHIVE_PREFIX = "archive"

# Reconstructable caches only. Not ``files``: the analyst's local data and results,
# which git cannot bring back. Not ``output``: optimiser results were published there by
# default, and Apply Optimisation prices from them.
_VOLATILE_ARTEFACTS = (
    "__pycache__",
    ".haute_cache",
    ".cache",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".webassets-cache",
)

# Hard ceiling on a single remote read (ls-remote or fetch) so a slow / unreachable /
# auth-walled remote can never wedge the request thread (F1). Every read held to it is one
# the analyst started and waits on (Push, Catch up, Spin off a copy), as the publication
# is, so it is the publication's: a credential helper may renew a credential it holds
# first, and Git Credential Manager's first sign-in after a quiet spell takes longer than
# ten seconds. No read waits on the analyst: only Sign in does (``_git_sign_in``).
_FETCH_TIMEOUT_SECONDS: float = 60.0
# Publication can legitimately take longer than a ref advertisement/fetch, but
# it must still release the repository mutation lock on a wedged transport.
_PUSH_TIMEOUT_SECONDS: float = 60.0
# A hosted restore clones a whole project before the server accepts traffic, so
# it is allowed materially longer than a push — but still bounded, because an
# unreachable remote must surface as a gate, never as a container that never
# finishes booting.
_CLONE_TIMEOUT_SECONDS: float = 300.0
# Serialises the actual ``git fetch`` subprocess: two concurrent callers must not launch
# parallel fetches, because git races on the local .git/objects index. Stays
# process-global on purpose: git worktrees share one object store, so the exec lock must
# span them all.
_fetch_exec_lock = threading.Lock()
# Set while Push runs: its publication holds the repository lock throughout and fetches inside
# it, the one caller allowed to wait for the fetch lock under the repository lock.
_publishing = threading.local()
# Set while this thread holds the fetch lock: every `git fetch` must run under it.
_fetching = threading.local()


@contextlib.contextmanager
def fetch_lock() -> Iterator[None]:
    """Hold the fetch lock: every remote fetch runs under it, and so does every read of a
    remote's tips an action acts on (``_read_tracking``), so no read sees half a fetch.

    It is never taken under the repository lock, except during Push (``publishing``): a
    fetch can wait a minute on the network, and a repository-lock holder waiting for it
    would hold every save behind it."""
    if holds_repository_lock() and not getattr(_publishing, "active", False):
        raise RuntimeError("The fetch lock is taken before the repository lock, never under it.")
    with _fetch_exec_lock:
        _fetching.held = True
        try:
            yield
        finally:
            _fetching.held = False


@contextlib.contextmanager
def publishing() -> Iterator[None]:
    """Mark the thread as running Push, whose fetches run under the repository lock."""
    previous = getattr(_publishing, "active", False)
    _publishing.active = True
    try:
        yield
    finally:
        _publishing.active = previous


# Characters that have no business in a branch name or SHA — used by
# ``_validate_ref_name`` to block argument injection.
_BAD_REF_CHARS = re.compile(r"[\x00-\x1f\x7f~^:?*\[\]\\]")


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class GitError(HauteError):
    """Raw ``git`` operation error — unsafe to surface to HTTP.

    By default any ``GitError`` that bubbles to the HTTP layer may
    embed raw subprocess stderr (absolute paths, remote URLs, SSL
    errors, credentials) and is therefore sanitized before reaching
    the client.  The full detail remains in the structured log.

    Hand-written, user-facing messages (missing repo, duplicate
    branch, "no changes to save") use :class:`GitDomainError` so the
    HTTP handler can pass them through verbatim.  Guardrail blocks
    (protected branches) use :class:`GitGuardrailError`.
    """


class GitDomainError(GitError):
    """Hand-written user-facing git error; HTTP layer keeps it verbatim.

    Use this for any message we author ourselves (e.g. "Not a git
    repository", "Branch already exists", "No changes to save") that
    should surface to the user unchanged.  Never pass raw subprocess
    stderr into this class — it bypasses the sanitization performed
    for plain :class:`GitError`.
    """


class GitGuardrailError(GitDomainError):
    """Blocked by a safety guardrail (e.g. writing to main).

    Inherits from :class:`GitDomainError` — the message is
    hand-written and surfaces verbatim — and is distinguished from
    plain domain errors so the HTTP layer can return 403 rather than
    400.
    """


class GitPushRejectedError(GitDomainError):
    """A non-fast-forward push rejection carrying the per-leg divergence (P7 M7).

    Subclasses :class:`GitDomainError` (the message is hand-written and surfaces
    verbatim), but the HTTP layer special-cases it to a **409** with the
    structured :class:`~haute.schemas.GitPushRejection` body so the UI can draw
    the honest fork — which leg moved, by how much — instead of a dead-end
    string. The ``message`` still reads sensibly on its own for any client that
    only looks at the text.
    """

    def __init__(self, rejection: GitPushRejection) -> None:
        super().__init__(rejection.message)
        self.rejection = rejection


class GitBootstrapIncompleteError(GitDomainError):
    """An empty remote received its default branch but not the working/ledger pair.

    The message is hand-written (it names the published default and never carries
    git stderr), so the HTTP layer keeps it verbatim. The remote now holds only the
    validated default — an established remote — so the next push publishes the
    pair through the ordinary established-remote path.
    """


class GitMilestoneForkError(GitDomainError):
    """A milestone refused because it would fork the remote working branch (U4).

    Subclasses :class:`GitDomainError`, but the HTTP layer maps it to **409** with
    the structured :class:`~haute.schemas.GitMilestoneFork` body so the UI can
    warn and offer "commit anyway (creates a fork)". Only raised when the override
    is off and the working branch is measurably behind/diverged from its canonical
    remote on locally-known refs — so a local-only or offline user is never
    blocked (the gate degrades open)."""

    def __init__(self, fork: GitMilestoneFork) -> None:
        super().__init__(fork.message)
        self.fork = fork


class GitPendingSavesError(GitDomainError):
    """A bring-in refused over saves since the last milestone: the analyst commits their
    own milestone first. The HTTP layer answers 409 ``pending_saves``."""


class GitMergeUnloadableError(GitDomainError):
    """A Bring in whose merged pipelines do not load with the choices given, carrying the
    pipeline's path; the message is the loader's, naming the node or port."""

    def __init__(self, path: str, message: str) -> None:
        super().__init__(f"{path}: {message}")
        self.path = path
        self.problem = message


GitBlockedCause = Literal["lock", "untrusted-folder", "damaged-config", "signing"]


class GitBlockedError(GitDomainError):
    """Git refused a command for a cause the analyst can remove outside Haute: a lock file
    another git program holds or left behind, a folder git does not trust, a settings file
    git cannot read, or a commit it could not sign. Raised by the core's runners from git's
    own message (:func:`_blocked_by`), worded with what to do, so a probe never reads it as
    "no" (not a repository, no identity) and a command never answers it as "Git refused
    this"; git's message stays in the log, as for every refusal."""

    def __init__(self, cause: GitBlockedCause, message: str) -> None:
        super().__init__(message)
        self.cause = cause


class GitTransactionError(GitDomainError):
    """A recorded operation that can be neither put back nor finished: its refs are
    where no step of its record leaves them. Its record stays."""


class GitInterruptedError(GitDomainError):
    """A git action asked for while an operation's record is there: the operation
    stopped part-way, and only Retry may act until it is finished or put back."""

    def __init__(self, record: OperationRecord) -> None:
        self.record = record
        super().__init__(f"{record.words} stopped part-way. Choose Retry first.")


class GitRemoteUnavailableError(GitDomainError):
    """A deliberate read of or push to a remote did not go through, for a reason that passes.

    A timeout, an authentication or network failure, a transport that would not
    start or a non-zero exit, or the remote changing under a push's create-only
    lease, with git's stderr kept in the log. The message is hand-written, so the
    HTTP layer keeps it verbatim; hosted publishing retries it like any other
    transport failure rather than stopping for the analyst."""


class GitSignInRequiredError(GitRemoteUnavailableError):
    """*remote* needs the analyst to sign in to *host* (``None`` when its URL names none):
    git could not read a username or password, or the remote refused the one it was given.
    The HTTP layer answers it as ``sign_in_required``, so the editor offers Sign in."""

    def __init__(self, remote: str, host: str | None) -> None:
        self.remote = remote
        self.host = host
        where = f" to {host}" if host else ""
        super().__init__(f"Sign in{where} to reach '{remote}', then try again.")


class GitHistoryReadError(GitDomainError):
    """History could not be read, or a historical pipeline materialised or parsed safely."""


def files_in_use_message(files: list[str]) -> str:
    """The analyst's message for *files* another program holds open."""
    named = name_files(files)
    one = len(files) == 1
    return (
        f"{named} {'is' if one else 'are'} open in another program, so Haute could not "
        f"replace {'it' if one else 'them'}. Close {'it' if one else 'them'} and try again."
    )


class GitFilesInUseError(GitDomainError):
    """A command that rewrites the working tree could not write *files*: on Windows
    git cannot replace a file another program holds open."""

    def __init__(self, files: list[str]) -> None:
        self.files = files
        super().__init__(files_in_use_message(files))


class _GitProcessTimeoutError(TimeoutError):
    """A deliberately bounded Git process exceeded its timeout."""


_Output = TypeVar("_Output", str, bytes)


@dataclass(frozen=True, slots=True)
class _GitProcessResult(Generic[_Output]):
    """Immutable captured result of a Git process invocation."""

    returncode: int
    stdout: _Output
    stderr: _Output


# ---------------------------------------------------------------------------
# Public result types
# ---------------------------------------------------------------------------
#
# ``_git`` hands back the same Pydantic models that the HTTP layer exposes so
# the routes can pass results through verbatim — no dataclass-to-dict-to-model
# round-trip.


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

_P = ParamSpec("_P")
_R = TypeVar("_R")


def _serialized(func: Callable[_P, _R], *, while_interrupted: bool) -> Callable[_P, _R]:
    signature = inspect.signature(func)

    @wraps(func)
    def wrapped(*args: _P.args, **kwargs: _P.kwargs) -> _R:
        bound = signature.bind_partial(*args, **kwargs)
        cwd, project_root = bound.arguments.get("cwd"), bound.arguments.get("project_root")
        location = cwd if cwd is not None else project_root
        root = Path(location) if location is not None else current_project().root
        with repository_mutation(root):
            if not while_interrupted:
                record = read_operation(Path(project_root) if project_root is not None else root)
                if record is not None:
                    raise GitInterruptedError(record)
            return func(*args, **kwargs)

    return wrapped


def _serialized_mutation(func: Callable[_P, _R]) -> Callable[_P, _R]:
    """Run a public mutator under the repository's shared reentrant lock, refusing with
    ``GitInterruptedError`` while an operation that stopped part-way is recorded."""
    return _serialized(func, while_interrupted=False)


def _serialized_while_interrupted(func: Callable[_P, _R]) -> Callable[_P, _R]:
    """Run a mutator under the lock even while an operation is recorded: Retry, and the
    identity and preferences, which move no ref and touch no tracked file."""
    return _serialized(func, while_interrupted=True)


_GIT_LOCALE_ENV = {
    "LC_ALL": "C",
    "LANG": "C",
    "LANGUAGE": "C",
}


def _git_env(overrides: dict[str, str] | None = None) -> dict[str, str]:
    """Inherited process environment with stable Git output language."""
    return {**os.environ, **_GIT_LOCALE_ENV, **(overrides or {})}


# ---------------------------------------------------------------------------
# Ref moves. The refs that count are HEAD and everything under refs/ but
# refs/remotes/ (git's copy of another repository, which a fetch replaces): local
# branches, version labels and trash pins. Each moves only as a step of a recorded
# operation (``_git_operation``), or as a save's one commit.
# ---------------------------------------------------------------------------

# Subcommands that move no ref that counts: reads, index and file writes, config, and
# transport whose local writes land under refs/remotes/.
_MOVES_NO_REF = frozenset(
    {
        "add",
        "archive",
        "bundle",
        "cat-file",
        "check-ignore",
        "check-ref-format",
        "clone",
        "commit-tree",
        "config",
        "diff",
        "for-each-ref",
        "hash-object",
        "hook",
        # Creating a repository, or reinitialising one, moves no ref it already has.
        "init",
        "log",
        "ls-files",
        "ls-remote",
        "ls-tree",
        "merge-base",
        "merge-tree",
        "push",
        "read-tree",
        "remote",
        "restore",
        "rev-list",
        "rev-parse",
        "rm",
        "show",
        "status",
        "update-index",
        "var",
        "version",
        "write-tree",
    }
)
_MOVES_REFS = frozenset(
    {
        "am",
        "branch",
        "checkout",
        "cherry-pick",
        "commit",
        "merge",
        "pull",
        "rebase",
        "reset",
        "revert",
        "stash",
        "switch",
        "update-ref",
        "worktree",
    }
)
_TAG_LISTING = ("-l", "--list", "--points-at", "--merged", "--no-merged", "--contains")


def _moves_local_refs(args: Sequence[str]) -> bool:
    """Whether git *args* would move a ref that counts. A subcommand not classified here
    raises, so a new kind of command is classified before it can run."""
    index = 0
    while index < len(args) - 1 and args[index] == "-c":
        index += 2
    sub, rest = (args[index], args[index + 1 :]) if index < len(args) else ("", ())
    if sub in _MOVES_NO_REF:
        return False
    if sub in _MOVES_REFS:
        return True
    if sub == "symbolic-ref":
        targets = [arg for arg in rest if not arg.startswith("-")]
        return len(targets) > 1 or any(arg in ("-d", "--delete") for arg in rest)
    if sub == "tag":
        return not any(arg.split("=")[0] in _TAG_LISTING for arg in rest)
    if sub == "fetch":
        # Only a fetch that follows no tags, applies no configured mapping and names
        # every destination, each under refs/remotes/, moves no ref: by default git
        # follows tags into refs/tags/, and the remote's configured fetch refspecs,
        # which may name any ref, update refs beside the ones a command names unless
        # --refmap= empties them. The first operand is the repository (a remote, a
        # URL, a bundle's path, which on Windows holds a colon).
        refspecs = [arg for arg in rest if not arg.startswith("-")][1:]
        return not (
            "--no-tags" in rest
            and "--refmap=" in rest
            and refspecs
            and all(
                ":" in spec and spec.split(":", 1)[1].startswith("refs/remotes/")
                for spec in refspecs
            )
        )
    raise GitError(f"git {sub or '(no subcommand)'} is not classified as moving refs or not")


@dataclass(slots=True)
class _RefMovePermit:
    """What may move a ref in this context: an operation's step, or one save commit."""

    save: bool
    commits: int = 0


_REF_MOVE_PERMIT: contextvars.ContextVar[_RefMovePermit | None] = contextvars.ContextVar(
    "haute_git_ref_move_permit", default=None
)


@contextlib.contextmanager
def _ref_moves_permitted() -> Iterator[None]:
    """Let the git commands inside move refs: entered only by a recorded operation's
    steps and its recovery (``_git_operation``)."""
    token = _REF_MOVE_PERMIT.set(_RefMovePermit(save=False))
    try:
        yield
    finally:
        _REF_MOVE_PERMIT.reset(token)


@contextlib.contextmanager
def _save_commit() -> Iterator[None]:
    """Let one ``git commit`` move HEAD's branch: a save's one commit to the ledger,
    the only ref move outside a recorded operation (entered only by ``commit_save``)."""
    token = _REF_MOVE_PERMIT.set(_RefMovePermit(save=True))
    try:
        yield
    finally:
        _REF_MOVE_PERMIT.reset(token)


# The subcommands that talk to a remote. Each runs under the remote environment and a
# deadline (``_git_argv``), and Git names the remote's URL in what it says of a failure
# (``_remote_said``).
_REMOTE_SUBCOMMANDS = frozenset({"clone", "fetch", "ls-remote", "pull", "push"})


class _RemoteEnv(dict[str, str]):
    """The environment of a remote command. Only :func:`_remote_env` builds one, so no
    environment the process inherited passes for it, whatever it happens to set (hosted
    mode sets ``GIT_TERMINAL_PROMPT`` for the whole process)."""


def _git_argv(
    args: Sequence[str], *, env: dict[str, str] | None = None, timeout: float | None = None
) -> list[str]:
    """The argument list for git *args*. Every runner builds with it, and it refuses:

    - a command that would move a ref outside a recorded operation's step or a save's one
      commit;
    - a fetch run outside the fetch lock (``fetch_lock``), where a snapshot could read half
      of it;
    - a command that talks to a remote (``_REMOTE_SUBCOMMANDS``) without the remote
      environment (*env*, from :func:`_remote_env`) and a deadline (*timeout*). Only
      :func:`_run_git_process` takes both, so no other runner starts one, and a remote
      command can neither ask the analyst anything nor wait without end."""
    subcommand = _subcommand(tuple(args))
    if subcommand in _REMOTE_SUBCOMMANDS and not (
        isinstance(env, _RemoteEnv) and timeout is not None
    ):
        raise GitError(
            f"git {subcommand} talks to a remote: it runs under the remote environment "
            "and a deadline"
        )
    if subcommand == "fetch" and not getattr(_fetching, "held", False):
        raise GitError("git fetch runs under the fetch lock")
    if _moves_local_refs(args):
        permit = _REF_MOVE_PERMIT.get()
        allowed = permit is not None and (
            not permit.save or (subcommand == "commit" and permit.commits == 0)
        )
        if not allowed:
            raise GitError(f"git {subcommand} would move a ref outside a recorded operation")
        if permit is not None and permit.save:
            permit.commits += 1
    return ["git", *args]


@overload
def _run_git_process(
    *args: str,
    binary: Literal[False] = False,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    timeout: float | None = None,
    errors: str | None = None,
) -> _GitProcessResult[str]: ...


@overload
def _run_git_process(
    *args: str,
    binary: Literal[True],
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    timeout: float | None = None,
    errors: str | None = None,
) -> _GitProcessResult[bytes]: ...


def _run_git_process(
    *args: str,
    binary: bool = False,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    timeout: float | None = None,
    errors: str | None = None,
) -> _GitProcessResult[str] | _GitProcessResult[bytes]:
    """Run Git with captured output, translating only an expired timeout.

    Text output is decoded as UTF-8 with *errors* (strict by default) and universal
    newlines, as a text-mode ``subprocess.run`` would. What a remote command says on stderr
    comes back with its credentials taken out (:func:`_remote_said`)."""
    try:
        completed = _run_process_group(
            _git_argv(args, env=env, timeout=timeout),
            cwd=cwd or current_project().root,
            env=env,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise _GitProcessTimeoutError() from exc
    remote = _subcommand(args) in _REMOTE_SUBCOMMANDS
    if binary:
        said = completed.stderr
        if remote:
            said = _remote_said(said.decode("utf-8", "replace")).encode("utf-8")
        return _GitProcessResult(completed.returncode, completed.stdout, said)
    stderr = _decoded(completed.stderr, errors)
    return _GitProcessResult(
        completed.returncode,
        _decoded(completed.stdout, errors),
        _remote_said(stderr) if remote else stderr,
    )


def _remote_said(stderr: str) -> str:
    """A remote command's stderr without the credentials Git repeats in it: a URL's
    userinfo, where a token often stands as the username ("could not read Password for
    'https://<token>@host'"). Every reader of it, the logs, the incidents and the words
    read for a sign-in, gets this text and never the raw one."""
    return redact_sensitive_text(stderr)


def _decoded(output: bytes, errors: str | None) -> str:
    text = output.decode("utf-8", errors or "strict")
    return text.replace("\r\n", "\n").replace("\r", "\n")


# How long a killed command's output pipes are drained before they are abandoned to a
# process that left the group and still holds them.
_KILLED_DRAIN_SECONDS = 5.0


def _run_process_group(
    cmd: list[str], *, cwd: Path, env: dict[str, str] | None, timeout: float | None
) -> subprocess.CompletedProcess[bytes]:
    """Run *cmd* with no stdin, with every process it starts, killed together at *timeout*.

    A remote command's transport (ssh, a credential helper) is a child of git: ending git
    alone would leave it running and holding the output pipes open, and the pipes cannot
    be closed under Windows' reader threads. On POSIX the processes share a new session,
    which also leaves them no terminal to ask for a password on, and its process group is
    killed. On Windows git starts suspended and joins a job object before it runs, so every
    process it starts belongs to the job whatever becomes of its parent, and the job is
    terminated.
    """
    if sys.platform == "win32":
        import psutil

        process = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=cwd,
            env=env,
            creationflags=_CREATE_SUSPENDED,
        )
        job = None
        try:
            job = _job_holding(process.pid)
            psutil.Process(process.pid).resume()
        except BaseException:
            process.kill()
            process.communicate()
            if job is not None:
                _kernel32.CloseHandle(job)
            raise
        try:
            return _communicate_until(
                process, timeout, kill=lambda: _kernel32.TerminateJobObject(job, 1)
            )
        finally:
            _kernel32.CloseHandle(job)
    process = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=cwd,
        env=env,
        start_new_session=True,
    )
    return _communicate_until(process, timeout, kill=lambda: _kill_session(process))


def _communicate_until(
    process: subprocess.Popen[bytes], timeout: float | None, kill: Callable[[], object]
) -> subprocess.CompletedProcess[bytes]:
    """*process*'s output and exit, or at *timeout* its processes killed and the pipes drained."""
    with process:
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.communicate(timeout=_KILLED_DRAIN_SECONDS)
            raise
    return subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)


def _kill_session(process: subprocess.Popen[bytes]) -> None:
    """Kill a timed-out POSIX command's process group, every process it started."""
    if sys.platform != "win32":
        # A member that cannot be signalled must not hide the timeout itself.
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _CREATE_SUSPENDED = 0x00000004
    _PROCESS_SET_QUOTA = 0x0100
    _PROCESS_TERMINATE = 0x0001

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    _kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    _kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    _kernel32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    _kernel32.TerminateJobObject.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _kernel32.CloseHandle.restype = wintypes.BOOL

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.GetForegroundWindow.argtypes = ()
    _user32.GetForegroundWindow.restype = wintypes.HWND

    def _job_holding(pid: int) -> int:
        """A new job object holding process *pid*, still suspended, and so everything it
        will start. It is not killed when the handle closes: a credential cache git starts
        may outlive the command."""
        job = _kernel32.CreateJobObjectW(None, None)
        if not job:
            raise ctypes.WinError(ctypes.get_last_error())
        handle = _kernel32.OpenProcess(_PROCESS_SET_QUOTA | _PROCESS_TERMINATE, False, pid)
        assigned = bool(handle) and bool(_kernel32.AssignProcessToJobObject(job, handle))
        error = ctypes.get_last_error()
        if handle:
            _kernel32.CloseHandle(handle)
        if not assigned:
            _kernel32.CloseHandle(job)
            raise ctypes.WinError(error)
        return int(job)


#: Leading ``git`` arguments that run a command with none of the project's hooks: every
#: hook git looks for, ``prepare-commit-msg`` and ``post-commit`` included, which
#: ``--no-verify`` would still run. Haute's own commits (a save, the root commit) take it.
NO_HOOKS: tuple[str, ...] = ("-c", "core.hooksPath=/dev/null")


def _subcommand(args: tuple[str, ...]) -> str:
    """The git subcommand *args* run, past any leading ``-c <name>=<value>`` settings."""
    index = 0
    while index < len(args) - 1 and args[index] == "-c":
        index += 2
    return args[index] if index < len(args) else ""


_LOCK_HELD = re.compile(r"Unable to create '([^'\n]+\.lock)': File exists")
_UNTRUSTED = re.compile(r"detected dubious ownership in repository at '([^'\n]+)'")
_SAFE_DIRECTORY = re.compile(r"git config --global --add safe\.directory (.+)")
_DAMAGED_CONFIG = re.compile(r"bad config (?:file )?line (\d+) in (?:file )?(.+)")
_BAD_BOOLEAN = re.compile(r"bad boolean config value '([^'\n]*)' for '([^'\n]+)'")
# A commit git could not sign: git's words when gpg or gpgsm fails, then those of git and
# ssh-keygen for the ssh format (no key set, the key file missing, no private key for it, a
# key that asks for a passphrase, an ssh-keygen too old to sign). Read only of a commit.
_UNSIGNED = re.compile(
    r"failed to sign the data"
    r"|either user\.signingkey or gpg\.ssh\.defaultKeyCommand needs to be configured"
    r"|Couldn't load public key"
    r"|No private key found for public key"
    r"|incorrect passphrase supplied to decrypt private key"
    r"|ssh-keygen -Y sign is needed"
)
_COMMITTING = frozenset({"commit", "commit-tree"})


def _blocked_by(
    stderr: str, cwd: Path | None, *, committing: bool = False
) -> GitBlockedError | None:
    """The cause outside Haute that git's *stderr* names, worded with what to do; None for
    any other failure, which stays "Git refused this" with git's words in the log. A
    signing failure is read only of a command that commits (*committing*): an ssh key's
    words could otherwise be a push's.

    Only what the analyst needs is taken from git's words: the lock file and the settings
    file, shown relative to the project when they are in it, the line, and the
    ``safe.directory`` value git itself proposes."""
    root = cwd or current_project().root

    def shown(path: str) -> str:
        try:
            return Path(path).resolve().relative_to(root.resolve()).as_posix()
        except (OSError, ValueError):
            return path

    if (held := _LOCK_HELD.search(stderr)) is not None:
        lock = shown(held.group(1))
        return GitBlockedError(
            "lock",
            f"Another git program is using this project's repository: git found its lock "
            f"file {lock}. Wait for it to finish, then try again. If no git program is "
            f"running, one that stopped left the file behind: delete {lock}, then try again.",
        )
    if (untrusted := _UNTRUSTED.search(stderr)) is not None:
        proposed = _SAFE_DIRECTORY.search(stderr)
        value = proposed.group(1).strip() if proposed is not None else untrusted.group(1)
        return GitBlockedError(
            "untrusted-folder",
            "Git does not trust this project's folder, because another account owns it (as "
            "on a network share), so it will not work in it. To trust the folder, run: "
            f"git config --global --add safe.directory {value}",
        )
    if (damaged := _DAMAGED_CONFIG.search(stderr)) is not None:
        line, settings = damaged.group(1), shown(damaged.group(2).strip())
        return GitBlockedError(
            "damaged-config",
            f"Git can't read its settings: line {line} of {settings} is damaged. Correct or "
            "remove that line, then try again.",
        )
    if (bad := _BAD_BOOLEAN.search(stderr)) is not None:
        value, setting = bad.group(1), bad.group(2)
        return GitBlockedError(
            "damaged-config",
            f"Git can't read its settings: {setting} is set to '{value}', which is neither "
            "true nor false. Correct it, then try again.",
        )
    if committing and _UNSIGNED.search(stderr) is not None:
        return GitBlockedError(
            "signing",
            "Git is set to sign every commit, and this one could not be signed, so nothing "
            "was recorded. Check that the signing key git uses is available and signs "
            "without asking for a passphrase, then try again.",
        )
    return None


def _refused(cmd: list[str], stderr: str, args: Sequence[str], cwd: Path | None) -> GitError:
    """The error for a git command that exited non-zero: its cause in words when git names
    one the analyst can remove, else git's own message, which is logged and never said."""
    logger.warning("git_command_failed", cmd=cmd, stderr=stderr)
    subcommand = _subcommand(tuple(args))
    blocked = _blocked_by(stderr, cwd, committing=subcommand in _COMMITTING)
    return blocked or GitError(stderr or f"git {subcommand} failed")


def _run_git(
    *args: str,
    check: bool = True,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    input_text: str | None = None,
) -> str:
    """Run a git command and return stdout.  Raises ``GitError`` on failure.

    The raw subprocess stderr is wrapped in a plain :class:`GitError`
    (the sanitize-by-default class), which an edge answers as git's refusal
    under an incident (``git_refusal_answer``) and never says — raw stderr
    commonly contains absolute paths, remote URLs, SSL errors, and
    credentials. Full detail is retained in the ``git_command_failed``
    structured log.

    *env* overlays the inherited environment (used to preserve author/committer
    identity + dates when replaying commits via ``commit-tree``).
    """
    cmd = _git_argv(args)
    if input_text is None:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=cwd or current_project().root,
            env=_git_env(env),
        )
        returncode = result.returncode
        stdout = result.stdout
        stderr = result.stderr
    else:
        # Text-mode stdin translates LF to CRLF on Windows. Git's stdin
        # transaction protocols require literal LF separators, so pass bytes
        # whenever a caller supplies input.
        byte_result = subprocess.run(
            cmd,
            capture_output=True,
            cwd=cwd or current_project().root,
            env=_git_env(env),
            input=input_text.encode("utf-8"),
        )
        returncode = byte_result.returncode
        stdout = byte_result.stdout.decode("utf-8", errors="replace")
        stderr = byte_result.stderr.decode("utf-8", errors="replace")
    if _subcommand(tuple(args)) in _REMOTE_SUBCOMMANDS:
        stderr = _remote_said(stderr)
    if check and returncode != 0:
        raise _refused(cmd, stderr.strip(), args, cwd)
    return stdout.strip()


def _run_git_ok(*args: str, cwd: Path | None = None) -> tuple[bool, str]:
    """Run a git command and return (success, stdout).

    A non-zero exit is an answer ("no"), except when git refused for a cause outside Haute
    (:class:`GitBlockedError`): an untrusted folder or damaged settings would otherwise read
    as no repository, or no identity, so that is raised."""
    return_code, stdout = _run_git_rc(*args, cwd=cwd)
    return return_code == 0, stdout


def _run_git_rc(*args: str, cwd: Path | None = None) -> tuple[int, str]:
    """Run a git command and return (returncode, stdout).

    Exists alongside :func:`_run_git_ok` for callers that must distinguish a
    SEMANTIC non-zero exit from a real failure — ``merge-base --is-ancestor``
    exits 1 for "not an ancestor" (a valid, cacheable answer) but >1 for an
    unreadable object (which must never be cached). It raises only
    :class:`GitBlockedError`, for a refusal no exit code can stand for.
    """
    cmd = _git_argv(args)
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=cwd or current_project().root,
        env=_git_env(),
    )
    if result.returncode != 0:
        subcommand = _subcommand(tuple(args))
        stderr = result.stderr
        if subcommand in _REMOTE_SUBCOMMANDS:
            stderr = _remote_said(stderr)
        blocked = _blocked_by(stderr, cwd, committing=subcommand in _COMMITTING)
        if blocked is not None:
            logger.warning("git_command_failed", cmd=cmd, stderr=stderr.strip())
            raise blocked
    return result.returncode, result.stdout.strip()


def signs_commits(cwd: Path | None = None) -> bool:
    """Whether git is set to sign every commit (``commit.gpgsign``, in the repository's
    settings or the analyst's own). Only a setting left unset, or set false, signs nothing:
    one git cannot read as true or false refuses (``GitBlockedError``), so a mistyped
    setting never makes an unsigned commit where a team asked for signed ones."""
    code, raw = _run_git_rc("config", "--type=bool", "--get", "commit.gpgsign", cwd=cwd)
    if code == 1:  # not set
        return False
    if code != 0:
        raise GitError("Git could not read whether to sign commits (commit.gpgsign).")
    return raw == "true"


def _signature(cwd: Path | None, env: dict[str, str] | None) -> tuple[str, ...]:
    """What asks ``commit-tree`` for a signature when git is set to sign every commit: the
    key git is set to use. A commit keeping another committer (a copy Create & Move makes)
    is still signed by the analyst making it: git picks a GPG or X.509 key with none set by
    the committer, so their own identity names the key."""
    if not signs_commits(cwd):
        return ()
    if env is None or not any(name.startswith("GIT_COMMITTER_") for name in env):
        return ("-S",)
    keyed, _key = _run_git_ok("config", "--get", "user.signingkey", cwd=cwd)
    _formatted, form = _run_git_ok("config", "--get", "gpg.format", cwd=cwd)
    if keyed or form.strip() == "ssh":
        # A key set, or SSH's own default key command: no identity picks it.
        return ("-S",)
    identity = _run_git("var", "GIT_COMMITTER_IDENT", cwd=cwd)
    return (f"-S{identity.rsplit('>', 1)[0]}>",)


def _commit_tree(
    tree: str,
    *parents: str,
    message: str,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> str:
    """A commit of *tree* on *parents*, as Haute makes every commit but a save's (a
    milestone, a restore, a branch's first milestone, the copies Create & Move makes, a new
    repository's first commit): signed, with the key and format git is set to use, when git
    is set to sign every commit, as ``git commit`` signs a save. ``commit-tree`` reads no
    such setting itself, so the commit asks for its signature (:func:`_signature`)."""
    signed = _signature(cwd, env)
    on = [arg for parent in parents for arg in ("-p", parent)]
    return _run_git("commit-tree", *signed, tree, *on, "-m", message, cwd=cwd, env=env)


# Haute's transport when the analyst has not chosen one: OpenSSH that never prompts.
_DEFAULT_SSH_COMMAND = "ssh -oBatchMode=yes -oConnectTimeout=10"


def _ssh_command_configured(cwd: Path | None = None) -> bool:
    """Whether Git has an ssh transport of the analyst's own to run: ``GIT_SSH_COMMAND``,
    ``core.sshCommand`` or ``GIT_SSH``, the three Git consults before plain ``ssh``."""
    if "GIT_SSH_COMMAND" in os.environ or "GIT_SSH" in os.environ:
        return True
    configured, _ = _run_git_ok("config", "--get", "core.sshCommand", cwd=cwd)
    return configured


# The askpass program Haute installed itself (hosted storage's token helper), the one a
# remote command runs; empty while Haute has installed none.
_own_askpass = ""


def use_askpass(path: Path) -> None:
    """Make *path*, an askpass program Haute wrote, the one every remote command runs."""
    global _own_askpass
    _own_askpass = str(path)


def _front_window() -> int | None:
    """The handle of the window at the front of the desktop Haute runs on: the browser, as
    an analyst presses Sign in in it. ``None`` off Windows, and where no window is at the
    front (a session with no desktop, a locked screen)."""
    # The Windows branch, not an early return off it: mypy leaves a block under this test
    # unread on another platform, where `_user32` is not defined, but still reads the names
    # in code after a return.
    if sys.platform == "win32":
        handle: int | None = _user32.GetForegroundWindow()
        return handle or None
    return None


def _remote_env(
    cwd: Path | None = None, *, interactive: bool = False, inherit_askpass: bool = False
) -> _RemoteEnv:
    """The environment every remote Git command runs under (``_git_argv`` refuses one
    without it): Git itself asks nobody anything.

    No terminal prompt, no OpenSSH askpass, and no askpass program of Git's but the one
    Haute installed (:func:`use_askpass`): Git reads an empty ``GIT_ASKPASS`` as set, so it
    consults neither ``core.askPass`` nor ``SSH_ASKPASS``, and one inherited from the
    program that started Haute (an editor's, waiting on its own window) never runs. Unless
    *interactive*, which only Sign in is, Git Credential Manager may not open its sign-in
    window: it answers with a credential it holds, renewing it silently, or fails at once.

    When *interactive*, Git Credential Manager is given the window at the front
    (:func:`_front_window`) as its sign-in window's owner (``GCM_MODAL_PARENTHWND``, a
    handle in decimal), and Windows keeps a window above its owner. Given none, it takes
    the console window of the terminal Haute was started from, which an editor's terminal
    hides: the sign-in window then opens behind the browser, with no taskbar button to find
    it by.

    That is the whole of the promise. A credential helper is a program of the analyst's own,
    and one other than Git Credential Manager that asks by itself (libsecret unlocking a
    keyring, say) reads none of these settings: only the caller's deadline holds it.

    *inherit_askpass* leaves the askpass the process was started with in place. A command a
    CI job runs (``haute impact``) has no editor behind it, and the askpass its runner set
    is how the job's credential reaches Git.

    A transport the analyst configured reaches Git unchanged, in Git's own order of
    precedence: OpenSSH takes the first value of an option, and a wrapper or Plink may
    not take OpenSSH options at all, so nothing is appended to it. It must not prompt,
    which no terminal, no stdin and the caller's deadline enforce whatever it is.
    Haute's batch-mode OpenSSH command applies only when none is configured."""
    overrides = {"GIT_TERMINAL_PROMPT": "0", "SSH_ASKPASS_REQUIRE": "never"}
    if not inherit_askpass:
        overrides["GIT_ASKPASS"] = _own_askpass
    if not interactive:
        overrides["GCM_INTERACTIVE"] = "never"
    elif (front := _front_window()) is not None:
        overrides["GCM_MODAL_PARENTHWND"] = str(front)
    if not _ssh_command_configured(cwd):
        overrides["GIT_SSH_COMMAND"] = _DEFAULT_SSH_COMMAND
    return _RemoteEnv(_git_env(overrides))


# Git's own words, under ``_GIT_LOCALE_ENV``, when the remote needs the analyst to sign in:
# no credential could be read (a terminal prompt or a helper's window refused), Git is set
# never to ask for one (``credential.interactive=false``), or the remote refused the one it
# was given.
_SIGN_IN_NEEDED = re.compile(
    r"could not read (?:Username|Password) for"
    r"|unable to get password from user"
    r"|Authentication failed for"
)


def remote_host(remote: str, cwd: Path | None = None, *, push: bool = False) -> str | None:
    """The host *remote*'s URL names, without its userinfo or port: ``None`` for a URL that
    names none (a local path) or a remote with no URL. *push* reads the URL a push goes to,
    which ``remote.<name>.pushurl`` may set apart from the one a fetch reads."""
    from urllib.parse import urlsplit

    which = ("--push",) if push else ()
    ok, url = _run_git_ok("remote", "get-url", *which, remote, cwd=cwd)
    url = url.strip()
    if not ok or not url:
        return None
    if "://" in url:
        return urlsplit(url).hostname or None
    # scp-like ``user@host:path``; a Windows drive (``C:\\``) or a path is no host.
    host, colon, _path = url.partition(":")
    if not colon or "/" in host or "\\" in host or len(host) <= 1:
        return None
    return host.rpartition("@")[2] or None


def remote_failure(
    remote: str,
    stderr: str,
    said: GitRemoteUnavailableError,
    cwd: Path | None = None,
    *,
    push: bool = False,
) -> GitRemoteUnavailableError:
    """What a remote command's non-zero exit says: :class:`GitSignInRequiredError` when Git
    could not sign in to *remote*, else *said*, the caller's own words. The host is the one
    the command went to: the push URL's for a *push*."""
    if _SIGN_IN_NEEDED.search(stderr):
        return GitSignInRequiredError(remote, remote_host(remote, cwd, push=push))
    return said


# Git's own words, under ``_GIT_LOCALE_ENV``, when the host answered a request 403: it
# refused whoever asked. No sign-in changes that, and Git keeps the credential it sent, so
# it is never read as one.
_FORBIDDEN = re.compile(r"The requested URL returned error: 403\b")


def push_forbidden(remote: str, stderr: str, cwd: Path | None = None) -> str | None:
    """What a push's non-zero exit says when *remote*'s host refused permission to push
    (HTTP 403), as a clause for the caller's sentence; ``None`` for any other failure. It
    names the answer and not its cause: the account may lack write access, or an
    organisation's single sign-on or a proxy may stand in the way."""
    if not _FORBIDDEN.search(stderr):
        return None
    host = remote_host(remote, cwd, push=True)
    if host is None:
        return f"'{remote}' refused permission to push to it (HTTP 403)"
    return f"{host} refused permission to push to '{remote}' (HTTP 403)"


def refresh_failed(
    remote: str, stderr: str = "", cwd: Path | None = None
) -> GitRemoteUnavailableError:
    """A deliberate read of *remote* that failed: the words Push, Catch up and Spin off share,
    or the sign-in it needs when *stderr*, the failing command's, says so."""
    said = GitRemoteUnavailableError(
        f"Could not refresh '{remote}'. Check your connection or credentials and try again."
    )
    return remote_failure(remote, stderr, said, cwd)


#: Where a fetch keeps a remote's version labels: beside its branches and outside
#: ``refs/tags/``, so no fetch adds a label to the clone. Catch up and Spin off add the
#: ones they bring as a recorded step (``labels_to_adopt``).
LABELS_NAMESPACE = "refs/remotes/haute-labels"


#: Every fetch the core runs: no tag followed, no configured mapping applied, so only
#: the refspecs it names, all under ``refs/remotes/``, are written.
# --atomic: a fetch updates and prunes its tracking refs in one transaction, so one that fails
# moves none, and a branch and its ledger are never left from two different fetches.
SAFE_FETCH = ("--no-tags", "--refmap=", "--atomic")


def label_refspec(namespace: str) -> str:
    """The refspec that fetches a repository's version labels for *namespace*."""
    return f"+refs/tags/version/*:{LABELS_NAMESPACE}/{namespace}/version/*"


def _fetch_refs(
    remote: str, *refs: str, cwd: Path | None = None
) -> GitRemoteUnavailableError | None:
    """Run a prompt-proof, time-bounded ``git fetch``: ``None`` once it has fetched, else
    what its failure says (:func:`refresh_failed`), for the caller to raise or report.

    A fetch must never block the UI on a credential prompt or a hung connection
    (F1): every prompt is disabled (:func:`_remote_env`) and the subprocess is killed after
    ``_FETCH_TIMEOUT_SECONDS``. A failure, a timeout included, leaves the locally-known
    remote-tracking refs as they were; a fetch only ever updates ``refs/remotes/*``, so
    failing to fetch breaks no local invariant. Callers serialise via
    ``_fetch_exec_lock`` (shared object store).

    ``credential.helper`` is deliberately left intact, so a helper holding a credential
    (a token cache, Git Credential Manager's store) keeps answering; one that would have
    to ask the analyst fails at once, which the failure says as a sign-in.

    With no explicit *refs*, fetch and prune the remote's branches into
    ``refs/remotes/<remote>/`` and its version labels into ``LABELS_NAMESPACE``.
    Authoritative actions use that form so a genuinely absent optional pair leg
    is represented by a missing tracking ref rather than a failed fetch. *refs* are
    branch names, each fetched to its tracking ref. Every refspec is explicit and no
    tag is followed, so a fetch moves no ref of the clone's own.
    """
    if refs:
        refspecs = tuple(f"+refs/heads/{ref}:refs/remotes/{remote}/{ref}" for ref in refs)
        args = ("fetch", *SAFE_FETCH, remote, *refspecs, "--quiet")
    else:
        everything = (f"+refs/heads/*:refs/remotes/{remote}/*", label_refspec(remote))
        args = ("fetch", *SAFE_FETCH, "--prune", remote, *everything, "--quiet")
    try:
        result = _run_git_process(
            *args,
            cwd=cwd,
            env=_remote_env(cwd),
            timeout=_FETCH_TIMEOUT_SECONDS,
        )
    except (_GitProcessTimeoutError, OSError, UnicodeError) as exc:
        logger.warning("git_fetch_degraded", remote=remote, error=str(exc))
        return refresh_failed(remote)
    if result.returncode != 0:
        logger.debug("git_fetch_failed", remote=remote, stderr=result.stderr.strip())
        return refresh_failed(remote, result.stderr, cwd)
    return None


def git_binary_available() -> bool:
    """Return whether a git executable exists on PATH.

    Distinguishes "no git installed" (some hosted containers) from "no
    repository here" — every subprocess helper below raises
    ``FileNotFoundError`` rather than a git exit code when the binary
    itself is absent, so callers that would otherwise 500 check this
    first.
    """
    return shutil.which("git") is not None


def stage_paths(paths: Sequence[str], cwd: Path | None = None) -> None:
    """``git add`` *paths*, as git spells them from *cwd*: the one way Haute stages files.

    Each of the project's executable files among them (``EXECUTABLE_FILES``, the pre-commit
    hook) is staged ``--chmod=+x``: git takes a new file's mode from the file system, which
    has no executable bit on Windows, so the hook would be recorded 100644 and a clone on
    Linux or macOS could not run it (CLI-07).
    """
    from haute._scaffold_files import EXECUTABLE_FILES

    plain = [path for path in paths if path not in EXECUTABLE_FILES]
    executable = [path for path in paths if path in EXECUTABLE_FILES]
    if plain:
        _run_git("add", "--", *(f":(literal){path}" for path in plain), cwd=cwd)
    if executable:
        _run_git("add", "--chmod=+x", "--", *(f":(literal){path}" for path in executable), cwd=cwd)


def record_executable_files(cwd: Path) -> list[str]:
    """Record each of the project's executable files at *cwd*, its root, as executable in
    git's index, and return those it recorded: a tracked one's mode alone (its staged content
    kept, so what changed in it is still left for review), an untracked one staged by
    :func:`stage_paths` unless an ignore rule covers it, which git would never take. Git then
    keeps the mode through every later ``git add`` of it, a person's own included, where the
    file system has no executable bit."""
    from haute._scaffold_files import EXECUTABLE_FILES

    present = sorted(path for path in EXECUTABLE_FILES if (cwd / path).is_file())
    untracked: list[str] = []
    for path in present:
        # mode SP blob SP stage TAB path, the path from the repository's root, which
        # `--cacheinfo` takes whatever folder git runs in: the project may sit below it.
        listed = _run_git("ls-files", "-s", "-z", "--full-name", "--", f":(literal){path}", cwd=cwd)
        entry = next((entry for entry in listed.split("\0") if entry), None)
        if entry is None:
            untracked.append(path)
            continue
        meta, _, full_name = entry.partition("\t")
        mode, blob, _stage = meta.split()
        if mode != "100755":
            # The index's own blob with the mode changed: `update-index --chmod=+x <path>`
            # would stage the file's content from disk too.
            _run_git("update-index", "--cacheinfo", f"100755,{blob},{full_name}", cwd=cwd)
    addable: list[str] = []
    if untracked:
        # Only what git would take: a path an ignore rule covers (the project's folder
        # ignored by the repository around it) is never forced in, as the seed's are not.
        addable = _run_git(
            "ls-files",
            "-z",
            "--others",
            "--exclude-standard",
            "--",
            *(f":(literal){path}" for path in untracked),
            cwd=cwd,
        ).split("\0")
        stage_paths([path for path in untracked if path in addable], cwd)
    return [path for path in present if path not in untracked or path in addable]


def _is_git_repo(cwd: Path | None = None) -> bool:
    ok, _ = _run_git_ok("rev-parse", "--is-inside-work-tree", cwd=cwd)
    return ok


def _get_current_branch(cwd: Path | None = None) -> str:
    """Return the current branch name, or 'HEAD' if detached."""
    ok, branch = _run_git_ok("symbolic-ref", "--short", "HEAD", cwd=cwd)
    return branch if ok else "HEAD"


def _get_default_branch(cwd: Path | None = None) -> str:
    """Detect the current default branch from live ref state.

    Remote selection and ``refs/remotes/<remote>/HEAD`` can both change during a
    server session, so this ref-name lookup is deliberately not memoized.
    """
    # X5: resolve the deploy branch against the CANONICAL remote, not a hardcoded
    # ``origin`` — a clone whose sole remote is named e.g. "upstream" still reads
    # a correct default branch instead of falling through to the local guesses.
    remote = _canonical_remote(cwd)
    if remote is not None:
        ok, ref = _run_git_ok(
            "symbolic-ref",
            f"refs/remotes/{remote}/HEAD",
            "--short",
            cwd=cwd,
        )
        if ok and "/" in ref:
            return ref.split("/", 1)[1]
    # Fallback: check if 'main' or 'master' exist locally
    ok_main, _ = _run_git_ok("rev-parse", "--verify", "main", cwd=cwd)
    if ok_main:
        return "main"
    ok_master, _ = _run_git_ok("rev-parse", "--verify", "master", cwd=cwd)
    if ok_master:
        return "master"
    # No remote HEAD and neither main nor master exists locally: fall back to a
    # branch that is GUARANTEED to exist — the current one — rather than
    # inventing "main" (which would make switch-away checkouts fail, and would
    # leak the real default branch into the working-branch manager list).
    return _get_current_branch(cwd)


def _validate_ref_name(name: str) -> None:
    """Reject ref names that could be interpreted as git flags or contain
    suspicious characters.  This prevents argument injection when user-supplied
    branch names or SHAs are passed to git CLI commands.
    """
    if not name:
        raise GitDomainError("Ref name cannot be empty.")
    if name.startswith("-"):
        raise GitDomainError(f"Invalid ref name: {name!r} (must not start with '-').")
    if _BAD_REF_CHARS.search(name):
        raise GitDomainError(f"Invalid ref name: {name!r} (contains forbidden characters).")


def _is_valid_full_ref_name(name: str) -> bool:
    """Whether *name* obeys Git's full ref-name rules without normalisation.

    This mirrors ``git check-ref-format`` for fully-qualified refs.  Keeping the
    check in-process lets strict remote-advertisement parsing validate every ref
    without spawning an unbounded number of subprocesses for tag-heavy repos.
    """
    if not name.startswith("refs/") or name.endswith("/") or "//" in name:
        return False
    if name == "@" or name.endswith(".") or ".." in name or "@{" in name:
        return False
    if any(ord(char) <= 0x20 or ord(char) == 0x7F for char in name):
        return False
    if any(char in {"~", "^", ":", "?", "*", "[", "\\"} for char in name):
        return False
    components = name.split("/")
    return all(
        component and not component.startswith(".") and not component.endswith(".lock")
        for component in components
    )


def _protected_branches() -> frozenset[str]:
    """Return the protected-branch set, overridable via the
    ``HAUTE_PROTECTED_BRANCHES`` env var (comma-separated). An empty entry
    fails loudly so a misconfigured var can't silently drop a guard.
    """
    configured = os.environ.get("HAUTE_PROTECTED_BRANCHES")
    if configured is None:
        return DEFAULT_PROTECTED_BRANCHES

    branches: list[str] = []
    for raw in configured.split(","):
        branch = raw.strip()
        if not branch:
            raise GitGuardrailError("HAUTE_PROTECTED_BRANCHES contains an empty branch entry.")
        _validate_ref_name(branch)
        branches.append(branch)
    return frozenset(branches)


def _is_protected(branch: str) -> bool:
    return branch in _protected_branches()


def _assert_git_repo(cwd: Path | None = None) -> None:
    if not _is_git_repo(cwd):
        raise GitDomainError("Not a git repository. Run 'git init' first.")


def _mib(size: int) -> str:
    return f"{size / (1024 * 1024):.4g} MiB"


def _refuse_too_large_for_history(paths: list[str], root: Path, retry: str) -> None:
    """Refuse *paths*, relative to *root*, when one is a file larger than version history
    takes; *retry* ends the message ("commit again")."""
    too_large: list[str] = []
    for path in paths:
        target = root / path
        if not target.is_file():
            continue  # a deletion
        size = target.stat().st_size
        if size > VERSIONED_FILE_LIMIT_BYTES:
            too_large.append(f"{path} ({_mib(size)})")
    if too_large:
        one = len(too_large) == 1
        raise GitDomainError(
            f"{', '.join(too_large)} {'is' if one else 'are'} too large for version history, "
            f"which takes files up to {_mib(VERSIONED_FILE_LIMIT_BYTES)}. Move "
            f"{'it' if one else 'them'} to the project's files/data/ folder, which stays on this "
            f"machine, and {retry}."
        )


def _free_pair_name(stem: str, *, bare_first: bool, cwd: Path | None = None) -> str:
    """The first of ``<stem>`` (when *bare_first*), ``<stem>-<YYYYMMDD>``,
    ``<stem>-<YYYYMMDD>-2``, … for which BOTH the name and its ledger are free, so the pair
    collides with no existing branch on either ref, nor sits beside one git cannot keep
    with it.

    A branch named as a folder of *stem* (``archive`` for ``archive/<X>``) is in the way of
    every candidate, since they differ only in their last part: that is refused, naming it."""
    above = _branch_in_the_way(stem, cwd, above_only=True)
    if above is not None:
        raise GitDomainError(
            f"Haute can't make the branch '{stem}': {_clash_words(stem, above)}. "
            f"Delete '{above}' first: Deleted keeps it, to restore under another name."
        )

    def taken(name: str) -> bool:
        return (
            _rev_parse(name, cwd=cwd) is not None
            or _rev_parse(ledger_name(name), cwd=cwd) is not None
            or _branch_in_the_way(name, cwd) is not None
        )

    if bare_first and not taken(stem):
        return stem
    dated = f"{stem}-{datetime.now(UTC).strftime('%Y%m%d')}"
    candidate = dated
    counter = 2
    while taken(candidate):
        candidate = f"{dated}-{counter}"
        counter += 1
    return candidate


def _canonical_remote(cwd: Path | None = None) -> str | None:
    """The single remote haute reads divergence against (X5).

    The read-side baseline must name ONE remote so it can't disagree with the
    push target: ``origin`` when configured, else the sole remote when exactly
    one exists, else ``None`` — genuinely ambiguous (several non-origin remotes)
    or offline, in which case callers report "can't tell" rather than guessing a
    wrong baseline against a non-existent ``origin/<default>``. The push surface
    still accepts any remote by name; this only governs the status /
    default-branch reads.
    """
    remotes = _remote_names(cwd)
    if "origin" in remotes:
        return "origin"
    if len(remotes) == 1:
        return remotes[0]
    return None


def _workbench_form_part(path: Path) -> str | None:
    """A workbench form folder's file as a save's message names it: ``workbench/`` and its
    path in the folder without ``.json``, such as ``workbench/components/layers``; None for
    any other file."""
    parts = path.parts
    if "workbench" not in parts or path.suffix != ".json":
        return None
    inside = parts[len(parts) - 1 - parts[::-1].index("workbench") :]
    return "/".join(inside).removesuffix(".json")


def _generate_commit_message(changed_files: list[str]) -> str:
    """Generate a human-readable commit message from changed file paths."""
    if not changed_files:
        return "Save progress"

    # Extract meaningful names
    names: list[str] = []
    for f in changed_files:
        p = Path(f)
        form_part = _workbench_form_part(p)
        if form_part is not None:
            names.append(form_part)
        elif p.suffix == ".py" and p.stem != "__init__":
            names.append(p.stem)
        elif p.suffix == ".json" and "config" in str(p):
            names.append(f"config/{p.stem}")
        elif p.name.endswith(".haute.json"):
            continue  # Skip sidecar files from the message
        else:
            names.append(p.name)

    if not names:
        return "Save progress"
    if len(names) == 1:
        return f"Updated {names[0]}"
    if len(names) <= 3:
        return f"Updated {', '.join(names)}"
    return f"Updated {len(names)} files"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def _list_branches_with_tips(
    cwd: Path | None = None,
) -> tuple[GitBranchListResponse, dict[str, str]]:
    """List all local branches (user's first), plus a ``{short ref name: tip
    SHA}`` map covering EVERY local head (ledgers and archived pairs included),
    both read from a single ``for-each-ref`` call via ``%(objectname)``.

    The graph and branch-manager paths key their content-addressed caches by
    these tips instead of issuing per-branch ``rev-parse`` subprocesses — refs
    are resolved to SHAs exactly once per request, here.

    The format carries only names, tips and commit times: no per-branch
    ahead-behind walk, because no caller consumes commit counts. Branches sort by
    name with archived ones last (the branch-manager render order and the startup
    modal's ``eligible[0]`` preselection follow it)."""
    _assert_git_repo(cwd)

    current = _get_current_branch(cwd)

    ref_format = "%(refname:short)\t%(objectname)\t%(committerdate:iso-strict)"
    ok, raw = _run_git_ok(
        "for-each-ref",
        "--sort=-committerdate",
        f"--format={ref_format}",
        "refs/heads/",
        cwd=cwd,
    )

    branches: list[GitBranchItem] = []
    tips: dict[str, str] = {}
    if ok and raw:
        for line in raw.splitlines():
            parts = line.split("\t")
            if len(parts) < 3:
                continue

            name = parts[0]
            tip_sha = parts[1]
            commit_time = parts[2]
            tips[name] = tip_sha

            branches.append(
                GitBranchItem(
                    name=name,
                    is_current=name == current,
                    is_archived=name.startswith(f"{_ARCHIVE_PREFIX}/"),
                    last_commit_time=commit_time,
                )
            )

    branches.sort(key=lambda b: (b.is_archived, b.name))

    return GitBranchListResponse(current=current, branches=branches), tips


# ---------------------------------------------------------------------------
# v1 engine — working/ledger branch-pair model
#
# Every working branch <W> is paired with a ledger branch <W>-save. Saves
# commit on the ledger (one commit per save); "save & commit" merges the
# ledger into the working branch with an always-real merge commit, so the
# working branch's first-parent chain reads as deliberate milestones while
# full save granularity stays reachable through each merge's second parent.
# HEAD lives on the ledger during normal operation.
#
# Healthy-state invariant (NOT naive ancestry — false from the first
# milestone onward): the working branch advances only via merges whose
# second parent is on its ledger; the working tip's TREE equals the tree of
# merge-base(working, ledger), which is the last-merged ledger commit (or
# the spawn point before any milestone exists).
# ---------------------------------------------------------------------------

LEDGER_SUFFIX = "-save"

BranchCategory = str  # "protected" | "ledger" | "working"


def ledger_name(working: str) -> str:
    """Return the ledger branch name paired with *working*."""
    return f"{working}{LEDGER_SUFFIX}"


def working_name(ledger: str) -> str | None:
    """Return the working branch a ledger serves, or None if not a ledger name."""
    if ledger.endswith(LEDGER_SUFFIX) and len(ledger) > len(LEDGER_SUFFIX):
        return ledger[: -len(LEDGER_SUFFIX)]
    return None


def branch_category(branch: str) -> BranchCategory:
    """Classify a branch name into the model's trichotomy.

    Naming-convention markers only: protected set first, then the ledger
    suffix, everything else is a working-branch candidate.
    """
    if _is_protected(branch):
        return "protected"
    if working_name(branch) is not None:
        return "ledger"
    return "working"


def is_eligible_working_branch(branch: str) -> bool:
    """Whether *branch* may be chosen as a working branch."""
    return branch_category(branch) == "working"


def _branch_name_problem(name: str) -> str | None:
    """The first of git's branch-name rules *name* breaks, in words; None when it keeps them."""
    if not name:
        return "it is empty"
    if name in {"HEAD", "@"}:
        return f"git keeps '{name}' for the version open now"
    if name.startswith("-"):
        return "it starts with '-'"
    if " " in name:
        return "it contains a space"
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in name):
        return "it contains a control character"
    for char in "~^:?*[\\":
        if char in name:
            return f"it contains '{char}'"
    for sequence in ("..", "@{", "//"):
        if sequence in name:
            return f"it contains '{sequence}'"
    if name.startswith("/"):
        return "it starts with '/'"
    for ending in ("/", ".lock", "."):
        if name.endswith(ending):
            return f"it ends with '{ending}'"
    if name.startswith("."):
        return "it starts with '.'"
    parts = name.split("/")
    if any(part.startswith(".") for part in parts):
        return "a part of it starts with '.'"
    if any(part.endswith(".lock") for part in parts):
        return "a part of it ends with '.lock'"
    return None


def _branch_name_refused(name: str, problem: str) -> GitDomainError:
    # A name git cannot use (a space typed into the name box) would otherwise fail as
    # raw git stderr, which the routes can only report as "Operation failed".
    return GitDomainError(
        f"'{name}' can't be used as a branch name: {problem}. "
        "Use letters, numbers, dashes and slashes."
    )


def _assert_new_branch_name(name: str, cwd: Path | None = None) -> None:
    """Refuse a typed branch name git cannot use, or could not keep beside the branches
    there are, naming the rule it breaks or the branch in its way.

    ``git check-ref-format --branch`` is the authority on the name's form: a name the
    in-process rules let through is still refused, in words, if git would not take it. It
    says nothing of the branches that exist, so the clash is checked here too."""
    from haute._config_io import is_windows_reserved_filename

    problem = _branch_name_problem(name)
    if problem is None:
        accepted, checked = _run_git_ok("check-ref-format", "--branch", name, cwd=cwd)
        if not accepted or checked != name:
            problem = "git does not accept it as a branch name"
    if problem is not None:
        raise _branch_name_refused(name, problem)
    # Every git keeps a branch as a file, so a part Windows keeps for a device cannot name
    # one there: refused on every platform, as a file of that name is, to keep the project
    # one a colleague on Windows can fetch.
    device = next((part for part in name.split("/") if is_windows_reserved_filename(part)), None)
    if device is not None:
        raise GitDomainError(
            f"'{name}' can't be used as a branch name: Windows keeps "
            f"'{device.split('.', 1)[0]}' for a device, "
            "so the branch could not exist there. Choose another name."
        )
    in_the_way = _branch_in_the_way(name, cwd)
    if in_the_way is not None:
        raise GitDomainError(
            f"'{name}' can't be used as a branch name: {_clash_words(name, in_the_way)}. "
            "Choose another name."
        )


def _local_branch_names(cwd: Path | None) -> list[str]:
    raw = _run_git("for-each-ref", "--format=%(refname:strip=2)", "refs/heads/", cwd=cwd)
    return raw.splitlines()


def _branch_in_the_way(name: str, cwd: Path | None, *, above_only: bool = False) -> str | None:
    """The local branch a new branch *name* and its ledger cannot exist beside: one named as
    a folder of either (``motor`` for ``motor/renewal``), or, unless *above_only*, one inside
    a folder either would be (``team/home`` for ``team``).

    Git keeps each branch as a file under ``refs/heads/``, so a name cannot be a file and a
    folder at once, and git's own refusal ("cannot lock ref") reaches the analyst only as an
    operation that failed. Compared in any letter case, as git on Windows and macOS keeps
    those files. A branch of exactly the name is "already exists", the callers' own check."""
    wanted = [candidate.casefold() for candidate in (name, ledger_name(name))]
    for existing in _local_branch_names(cwd):
        folded = existing.casefold()
        for want in wanted:
            if want.startswith(f"{folded}/") or (not above_only and folded.startswith(f"{want}/")):
                return existing
    return None


def _clash_words(name: str, existing: str) -> str:
    return (
        f"the branch '{existing}' exists, and git can't keep both it and '{name}', since one "
        "would be a folder of the other"
    )


def _assert_eligible_working(branch: str) -> None:
    problem = _branch_name_problem(branch)
    if problem is not None:
        raise _branch_name_refused(branch, problem)
    category = branch_category(branch)
    if category == "protected":
        raise GitGuardrailError(
            f"'{branch}' is a protected branch and cannot be used as a working branch."
        )
    if category == "ledger":
        raise GitGuardrailError(
            f"'{branch}' ends in '{LEDGER_SUFFIX}', which Haute keeps for each branch's "
            "saves. Choose another name."
        )


def _validate_managed_working_branch(branch: str, cwd: Path | None = None) -> None:
    """Validate the untracked clone-state value before it reaches Git commands."""
    full_ref = f"refs/heads/{branch}"
    if (
        not branch
        or branch in {"HEAD", "@"}
        or branch.startswith("-")
        or not _is_valid_full_ref_name(full_ref)
    ):
        raise GitDomainError(f"Invalid working branch {branch!r} in clone state.")
    _validate_ref_name(branch)
    ok, checked = _run_git_ok("check-ref-format", "--branch", branch, cwd=cwd)
    if not ok or checked.strip() != branch:
        raise GitDomainError(f"Invalid working branch {branch!r} in clone state.")
    _assert_eligible_working(branch)


def _rev_parse(ref: str, cwd: Path | None = None) -> str | None:
    """SHA for *ref*, or None when the ref does not resolve."""
    ok, sha = _run_git_ok("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", cwd=cwd)
    return sha.strip() if ok and sha.strip() else None


def commit_parent(sha: str, cwd: Path | None = None) -> str | None:
    """The first parent of commit *sha*, or None for a root commit.

    *sha* must be a full or abbreviated hexadecimal commit id, so no ref
    syntax can reach git through it.
    """
    if not sha or any(char not in "0123456789abcdef" for char in sha):
        raise GitDomainError(f"Not a commit id: {sha!r}.")
    return _rev_parse(f"{sha}^", cwd=cwd)


@lru_cache(maxsize=1024)
def _tree_of_cached(sha: str, cwd_key: str) -> str:
    """Cached inner — a commit's tree SHA is content-addressed. ``_run_git``
    raises on failure and ``lru_cache`` never memoises a raising call, so an
    unreadable object is never cached."""
    return _run_git("rev-parse", f"{sha}^{{tree}}", cwd=Path(cwd_key) if cwd_key else None).strip()


def _tree_of(ref: str, cwd: Path | None = None) -> str:
    """Tree object SHA for a commit-ish. Cached per (sha, cwd) when *ref* is a
    full SHA — a commit's tree never changes — so the invariant check and the
    milestone/save folds, which resolve refs to SHAs before calling here, pay
    the ``rev-parse`` only once per distinct commit."""
    if _is_full_sha(ref):
        return _tree_of_cached(ref, str(cwd) if cwd else "")
    return _run_git("rev-parse", f"{ref}^{{tree}}", cwd=cwd).strip()


# ---------------------------------------------------------------------------
# Content-addressed caches — a full commit SHA names an immutable object, so
# any pure derivation from full SHAs (ancestry, merge-base, parents, the
# first-parent spine, a windowed log) is itself immutable and can be cached
# forever with no invalidation story. Ref names are NOT invariant, so only
# full-40-hex-SHA arguments take the cached path (anything else falls through
# to a live subprocess), and TAG-derived data (version labels) is never cached
# here — tags move independently of the commits they point at. Failures
# (unreadable ref/object) are never cached: each inner cached function raises
# ``GitError`` on failure and ``functools.lru_cache`` does not memoise a call
# that raises; the public wrappers catch and keep the old failure semantics.
# Keys include ``str(cwd)`` so repos served by one process never share entries.
# ---------------------------------------------------------------------------

_FULL_SHA_RE = re.compile(r"^[0-9a-f]{40}$")


def _is_full_sha(value: str) -> bool:
    """Whether *value* is a full 40-hex commit SHA (the cacheable key shape)."""
    return bool(_FULL_SHA_RE.match(value))


@lru_cache(maxsize=1024)
def _merge_base_cached(a: str, b: str, cwd_key: str) -> str:
    """Cached inner — raises on any failure (incl. no common ancestor) so
    lru_cache never stores it; only a real base SHA is memoised."""
    ok, base = _run_git_ok("merge-base", a, b, cwd=Path(cwd_key) if cwd_key else None)
    if not ok or not base.strip():
        raise GitError(f"merge-base failed for {a} {b}")
    return base.strip()


def _merge_base(a: str, b: str, cwd: Path | None = None) -> str | None:
    if _is_full_sha(a) and _is_full_sha(b):
        try:
            return _merge_base_cached(a, b, str(cwd) if cwd else "")
        except GitError:
            return None
    ok, base = _run_git_ok("merge-base", a, b, cwd=cwd)
    return base.strip() if ok and base.strip() else None


@lru_cache(maxsize=4096)
def _is_ancestor_cached(ancestor: str, descendant: str, cwd_key: str) -> bool:
    """Cached inner — exit 0/1 are the two valid (immutable) answers; any other
    exit is an unreadable object and raises, so it is never memoised."""
    code, _ = _run_git_rc(
        "merge-base",
        "--is-ancestor",
        ancestor,
        descendant,
        cwd=Path(cwd_key) if cwd_key else None,
    )
    if code == 0:
        return True
    if code == 1:
        return False
    raise GitError(f"merge-base --is-ancestor failed for {ancestor} {descendant}")


def _is_ancestor(ancestor: str, descendant: str, cwd: Path | None = None) -> bool:
    if _is_full_sha(ancestor) and _is_full_sha(descendant):
        try:
            return _is_ancestor_cached(ancestor, descendant, str(cwd) if cwd else "")
        except GitError:
            return False
    ok, _ = _run_git_ok("merge-base", "--is-ancestor", ancestor, descendant, cwd=cwd)
    return ok


@lru_cache(maxsize=64)
def _first_parent_spine_cached(tip_sha: str, cwd_key: str) -> tuple[str, ...]:
    """Cached inner — the full first-parent chain below an immutable tip SHA."""
    ok, raw = _run_git_ok(
        "rev-list",
        "--first-parent",
        tip_sha,
        "--",
        cwd=Path(cwd_key) if cwd_key else None,
    )
    if not ok or not raw.strip():
        raise GitError(f"rev-list --first-parent failed for {tip_sha}")
    return tuple(raw.split())


def _first_parent_spine(tip: str, cwd: Path | None = None) -> list[str] | None:
    """Full first-parent chain of *tip*, newest first; ``None`` when unreadable.

    Cached per (tip SHA, cwd) when *tip* is a full SHA — the spine below a
    commit is content-addressed, so a branch whose tip hasn't moved costs no
    subprocess on re-read, and any tip move (fast-forward or rewrite) is a new
    key and therefore immediately fresh."""
    if _is_full_sha(tip):
        try:
            return list(_first_parent_spine_cached(tip, str(cwd) if cwd else ""))
        except GitError:
            return None
    ok, raw = _run_git_ok("rev-list", "--first-parent", tip, "--", cwd=cwd)
    return raw.split() if ok and raw.strip() else None


def _clear_content_caches() -> None:
    """Drop every content-addressed cache (test isolation + repo-reset hygiene)."""
    _merge_base_cached.cache_clear()
    _is_ancestor_cached.cache_clear()
    _first_parent_spine_cached.cache_clear()
    _commit_parents_cached.cache_clear()
    _graph_log_cached.cache_clear()
    _tree_of_cached.cache_clear()


# Cross-domain shared primitives.
def _ledger_or_branch_sha(branch: str, cwd: Path | None = None) -> str | None:
    """Short SHA of the branch's ledger tip, or the branch tip pre-spawn."""
    ledger = ledger_name(branch)
    tip = _rev_parse(ledger, cwd=cwd) or _rev_parse(branch, cwd=cwd)
    return tip[:8] if tip else None


@lru_cache(maxsize=1024)
def _commit_parents_cached(sha: str, cwd_key: str) -> tuple[str, ...]:
    """Cached inner — a commit's parent list is content-addressed; an empty
    tuple (root commit) is a valid cached answer, an unreadable object raises
    and is never memoised."""
    ok, raw = _run_git_ok("show", "-s", "--format=%P", sha, cwd=Path(cwd_key) if cwd_key else None)
    if not ok:
        raise GitError(f"git show failed for {sha}")
    return tuple(raw.split())


def _commit_parents(sha: str, cwd: Path | None = None) -> list[str]:
    """All parent SHAs of one commit (``%P``), ``[]`` when unreadable."""
    if _is_full_sha(sha):
        try:
            return list(_commit_parents_cached(sha, str(cwd) if cwd else ""))
        except GitError:
            return []
    ok, raw = _run_git_ok("show", "-s", "--format=%P", sha, cwd=cwd)
    return raw.split() if ok else []


_GraphLogRow = tuple[str, str, tuple[str, ...], str, str]


def _graph_log_rows(
    tip: str, limit: int | None, cwd: Path | None = None
) -> tuple[_GraphLogRow, ...]:
    """Read and parse a NUL-delimited, windowed first-parent log."""
    args = ["log", "--first-parent"]
    if limit is not None:
        args.append(f"--max-count={limit}")
    args.extend(["--format=%H%x00%h%x00%P%x00%aI%x00%s%x00", tip, "--"])
    raw = _run_git(*args, cwd=cwd)
    rows: list[_GraphLogRow] = []
    fields = raw.split("\0")
    for index in range(0, len(fields) - 1, 5):
        parts = fields[index : index + 5]
        if len(parts) != 5:
            break
        sha, short_sha, parents_raw, timestamp, message = parts
        rows.append((sha.lstrip("\n"), short_sha, tuple(parents_raw.split()), timestamp, message))
    return tuple(rows)


@lru_cache(maxsize=256)
def _graph_log_cached(tip_sha: str, limit: int | None, cwd_key: str) -> tuple[_GraphLogRow, ...]:
    """Cache parsed graph rows for an immutable commit tip."""
    return _graph_log_rows(tip_sha, limit, cwd=Path(cwd_key) if cwd_key else None)


def _git_dir(cwd: Path | None = None) -> Path:
    """Return the repository Git directory, including linked-worktree paths."""
    raw = _run_git("rev-parse", "--git-dir", cwd=cwd)
    path = Path(raw)
    return path if path.is_absolute() else (cwd or current_project().root) / path


def _assert_no_git_op_in_progress(cwd: Path | None = None) -> None:
    """Row H (§3.9): refuse haute git ops while a merge/rebase/cherry-pick is
    mid-flight — the user must finish or abort it outside haute first."""
    git_dir = _git_dir(cwd)
    in_progress = (
        (git_dir / "MERGE_HEAD").exists()
        or (git_dir / "CHERRY_PICK_HEAD").exists()
        or (git_dir / "REVERT_HEAD").exists()
        or (git_dir / "rebase-merge").is_dir()
        or (git_dir / "rebase-apply").is_dir()
    )
    if in_progress:
        raise GitDomainError(
            "A git operation is in progress; finish or abort it outside Haute first."
        )


def _wipe_volatile_artefacts(repo_root: Path) -> None:
    """Best-effort wipe of reconstructable on-disk volatile state (S12)."""
    for name in _VOLATILE_ARTEFACTS:
        target = repo_root / name
        if not target.exists():
            continue
        try:
            if target.is_dir() and not target.is_symlink():
                shutil.rmtree(target, ignore_errors=True)
            else:
                target.unlink(missing_ok=True)
        except OSError as exc:  # pragma: no cover - defensive; rmtree swallows most
            logger.warning("volatile_wipe_failed", path=name, error=str(exc))


# git's messages for a file Windows would not let it replace ("unlink old") or
# remove ("unlink"); LC_ALL=C keeps them fixed.
_UNLINK_FAILED = re.compile(r"unable to unlink (?:old )?'(.+?)'")


def _tracked_changes(cwd: Path | None = None, *, with_sources: bool = False) -> set[str]:
    """Tracked paths whose index or working content differs from HEAD; *with_sources* adds
    a staged rename's or copy's source, whose removal is part of the change."""
    # Read raw: each entry's two status letters may begin with a space, which a
    # stripped output would lose along with the path's first character.
    result = subprocess.run(
        _git_argv(("status", "--porcelain", "-z", "--untracked-files=no")),
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=cwd or current_project().root,
        env=_git_env(),
    )
    if result.returncode != 0:
        args = ("status", "--porcelain", "-z", "--untracked-files=no")
        raise _refused(["git", *args], result.stderr.strip(), args, cwd)
    tokens = result.stdout.split("\0")
    paths: set[str] = set()
    i = 0
    while i < len(tokens):
        entry = tokens[i]
        i += 1
        if len(entry) < 4:
            continue
        paths.add(entry[3:])
        if entry[0] in "RC" or entry[1] in "RC":
            # A rename's or copy's source path follows.
            if with_sources and i < len(tokens) and tokens[i]:
                paths.add(tokens[i])
            i += 1
    return paths


#: How many of the files in an operation's way its refusal names in its message; the
#: refusal carries every one of them.
_UNRECORDED_NAMED = 5


class GitUnrecordedFilesError(GitDomainError):
    """An operation that would replace the project's files refused because some are on disk
    as version history does not have them: tracked files changed outside Haute (a CSV saved
    in Excel), and files git does not track where the destination has one. It carries
    *files*, every one of them, so the editor can offer to record them as a save or put them
    back (``settle_unrecorded``) and then ask for the operation again; HTTP 409."""

    def __init__(self, words: str, files: list[str], token: str) -> None:
        self.files = files
        # What the files are now (_unrecorded_token): the choice made of them is answered
        # against it, so one made after they changed again touches none of them.
        self.token = token
        named = ", ".join(files[:_UNRECORDED_NAMED])
        if len(files) > _UNRECORDED_NAMED:
            named += f" and {len(files) - _UNRECORDED_NAMED} more"
        one = len(files) == 1
        them, have = ("it", "has") if one else ("them", "have")
        super().__init__(
            f"{named} {have} changed on disk outside Haute since the last save. Before "
            f"{words}, record {them} as a save on this branch, or put {them} back as version "
            f"history has {them}."
        )


def _assert_way_clear(
    words: str, destination: str, cwd: Path | None = None, *, leaving: bool
) -> None:
    """Refuse, naming them, the files an operation about to check out *destination* would
    carry off or replace: every tracked file that differs from HEAD, and every file on disk
    that git does not track where *destination* has one and HEAD has none, which git's own
    checkout refuses as "would be overwritten".

    The one rule for a switch, opening a new branch, Catch up, Spin off a copy, and archiving
    or deleting the branch the project is on (*words* says which: "switching to 'other'").
    An operation *leaving* the branch the files were changed on (a switch, opening a new
    branch, an archive or delete of the current one) is always checked, since the files
    would go with the analyst to another line or to none; one that stays on it is checked
    only when its checkout changes HEAD's commit, the case where files are replaced."""
    head = _rev_parse("HEAD", cwd=cwd)
    if head is None or (head == destination and not leaving):
        return
    root = cwd or current_project().root
    added = _run_git(
        "diff", "--name-only", "--no-renames", "--diff-filter=A", "-z", head, destination, cwd=cwd
    )
    in_the_way = [
        path
        for path in added.split("\0")
        if path and ((root / path).exists() or (root / path).is_symlink())
    ]
    files = sorted(_tracked_changes(cwd, with_sources=True) | set(in_the_way))
    if files:
        raise GitUnrecordedFilesError(words, files, _unrecorded_token(files, cwd))


def _unrecorded_token(files: list[str], cwd: Path | None = None) -> str:
    """What *files* are now, as a digest: the branch the checkout is on, and for each file
    its content on disk and at HEAD (the blob git would record, or none). A question asked
    of them is answered against it (``settle_unrecorded``): once another tab has recorded
    them, switched branch or edited them again, the answer touches nothing."""
    root = cwd or current_project().root
    _attached, branch = _run_git_ok("symbolic-ref", "-q", "HEAD", cwd=cwd)
    on_disk = [path for path in files if (root / path).is_file()]
    hashed = _run_git("hash-object", "--", *on_disk, cwd=cwd).split() if on_disk else []
    disk = dict(zip(on_disk, hashed, strict=True))
    listed = _run_git(
        "ls-tree", "-z", "HEAD", "--", *(f":(literal){path}" for path in files), cwd=cwd
    )
    at_head = {}
    for entry in filter(None, listed.split("\0")):
        meta, _, name = entry.partition("\t")
        at_head[name] = meta.split()[2]
    digest = hashlib.sha256(branch.encode())
    for path in sorted(files):
        digest.update(f"\0{path}\0{disk.get(path, '-')}\0{at_head.get(path, '-')}".encode())
    return digest.hexdigest()


def _held_files(stderr: str) -> list[str]:
    """The files git said it could not replace, in the order it said so."""
    return list(dict.fromkeys(_UNLINK_FAILED.findall(stderr)))


def _run_git_capture(
    *args: str, cwd: Path | None = None, input_text: str | None = None
) -> tuple[int, str]:
    """Run a git command and return (returncode, stderr), git's own failure included.

    *input_text* reaches stdin as UTF-8 bytes, so a NUL-separated pathspec list keeps its
    separators on Windows."""
    result = subprocess.run(
        _git_argv(args),
        capture_output=True,
        cwd=cwd or current_project().root,
        env=_git_env(),
        input=input_text.encode("utf-8") if input_text is not None else None,
    )
    return result.returncode, result.stderr.decode("utf-8", errors="replace").strip()


def _rewrite_tree(*args: str, cwd: Path | None = None) -> None:
    """Run a git command that rewrites the working tree (a checkout, a fast-forward
    merge), failing loud on a file it could not write.

    On Windows git cannot replace or remove a file another program holds open. A
    checkout still exits 0, leaving that file at the old version under the new HEAD;
    a fast-forward exits 1 with the other files already written, or 0 with a file
    the remote deleted left behind, untracked. So the files git names as not
    replaced or removed, and any tracked file that became changed, are out of step
    with HEAD: the stderr catches a file that was already changed before a forced
    checkout, or left untracked, which the status comparison cannot. Then
    ``GitFilesInUseError`` names the files. Nothing is put back here: the command
    is a step of a recorded operation, which puts everything back from its record."""
    _assert_no_git_op_in_progress(cwd)
    before = _tracked_changes(cwd)
    code, stderr = _run_git_capture(*args, cwd=cwd)
    reported = _held_files(stderr)
    out_of_step = sorted((_tracked_changes(cwd) - before) | set(reported))
    if out_of_step:
        logger.warning("git_tree_out_of_step", cmd=["git", *args], files=out_of_step, stderr=stderr)
        raise GitFilesInUseError(reported or out_of_step)
    if code != 0:
        raise _refused(["git", *args], stderr, args, cwd)


def _remote_names(cwd: Path | None = None) -> list[str]:
    """Names of the configured remotes (empty when fully offline)."""
    ok, out = _run_git_ok("remote", cwd=cwd)
    return out.splitlines() if ok and out.strip() else []


def _leg_state(branch: str, remote: str, cwd: Path | None = None) -> GitRemoteLeg:
    """Divergence of one local *branch* vs ``<remote>/<branch>`` from the
    locally-known remote-tracking ref only — no fetch (a deliberate Push, Catch up or
    Spin off freshens it). Distinguishes (F2) "untracked" (never pushed to this
    remote, or the branch doesn't exist locally yet — e.g. a ledger not spawned)
    from "unknown" (the count couldn't be read) from the measured states, so the
    UI never renders "can't tell" as "in sync"."""
    return _leg_between(
        _rev_parse(branch, cwd=cwd), _rev_parse(f"refs/remotes/{remote}/{branch}", cwd=cwd), cwd
    )


def _leg_between(local: str | None, remote: str | None, cwd: Path | None = None) -> GitRemoteLeg:
    """Divergence of commit *local* against commit *remote*, a leg's two tips as an action
    read them (from the refs, or from a tracking snapshot); "untracked" when either is
    missing. Each side counts its first-parent commits the other's tip does not reach: the
    milestones on a working branch, the saves on a ledger, never the default's commits a
    bring-in milestone brought in."""
    if local is None or remote is None:
        return GitRemoteLeg(status="untracked")
    ok, out = _run_git_ok(
        "rev-list", "--left-right", "--count", "--first-parent", f"{remote}...{local}", cwd=cwd
    )
    parts = out.split()
    if not ok or len(parts) != 2:
        return GitRemoteLeg(status="unknown")
    try:
        behind, ahead = int(parts[0]), int(parts[1])  # left=remote-only, right=local-only
    except ValueError:
        return GitRemoteLeg(status="unknown")
    if ahead and behind:
        return GitRemoteLeg(status="diverged", ahead=ahead, behind=behind)
    if ahead:
        return GitRemoteLeg(status="ahead", ahead=ahead, behind=behind)
    if behind:
        return GitRemoteLeg(status="behind", ahead=ahead, behind=behind)
    return GitRemoteLeg(status="synced", ahead=ahead, behind=behind)


def _read_tracking(
    remote: str, branches: Sequence[str], cwd: Path | None = None
) -> dict[str, str | None]:
    """The tips of ``refs/remotes/<remote>/<branch>`` for each of *branches*, one
    ``for-each-ref`` call, None for one the remote does not have. The caller holds
    ``fetch_lock()`` (``tracking_snapshot``), or reads a namespace only it fetches into."""
    _validate_ref_name(remote)
    for branch in branches:
        _validate_ref_name(branch)
    prefix = f"refs/remotes/{remote}/"
    raw = _run_git(
        "for-each-ref",
        "--format=%(refname) %(objectname)",
        *(f"{prefix}{branch}" for branch in branches),
        cwd=cwd,
    )
    found: dict[str, str] = {}
    for line in raw.splitlines():
        name, _, sha = line.partition(" ")
        found[name.removeprefix(prefix)] = sha
    return {branch: found.get(branch) for branch in branches}


def tracking_snapshot(
    remote: str, branches: Sequence[str], cwd: Path | None = None
) -> dict[str, str | None]:
    """``_read_tracking`` under the fetch lock: the tips one picture of *remote* holds,
    never half of a fetch. Taken before the repository lock."""
    with fetch_lock():
        return _read_tracking(remote, branches, cwd)


def divergence_state(working: str, cwd: Path | None = None) -> GitRemoteLeg | None:
    """The working branch's divergence vs the canonical remote, from LOCAL refs
    only — no fetch (U4). This is the single predicate the save&commit fork-gate
    and the passive badge share, so a milestone can never be blocked by a state
    the badge doesn't also show. Returns ``None`` when no canonical remote
    resolves (nothing to diverge from — the gate then degrades open)."""
    remote = _canonical_remote(cwd)
    if remote is None:
        return None
    return _leg_state(working, remote, cwd=cwd)
