"""The package lock CI made for a project whose computers bar uv, and Push's take-in of it
(specs/git-integration, The package lock CI made; specs/pipeline-config, ``[ci]
requirements_lock``).

Only uv writes ``uv.lock``, and in such a project the one place uv runs is CI. So CI makes
``uv.lock`` and ``requirements.lock.txt`` and keeps them with the run, with the key of the
committed files they were made for (``haute ci lock``, ``haute._package_lock``), and the
editor's Push reads them from the CI run of the analyst's own commit
(``haute._ci_lock_run``) and brings them in (:func:`prepare_ci_lock`, then
:func:`take_in_ci_lock`). The lock is not committed to the branch by CI: the editor is the
one writer of a working branch and its save history, and GitHub starts no checks for a commit
a pipeline pushes with its own token. Nothing in CI installs from a kept lock: a deploy
installs the lock its commit holds. No git object is read for the lock: its bytes come from
the artifact, checked whole before either is written (second branch review P04-3).
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from haute import _git_remote
from haute._git_core import (
    GitError,
    _assert_git_repo,
    _assert_no_git_op_in_progress,
    _fetch_refs,
    _get_current_branch,
    _is_ancestor,
    _remote_names,
    _rev_parse,
    _run_git,
    _run_git_ok,
    _serialized_mutation,
    fetch_lock,
    ledger_name,
    logger,
)
from haute._git_setup import resolve_ledger
from haute._git_state import read_operation, read_working_branch
from haute._git_transactions import merge_to_working, save_project_files
from haute._project_settings import ProjectSettingsError, read_project_settings
from haute._scaffold_files import REQUIREMENTS_LOCK_FILE
from haute.errors import ConfigError
from haute.schemas import GitPackageLock

__all__ = [
    "KEY_FILES",
    "LOCK_FILES",
    "LOCK_MESSAGE",
    "OTHER_FILES",
    "CiLock",
    "disk_blobs",
    "head_blobs",
    "key_blobs",
    "lock_key",
    "prepare_ci_lock",
    "start_ci_lock_run",
    "take_in_ci_lock",
]

#: The two files CI makes.
LOCK_FILES: tuple[str, ...] = ("uv.lock", REQUIREMENTS_LOCK_FILE)
#: The files a lock is made for, which its key names: what it is locked from, and the two
#: files it replaces.
KEY_FILES: tuple[str, ...] = ("pyproject.toml", *LOCK_FILES)
#: The milestone a Push makes of a lock it brings in with nothing else waiting.
LOCK_MESSAGE = "Lock the project's packages"
_SAVE_MESSAGE = "Brought in the package lock CI made"
#: What Push says of a lock CI made for other files than the project's.
OTHER_FILES = (
    "The package lock CI made is for other files than the project's: pyproject.toml or a lock "
    "file changed since the push CI locked. Commit and Push them, and once CI's Package lock "
    "run has finished, Push again."
)


def lock_key(blobs: Sequence[str | None]) -> str:
    """The key of a lock made for the blob ids of :data:`KEY_FILES`, in order, each ``None``
    for a file that is absent."""
    named = zip(KEY_FILES, blobs, strict=True)
    text = "\n".join(f"{name} {blob or 'none'}" for name, blob in named)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _blob_at(ref: str, path: str, cwd: Path) -> str | None:
    """The blob *ref* holds at *path*, git's spelling: from the tree's root, or from *cwd*'s
    folder when it starts ``./``."""
    ok, sha = _run_git_ok("rev-parse", "--verify", "--quiet", f"{ref}:{path}", cwd=cwd)
    return sha.strip() if ok and sha.strip() else None


def key_blobs(ref: str, project_root: Path) -> tuple[str | None, ...]:
    """The blob id *ref* holds for each of :data:`KEY_FILES`, ``None`` for one it lacks,
    each read from the project's folder as :func:`disk_blobs` reads it, so a project in a
    folder of its repository is keyed by its own files."""
    return tuple(_blob_at(ref, f"./{name}", project_root) for name in KEY_FILES)


def head_blobs(project_root: Path) -> tuple[str | None, ...]:
    """:func:`key_blobs` of ``HEAD``: the files the commit checked out holds."""
    return key_blobs("HEAD", project_root)


def disk_blobs(project_root: Path) -> tuple[str | None, ...]:
    """The blob id each of :data:`KEY_FILES` on disk would be recorded as (``git
    hash-object``, so the project's line-ending rules apply), ``None`` for one absent."""
    return tuple(
        _run_git("hash-object", "--", name, cwd=project_root).strip()
        if (project_root / name).is_file()
        else None
        for name in KEY_FILES
    )


def _blobs_of(files: Mapping[str, bytes], cwd: Path) -> tuple[str, ...]:
    """The blob id each of :data:`LOCK_FILES` in *files* would be recorded as at its path,
    as :func:`disk_blobs` reads the files on disk."""
    return tuple(
        _run_git("hash-object", "--stdin", f"--path={name}", cwd=cwd, input_text=files[name])
        for name in LOCK_FILES
    )


def _lock_provider(project_root: Path) -> str | None:
    """The ``[ci] provider`` whose runs keep the project's lock for Push to read
    (``CI_LOCK_PROVIDERS``), when ``[ci] requirements_lock`` is on, ``[ci]`` read as every
    reader of it reads it (``CIConfig``: a provider left out is GitHub, whose files the offer
    and ``haute ci update`` then write). ``None`` with the setting off, a provider with no CI
    lock, and settings that cannot be read."""
    from haute._scaffold import CI_LOCK_PROVIDERS
    from haute.deploy._config import CIConfig

    try:
        settings = read_project_settings(project_root)
        if settings is None:
            return None
        ci = CIConfig.from_settings(settings)
    except (OSError, ProjectSettingsError, ConfigError, ValueError):
        return None
    return ci.provider if ci.requirements_lock and ci.provider in CI_LOCK_PROVIDERS else None


@dataclass(frozen=True)
class CiLock:
    """The lock a CI run kept, read for *working* while *remote* held it at *tip*: the
    *commit* the run was of, which the branch holds, the *key* of the files it was made for,
    the two lock files' bytes by name, and the *run* it was read from, named for the log."""

    remote: str
    working: str
    tip: str
    commit: str
    key: str
    files: Mapping[str, bytes]
    run: str


def prepare_ci_lock(remote: str, project_root: Path, cwd: Path | None = None) -> CiLock | None:
    """The editor's prepare half, before the repository lock: the lock the newest Package lock
    run of a commit the working branch holds kept, read whole, or ``None`` when there is
    nothing to take. ``None`` when the setting is off or the project's CI keeps no lock Push
    reads (``CI_LOCK_PROVIDERS``), the project has no working branch or ``pyproject.toml``,
    *remote* is no remote of the project's (git would fetch from a folder or an address given
    as one), the remote holds no working branch or its tip is not in the clone's working
    branch's history (a branch never pushed has had no run; one holding a commit the clone
    lacks is refused anyway), no such run kept a lock, or the lock is what the files on disk
    hold already.

    Raises ``CiLockNotTakenError`` (``haute._ci_lock_run``) when the run's lock could not
    be read, and :data:`OTHER_FILES` when its key is not the key of the files on disk; and
    the fetch's own failure (:class:`~haute._git_core.GitRemoteUnavailableError`) when the
    remote could not be fetched, which Push says rather than read as nothing to take."""
    from haute import _azure_lock_run, _ci_lock_run
    from haute._ci_lock_run import CiLockNotTakenError

    where = cwd or project_root
    working = read_working_branch(project_root)
    provider = _lock_provider(project_root)
    if provider is None or working is None:
        return None
    if remote not in _remote_names(where):
        return None
    blobs = disk_blobs(where)
    if blobs[0] is None:
        return None
    url = _git_remote.remote_url(remote, cwd=where)
    if url is None:
        return None
    # The branch's copy on the remote as it is now, which the take-in holds the branch to. A
    # fetch that fails is said, never read as nothing to take (second branch review X4-5).
    with fetch_lock():
        failure = _fetch_refs(remote, cwd=where)
    if failure is not None:
        raise failure
    tip = _rev_parse(f"refs/remotes/{remote}/{working}", cwd=where)
    if tip is None or not _is_ancestor(tip, f"refs/heads/{working}", cwd=where):
        return None
    # Each provider's runs are read its own way, and held to the same lock.
    reader = _azure_lock_run if provider == "azure-devops" else _ci_lock_run
    kept = reader.run_lock(url, working, project_root)
    if kept is None:
        return None
    if _blobs_of(kept.files, where) == blobs[1:]:
        return None
    if kept.key != lock_key(blobs):
        raise CiLockNotTakenError(OTHER_FILES)
    return CiLock(
        remote=remote,
        working=working,
        tip=tip,
        commit=kept.commit,
        key=kept.key,
        files=dict(kept.files),
        run=kept.run,
    )


def start_ci_lock_run(
    remote: str, project_root: Path, working: str, tip: str, cwd: Path | None = None
) -> GitPackageLock | None:
    """Once a Push has landed *tip* on *remote* as *working*: on Azure DevOps, where no push
    starts a run for a working branch, start CI's Package lock run of that commit where the
    branch needs one, and say what is awaited
    (``haute._azure_lock_run.lock_run_after_push``). *working* and *tip* are the Push's own
    (``GitPushResponse``), never read again here: the repository lock is released by now,
    and another tab may have switched branch or committed. ``None`` with nothing to say:
    the setting off, another provider (GitHub starts its own run at the push), a remote
    that is not the project's. The setting is the folder's, as every reader of it reads it:
    a folder since moved to a branch with it off starts nothing, and the next Push of the
    branch does. Never a raise for a run that could not be started, which is ``not-taken``
    with why."""
    if _lock_provider(project_root) != "azure-devops":
        return None
    if remote not in _remote_names(cwd or project_root):
        return None
    from haute import _azure_lock_run

    return _azure_lock_run.lock_run_after_push(remote, project_root, working, tip)


@_serialized_mutation
def take_in_ci_lock(
    lock: CiLock, project_root: Path, cwd: Path | None = None
) -> GitPackageLock | None:
    """The editor's apply half, under the repository lock: *lock* saved and written as the
    ``take-in-lock`` recorded operation (:func:`~haute._git_transactions.save_project_files`),
    both files or neither, which raises
    :class:`~haute._artifact_paths.ProjectWriteRefusedError` for one that is a link or leads
    out of the project. The save changes the two files alone: a project file in no save yet,
    or a lock file changed by hand, is recorded first as a save of its own. The lock is then
    committed on its own as :data:`LOCK_MESSAGE` when the save's parent is in the working
    branch's history, the save history holding nothing beyond it; otherwise it waits as a
    save for the analyst's Commit, and so does a lock whose milestone is refused once the
    save stands.

    ``None``, with nothing changed, when *lock* is no longer what it was read for (a tab or a
    terminal moved the project while the run was read): the working branch is another, the
    remote's copy of it, as the prepare half fetched it, is no longer the tip the lock was
    read with or in the working branch's history, the run's commit is no longer in the
    working branch's history, or the files on disk are no longer the ones the lock was made
    for. So when the checkout is on neither the working branch nor its save history (a
    terminal moved it), and when the remote's copy of the working branch or its save history
    holds a commit this one lacks: that push is refused anyway, and a milestone made first
    would leave Catch up refusing too."""
    where = cwd or project_root
    _assert_git_repo(where)
    _assert_no_git_op_in_progress(where)
    working = read_working_branch(project_root)
    if working is None or working != lock.working:
        return None
    if _rev_parse(f"refs/remotes/{lock.remote}/{working}", cwd=where) != lock.tip:
        return None
    if not _is_ancestor(lock.commit, f"refs/heads/{working}", cwd=where):
        return None
    # A checkout a terminal moved to another branch is not the editor's to write: the save
    # would refuse it, after the files were written.
    if _get_current_branch(where) not in (working, ledger_name(working)):
        return None
    for branch in (working, ledger_name(working)):
        theirs = _rev_parse(f"refs/remotes/{lock.remote}/{branch}", cwd=where)
        ours = _rev_parse(f"refs/heads/{branch}", cwd=where)
        if theirs is not None and (ours is None or not _is_ancestor(theirs, ours, cwd=where)):
            return None
    # The save history checked out first, as the save would: the files the key is held to
    # are then the ones the lock is saved beside, which pending saves may have changed.
    resolve_ledger(working, cwd=where)
    if lock_key(disk_blobs(where)) != lock.key:
        return None
    # Both files or neither, under the project's path rules, as one recorded operation: a
    # link is never written through, a pair never half new, and a stop part-way is Retry's.
    saved = save_project_files(
        {name: lock.files[name] for name in LOCK_FILES},
        (),
        working,
        operation="take-in-lock",
        message=_SAVE_MESSAGE,
        cwd=where,
    )
    if saved is None:
        return None
    logger.info("package_lock_taken", remote=lock.remote, run=lock.run, key=lock.key)
    # A milestone named for the lock holds the lock alone: anything the save history held
    # beyond the working branch (a save of the project's files as they were among them)
    # waits for the analyst's Commit.
    working_tip = _rev_parse(working, cwd=where)
    parent = _rev_parse(f"{saved}^", cwd=where)
    if working_tip is None or parent is None or not _is_ancestor(parent, working_tip, cwd=where):
        return GitPackageLock(state="saved", reason=None)
    try:
        merge_to_working(working, LOCK_MESSAGE, cwd=where)
    except GitError as exc:
        # A milestone stopped part-way is Retry's; one refused leaves the save standing.
        if read_operation(project_root) is not None:
            raise
        logger.warning("package_lock_milestone_refused", remote=lock.remote, error=str(exc))
        return GitPackageLock(state="saved", reason=None)
    return GitPackageLock(state="committed", reason=None)
