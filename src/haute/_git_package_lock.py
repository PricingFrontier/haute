"""The package lock CI publishes for a project whose computers bar uv (specs/git-integration,
The package lock CI made; specs/pipeline-config, ``[ci] requirements_lock``).

Only uv writes ``uv.lock``, and in such a project the one place uv runs is CI. So CI makes
``uv.lock`` and ``requirements.lock.txt`` and publishes them as a tag, ``haute-lock/<key>``,
the key naming the committed files they were made for (:func:`publish_lock`, which ``haute ci
lock`` calls), and the editor's Push brings them in (:func:`prepare_published_lock`, then
:func:`take_in_published_lock`). The lock is not committed to the branch by CI: the editor is
the one writer of a working branch and its save history, and GitHub and GitLab start no
checks for a commit a pipeline pushes with its own token. Nothing in CI installs from a
published lock: a deploy installs the lock its commit holds.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from haute._git_core import (
    _FETCH_TIMEOUT_SECONDS,
    SAFE_FETCH,
    _assert_git_repo,
    _assert_no_git_op_in_progress,
    _commit_tree,
    _fetch_refs,
    _get_current_branch,
    _is_ancestor,
    _remote_env,
    _remote_names,
    _rev_parse,
    _run_git,
    _run_git_ok,
    _run_git_process,
    _serialized_mutation,
    fetch_lock,
    ledger_name,
    logger,
)
from haute._git_setup import resolve_ledger
from haute._git_state import read_working_branch
from haute._git_transactions import merge_to_working, save_project_files
from haute._project_settings import ProjectSettingsError, read_project_settings
from haute._scaffold_files import REQUIREMENTS_LOCK_FILE
from haute.schemas import GitPackageLock

__all__ = [
    "KEY_FILES",
    "LOCK_FILES",
    "LOCK_MESSAGE",
    "PublishRefusedError",
    "PublishedLock",
    "disk_blobs",
    "head_blobs",
    "lock_key",
    "lock_tag",
    "prepare_published_lock",
    "publish_lock",
    "take_in_published_lock",
]

#: The two files CI makes.
LOCK_FILES: tuple[str, ...] = ("uv.lock", REQUIREMENTS_LOCK_FILE)
#: The files a lock is made for, which its key names: what it is locked from, and the two
#: files it replaces.
KEY_FILES: tuple[str, ...] = ("pyproject.toml", *LOCK_FILES)
#: The milestone a Push makes of a lock it brings in with nothing else waiting.
LOCK_MESSAGE = "Lock the project's packages"
_SAVE_MESSAGE = "Brought in the package lock CI made"
_TAG_PREFIX = "refs/tags/haute-lock/"
#: Where the editor fetches a published lock to, under ``refs/remotes/`` as every fetch of
#: the editor's is, and under no configured remote's name.
_TRACKING_PREFIX = "refs/remotes/haute-lock/"
#: Who the published commit is by: CI may have no git identity.
_IDENTITY = {
    "GIT_AUTHOR_NAME": "haute ci lock",
    "GIT_AUTHOR_EMAIL": "haute-ci-lock@noreply.invalid",
    "GIT_COMMITTER_NAME": "haute ci lock",
    "GIT_COMMITTER_EMAIL": "haute-ci-lock@noreply.invalid",
}


class PublishRefusedError(Exception):
    """The remote would not take, or could not be asked for, the tag: git's words."""


def lock_key(blobs: Sequence[str | None]) -> str:
    """The key a lock is published under: the blob ids of :data:`KEY_FILES`, in order, each
    ``None`` for a file that is absent."""
    named = zip(KEY_FILES, blobs, strict=True)
    text = "\n".join(f"{name} {blob or 'none'}" for name, blob in named)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def lock_tag(key: str) -> str:
    """The tag a lock with *key* is published as."""
    return f"{_TAG_PREFIX}{key}"


def _blob_at(ref: str, path: str, cwd: Path) -> str | None:
    """The blob *ref* holds at *path*, git's spelling: from the tree's root, or from *cwd*'s
    folder when it starts ``./``."""
    ok, sha = _run_git_ok("rev-parse", "--verify", "--quiet", f"{ref}:{path}", cwd=cwd)
    return sha.strip() if ok and sha.strip() else None


def head_blobs(project_root: Path) -> tuple[str | None, ...]:
    """The blob id ``HEAD`` holds for each of :data:`KEY_FILES`, ``None`` for one it lacks,
    each read from the project's folder as :func:`disk_blobs` reads it, so a project in a
    folder of its repository is keyed by its own files."""
    return tuple(_blob_at("HEAD", f"./{name}", project_root) for name in KEY_FILES)


def disk_blobs(project_root: Path) -> tuple[str | None, ...]:
    """The blob id each of :data:`KEY_FILES` on disk would be recorded as (``git
    hash-object``, so the project's line-ending rules apply), ``None`` for one absent."""
    return tuple(
        _run_git("hash-object", "--", name, cwd=project_root).strip()
        if (project_root / name).is_file()
        else None
        for name in KEY_FILES
    )


def _remote(*args: str, cwd: Path) -> tuple[int, str, str]:
    """A git command that reaches a remote: its exit code, output and what it said. One that
    does not finish in time, or cannot be started, is a failure in words, never a raise."""
    try:
        result = _run_git_process(
            *args, cwd=cwd, env=_remote_env(cwd), timeout=_FETCH_TIMEOUT_SECONDS
        )
    except (OSError, UnicodeError) as exc:  # a timeout is an OSError
        return 1, "", f"git did not finish reaching the remote: {exc}"
    return result.returncode, result.stdout, result.stderr.strip()


def publish_lock(project_root: Path, key: str) -> bool:
    """CI's half: the two files on disk as one parentless commit, pushed to ``origin`` as the
    tag for *key*. True when this call published it, False when ``origin`` had it already
    (another job or run locked the same files), which is left as it is. Raises
    :class:`PublishRefusedError` with git's words when ``origin`` cannot be read or refuses."""
    tag = lock_tag(key)

    def published() -> bool:
        code, out, said = _remote("ls-remote", "origin", tag, cwd=project_root)
        if code != 0:
            raise PublishRefusedError(said or "git could not read origin.")
        return bool(out.strip())

    if published():
        return False
    entries = sorted(
        f"100644 blob {_run_git('hash-object', '-w', '--', name, cwd=project_root).strip()}"
        f"\t{name}\n"
        for name in LOCK_FILES
    )
    tree = _run_git("mktree", cwd=project_root, input_text="".join(entries)).strip()
    commit = _commit_tree(
        tree, message=f"The package lock made for {key}", cwd=project_root, env=_IDENTITY
    ).strip()
    code, _, said = _remote("push", "origin", f"{commit}:{tag}", cwd=project_root)
    if code != 0:
        # Two jobs that locked the same files race to publish: the loser finds it there.
        if published():
            return False
        raise PublishRefusedError(said or "origin refused the tag.")
    return True


def _setting_on(project_root: Path) -> bool:
    """Whether the project's settings turn ``[ci] requirements_lock`` on; settings that
    cannot be read do not."""
    try:
        settings = read_project_settings(project_root)
    except (OSError, ProjectSettingsError):
        return False
    ci = None if settings is None else settings.table("ci")
    return ci is not None and ci.get("requirements_lock") is True


@dataclass(frozen=True)
class PublishedLock:
    """A lock *remote* published for the project's files as they were read: their *key*, and
    the blob ids of :data:`LOCK_FILES` it holds, fetched into the clone."""

    remote: str
    key: str
    blobs: tuple[str, ...]


def prepare_published_lock(
    remote: str, project_root: Path, cwd: Path | None = None
) -> PublishedLock | None:
    """The editor's prepare half, before the repository lock: the lock *remote* published for
    the project's files as they are on disk, fetched into the clone, or ``None`` when the
    setting is off, the project has no working branch or ``pyproject.toml``, *remote* is no
    remote of the project's (git would fetch from a folder or an address given as one),
    *remote* holds no lock for those files or cannot be read, or the lock it holds is what
    they are already."""
    where = cwd or project_root
    if not _setting_on(project_root) or read_working_branch(project_root) is None:
        return None
    if remote not in _remote_names(where):
        return None
    blobs = disk_blobs(where)
    if blobs[0] is None:
        return None
    key = lock_key(blobs)
    tracking = f"{_TRACKING_PREFIX}{remote}/{key}"
    with fetch_lock():
        code, _, said = _remote(
            "fetch", *SAFE_FETCH, remote, f"+{lock_tag(key)}:{tracking}", "--quiet", cwd=where
        )
    if code != 0:
        # No lock for these files, or the remote could not be read: the push says which.
        logger.debug("package_lock_not_fetched", remote=remote, stderr=said)
        return None
    tip = _rev_parse(tracking, cwd=where)
    if tip is None:
        return None
    held = tuple(_blob_at(tip, name, where) for name in LOCK_FILES)
    if any(blob is None for blob in held) or held == blobs[1:]:
        return None
    # The branch's copy on the remote as it is now, which the take-in holds the branch to: a
    # copy that moved on (another computer pushed, perhaps this very lock) refuses the push.
    with fetch_lock():
        if _fetch_refs(remote, cwd=where) is not None:
            return None
    return PublishedLock(remote=remote, key=key, blobs=tuple(str(blob) for blob in held))


@_serialized_mutation
def take_in_published_lock(
    published: PublishedLock, project_root: Path, cwd: Path | None = None
) -> GitPackageLock | None:
    """The editor's apply half, under the repository lock: *published* written and recorded
    as a save, committed on its own as :data:`LOCK_MESSAGE` when the save history held
    nothing beyond it and the save holds the two files alone (a new project file it takes
    too waits for the analyst's Commit). The two files are written both or neither and saved,
    put back with what the save staged when it fails before its commit lands
    (:func:`~haute._git_transactions.save_project_files`), which raises
    :class:`~haute._artifact_paths.ProjectWriteRefusedError` for one that is a link or
    leads out of the project. ``None``, with nothing changed, when the files on disk are no longer
    the ones it was made for, when the checkout is on neither the working branch nor its save
    history (a terminal moved it), or when the remote's copy of the working branch or its save
    history, as the prepare half fetched it, holds a commit this one lacks: that push is
    refused anyway, and a milestone made first would leave Catch up refusing too."""
    where = cwd or project_root
    _assert_git_repo(where)
    _assert_no_git_op_in_progress(where)
    working = read_working_branch(project_root)
    if working is None:
        return None
    # A checkout a terminal moved to another branch is not the editor's to write: the save
    # would refuse it, after the files were written.
    if _get_current_branch(where) not in (working, ledger_name(working)):
        return None
    # The save history checked out first, as the save would: the files the key is held to
    # are then the ones the lock is saved beside, which pending saves may have changed.
    resolve_ledger(working, cwd=where)
    if lock_key(disk_blobs(where)) != published.key:
        return None
    for branch in (working, ledger_name(working)):
        theirs = _rev_parse(f"refs/remotes/{published.remote}/{branch}", cwd=where)
        ours = _rev_parse(branch, cwd=where)
        if theirs is not None and (ours is None or not _is_ancestor(theirs, ours, cwd=where)):
            return None
    working_tip = _rev_parse(working, cwd=where)
    ledger_tip = _rev_parse(ledger_name(working), cwd=where)
    waiting = (
        working_tip is None
        or ledger_tip is None
        or not _is_ancestor(ledger_tip, working_tip, cwd=where)
    )
    # Both files or neither, through the project's path rules, as the editor's other writes
    # of project files go: a link is never written through, and a pair never half new; and
    # put back when the save cannot record them, so the next Push takes them in again.
    saved = save_project_files(
        {
            name: _run_git_process("cat-file", "blob", blob, binary=True, cwd=where).stdout
            for name, blob in zip(LOCK_FILES, published.blobs, strict=True)
        },
        (),
        working,
        message=_SAVE_MESSAGE,
        cwd=where,
    )
    if saved is None:
        return None
    logger.info("package_lock_taken", remote=published.remote, key=published.key)
    # The save takes every new project file too, as every save does: a milestone named for
    # the lock is made only of a save that holds the lock alone.
    if waiting or not _changes_only(saved, LOCK_FILES, where):
        return GitPackageLock(state="saved")
    merge_to_working(working, LOCK_MESSAGE, cwd=where)
    return GitPackageLock(state="committed")


def _changes_only(commit: str, names: Sequence[str], cwd: Path) -> bool:
    """Whether *commit* changes *names*, files of *cwd*'s folder, and nothing else."""
    prefix = _run_git("rev-parse", "--show-prefix", cwd=cwd).strip()
    # A save always has a parent: the save before it, or the working branch it starts from.
    changed = _run_git("diff", "--name-only", "-z", f"{commit}^", commit, cwd=cwd)
    return {path for path in changed.split("\0") if path} <= {f"{prefix}{name}" for name in names}
