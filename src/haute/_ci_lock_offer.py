"""The editor's offer to have CI make the package lock (specs/git-integration, Having CI make
the lock; ``[ci] requirements_lock``, specs/pipeline-config).

A project started where uv is installed and worked on from computers where it is not has the
setting off, and such a computer has no ``requirements.lock.txt`` to install from. Ralph
(2026-12-12) chose the editor offering it there over the setting on for every project, since
there should be no file made by hand and no terminal command. Turning it on does what a
maintainer would do with uv and a terminal, and nothing else: the setting; the CI files
``haute ci update`` writes with it (``haute._ci_update``); and, when the project locks an
older Haute than the editor runs, the editor's version as the least ``pyproject.toml`` asks
for, since the CI files it writes run that Haute's commands (``haute ci lock``). That raise is
``ci_update``'s, the one ``haute ci update`` and ``haute init`` make too; the offer says its
refusals in the editor's words.

The files are worked out first, so a refusal writes nothing, and then saved and written as
one recorded operation (``_git_transactions.save_project_files``, ``ci-lock``), which records
each as it is first, so a change not yet in version history survives the rewrite.
"""

from __future__ import annotations

import shutil
import threading
from dataclasses import dataclass
from pathlib import Path

import haute
from haute._artifact_paths import ProjectWriteRefusedError
from haute._git import get_identity, resolve_ledger
from haute._git_core import GitFilesInUseError
from haute._git_state import interruption_message, read_operation
from haute._io import read_user_text
from haute._logging import get_logger
from haute._project_settings import (
    ProjectSettingsError,
    read_project_settings,
    settings_text_with,
)
from haute._scaffold_files import lf_bytes
from haute.errors import ConfigError, DeployError

#: The save that records the files Have CI make it writes.
SAVE_MESSAGE = "Have CI make the package lock"

logger = get_logger(component="ci_lock_offer")
_lock = threading.Lock()
_declined: set[str] = set()


class CiLockError(Exception):
    """Have CI make it refused, with nothing written, or stopped part-way, leaving the clone
    interrupted for Retry: the message says which, and why."""


@dataclass(frozen=True)
class CiLockTurnedOn:
    """What Have CI make it recorded: *files*, each path written or removed, and
    *haute_requirement*, the requirement written to ``pyproject.toml`` when it was raised."""

    files: list[str]
    haute_requirement: str | None


def _key(project_root: Path) -> str:
    return str(project_root.resolve())


def decline(project_root: Path) -> None:
    """Not now: the project is not offered it again until the server stops."""
    with _lock:
        _declined.add(_key(project_root))


def clear() -> None:
    """Forget every Not now (the test suite's reset)."""
    with _lock:
        _declined.clear()


def offered(project_root: Path) -> bool:
    """Whether the editor offers to have CI make the package lock: a local session on a
    computer with no uv, a working branch chosen, settings that read with GitHub's or Azure
    DevOps' CI, whose runs keep a lock Push reads, and the setting off, no Not now since the
    server started, and no operation's record there: an interrupted clone is offered nothing
    until Retry, which may leave the setting on. Never raises."""
    from haute import _project_storage
    from haute._git_state import read_working_branch
    from haute._scaffold import CI_LOCK_PROVIDERS
    from haute.deploy._config import CIConfig

    # A hosted session's packages are its app's, and where uv is installed it locks.
    if _project_storage.state_volume_configured() or shutil.which("uv") is not None:
        return False
    with _lock:
        if _key(project_root) in _declined:
            return False
    try:
        if read_operation(project_root) is not None:
            return False
        settings = read_project_settings(project_root)
        if settings is None:
            return False
        # [ci] alone: the deploy settings, which may refuse a deploy, are not this question.
        ci = CIConfig.from_settings(settings)
        # GitHub's and Azure DevOps' runs keep a lock Push reads: GitLab has no CI lock.
        if ci.provider not in CI_LOCK_PROVIDERS or ci.requirements_lock:
            return False
        return read_working_branch(project_root) is not None
    except (OSError, ConfigError, ValueError):
        return False


@dataclass(frozen=True)
class _Plan:
    writes: dict[str, str]
    removes: list[str]
    haute_requirement: str | None


def _plan(project_root: Path) -> _Plan:
    """Every file Have CI make it writes or removes, worked out before any is written."""
    from haute._ci_update import (
        CiUpdateError,
        HauteRequirementError,
        ci_update,
        development_build,
        stale_ci_files,
    )
    from haute._scaffold import is_haute_ci_file
    from haute.deploy._config import DeployConfig

    try:
        settings_text = settings_text_with(project_root, "ci", "requirements_lock", True)
        settings = read_project_settings(project_root)
        if settings is None:
            raise CiLockError("The project has no haute.toml.")
        deploy_config = DeployConfig.from_settings(settings)
    except (OSError, ProjectSettingsError, ValueError, DeployError) as exc:
        # The CI files are written from the deploy settings, so one they refuse stops it.
        raise CiLockError(str(exc)) from exc
    if deploy_config.ci.provider == "none":
        raise CiLockError('[ci] provider in haute.toml is "none": there is no CI to make the lock.')
    running = haute.__version__
    # Whether or not the requirement needs raising, unlike `haute ci update`, which a
    # developer runs knowingly: the CI files a development build writes may run commands no
    # released Haute has, and the analyst offered this cannot tell.
    if development_build(running):
        raise CiLockError(
            f"This editor runs a development build of Haute ({running}), which no package "
            "index serves, so CI could not install it. Install a released Haute to turn "
            "this on."
        )
    try:
        update = ci_update(project_root, deploy_config, requirements_lock=True)
    except HauteRequirementError as exc:
        raise CiLockError(exc.said(haute="this editor's Haute", then="turn it on")) from exc
    except CiUpdateError as exc:
        raise CiLockError(str(exc)) from exc
    team_own = [
        rel
        for rel in update.generated
        if (project_root / rel).is_file()
        and not is_haute_ci_file(read_user_text(project_root / rel))
    ]
    if team_own:
        raise CiLockError(
            f"{', '.join(team_own)}: not a CI file Haute wrote, so it is your team's own and "
            "Haute leaves it as it is. Whoever looks after the project's CI sets it up to "
            "make the lock."
        )
    return _Plan(
        writes={"haute.toml": settings_text, **update.files},
        removes=stale_ci_files(project_root, update.generated.keys()),
        haute_requirement=update.haute_requirement,
    )


def turn_on_ci_lock(project_root: Path) -> CiLockTurnedOn:
    """Have CI make it, inside the caller's ``_rewriting_tree``: the plan's changed files
    written and its stale ones removed as one save (:data:`SAVE_MESSAGE`), saved and written
    as the ``ci-lock`` recorded operation
    (:func:`~haute._git_transactions.save_project_files`), which holds every path to the
    project's rules and records each as it is first.

    What it raises is told apart by whether the operation's record is there after it, never
    by reading the save history's tip. With no record, nothing of the save is left: a path
    the rules refuse (``ProjectWriteRefusedError``), a file another program holds
    (``GitFilesInUseError``) and an operating-system error are :class:`CiLockError`
    refusals, and any other git failure propagates as every git failure does. With the record
    there, the clone is interrupted and Retry decides whether the save stands: a
    :class:`CiLockError` naming the operation and its files, asking for Retry. Nothing after
    a finished save raises."""
    from haute._ci_update import remove_empty_github_folders
    from haute._git_state import read_working_branch
    from haute._git_transactions import save_project_files

    working = read_working_branch(project_root)
    if working is None:
        raise CiLockError("Choose a working branch first, so version history keeps the change.")
    name, email = get_identity(project_root)
    if name is None or email is None:
        raise CiLockError(
            "Version history needs your name and email first: set them, then try again."
        )
    # The save history checked out first, as the save would: the plan is worked out from the
    # files it is made over, which pending saves may have changed.
    resolve_ledger(working, cwd=project_root)
    plan = _plan(project_root)
    changed = [
        rel
        for rel, text in plan.writes.items()
        if not (project_root / rel).is_file() or (project_root / rel).read_bytes() != lf_bytes(text)
    ]
    try:
        save_project_files(
            {rel: lf_bytes(plan.writes[rel]) for rel in changed},
            plan.removes,
            working,
            operation="ci-lock",
            message=SAVE_MESSAGE,
            cwd=project_root,
        )
    except Exception as exc:
        record = read_operation(project_root)
        if record is not None:
            logger.warning("ci_lock_interrupted", operation=record.operation, error=str(exc))
            raise CiLockError(
                f"{interruption_message(record)} Choose Retry to finish it or put it back."
            ) from exc
        if isinstance(exc, ProjectWriteRefusedError):
            raise CiLockError(str(exc)) from exc
        if isinstance(exc, GitFilesInUseError | OSError):
            raise CiLockError(
                f"The files could not be written, so none was changed: {exc}"
            ) from exc
        raise
    # Git records no folder, so an empty one left behind changes nothing recorded.
    try:
        remove_empty_github_folders(project_root, keep=plan.writes.keys())
    except OSError as exc:
        logger.warning("ci_lock_empty_folder_kept", error=str(exc))
    return CiLockTurnedOn(files=[*changed, *plan.removes], haute_requirement=plan.haute_requirement)
