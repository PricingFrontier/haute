"""The editor's offer to have CI make the package lock (specs/git-integration, Having CI make
the lock; ``[ci] requirements_lock``, specs/pipeline-config).

A project started where uv is installed and worked on from computers where it is not has the
setting off, and such a computer has no ``requirements.lock.txt`` to install from. Ralph
(2026-12-12) chose the editor offering it there over the setting on for every project, since
there should be no file made by hand and no terminal command. Turning it on does what a
maintainer would do with uv and a terminal, and nothing else: the setting; the CI files
``haute ci update`` writes with it (``haute._ci_update``); and, when the project locks an
older Haute than the editor runs, the editor's version as the least ``pyproject.toml`` asks
for, since the CI files it writes run that Haute's commands (``haute ci lock``).

The files are worked out first and written only once every one is, so a refusal writes
nothing. Each is recorded as it is before it is written, so a change not yet in version
history survives the rewrite, and all of them are recorded after as one save.
"""

from __future__ import annotations

import shutil
import threading
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import haute
from haute._git import commit_save, get_identity, resolve_ledger
from haute._io import read_user_text
from haute._logging import get_logger
from haute._project_settings import (
    ProjectSettingsError,
    read_project_settings,
    settings_text_with,
)
from haute._scaffold_files import lf_bytes
from haute.errors import ConfigError, DeployError

if TYPE_CHECKING:
    from packaging.requirements import Requirement
    from packaging.version import Version

#: The save that records the files Have CI make it writes.
SAVE_MESSAGE = "Have CI make the package lock"
#: The save that records the files as they were, when one held a change not yet recorded.
_BEFORE_MESSAGE = "Updated project files"

logger = get_logger(component="ci_lock_offer")
_lock = threading.Lock()
_declined: set[str] = set()


class CiLockError(Exception):
    """Have CI make it refused, with nothing written: the message says why."""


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
    computer with no uv, a working branch chosen, settings that read with a CI provider and
    the setting off, and no Not now since the server started. Never raises."""
    from haute import _project_storage
    from haute._git_state import read_working_branch
    from haute.deploy._config import CIConfig

    # A hosted session's packages are its app's, and where uv is installed it locks.
    if _project_storage.state_volume_configured() or shutil.which("uv") is not None:
        return False
    with _lock:
        if _key(project_root) in _declined:
            return False
    try:
        settings = read_project_settings(project_root)
        if settings is None:
            return False
        # [ci] alone: the deploy settings, which may refuse a deploy, are not this question.
        ci = CIConfig.from_settings(settings)
        if ci.provider == "none" or ci.requirements_lock:
            return False
        return read_working_branch(project_root) is not None
    except (OSError, ConfigError, ValueError):
        return False


@dataclass(frozen=True)
class _Plan:
    writes: dict[str, str]
    removes: list[str]
    haute_requirement: str | None


def _locked_haute(project_root: Path) -> list[str]:
    """Every Haute version the project's ``uv.lock`` locks (a resolution split by markers
    locks one per fork); none with no lock, no Haute in it, or a lock that does not read,
    which CI's ``uv lock`` makes again anyway."""
    try:
        lock = tomllib.loads(read_user_text(project_root / "uv.lock"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError):
        return []
    packages = lock.get("package")
    if not isinstance(packages, list):
        return []
    return [
        package["version"]
        for package in packages
        if isinstance(package, dict)
        and package.get("name") == "haute"
        and isinstance(package.get("version"), str)
    ]


def raised_lower_bound(requirement: Requirement, running: Version) -> Requirement:
    """*requirement* with its lower bound raised to *running*, the rest of it kept (an upper
    bound, an exclusion, its extras and markers): each clause that excludes *running* from
    below (``>=``, ``>``, ``==``, ``===``, ``~=`` with a version below it) gives way to
    ``>=running``. Raises :class:`CiLockError` for a lower bound above *running* (the project
    asks for a newer Haute than this editor's) and for a requirement the rest of which still
    excludes *running* (second branch review P05-1: the whole specifier was replaced, which
    could lower ``haute>=1.0.0`` to the editor's and dropped every other bound)."""
    from packaging.requirements import Requirement
    from packaging.specifiers import Specifier, SpecifierSet
    from packaging.version import InvalidVersion, Version

    kept: list[str] = []
    for clause in requirement.specifier:
        bound = clause.version.removesuffix(".*")
        try:
            version = Version(bound)
        except InvalidVersion:
            version = None
        lower = clause.operator in (">=", ">", "==", "===", "~=")
        excludes = not clause.contains(running, prereleases=True)
        if lower and excludes and version is not None and version >= running:
            raise CiLockError(
                f"pyproject.toml asks for {requirement}, newer than this editor's Haute "
                f"{running}. Install that Haute on this computer and turn it on from there."
            )
        # A plain lower bound gives way to the raised one; a pin or a compatible release
        # that allows the running Haute stays, and an upper bound or an exclusion always does.
        if clause.operator in (">=", ">") or (lower and excludes):
            continue
        kept.append(str(clause))
    raised = Requirement(str(requirement))
    raised.specifier = SpecifierSet(",".join([*kept, str(Specifier(f">={running}"))]))
    if not raised.specifier.contains(running, prereleases=True):
        raise CiLockError(
            f"pyproject.toml asks for {requirement}, which excludes this editor's Haute "
            f"{running} by more than its lower bound: change it to allow {running}, then turn "
            "this on."
        )
    return raised


#: The keys of a ``[tool.uv.sources]`` entry that only says which package index a released
#: package comes from: one with any other (``path``, ``url``, ``git``, ``workspace``) is no
#: released package.
_INDEX_SOURCE_KEYS = frozenset({"index", "marker", "extra", "group"})


def _from_an_index(entry: object) -> bool:
    """Whether a ``[tool.uv.sources]`` entry, a table or a list of them, takes its package
    from a package index alone."""
    entries = entry if isinstance(entry, list) else [entry]
    return all(
        isinstance(each, Mapping) and "index" in each and set(each) <= _INDEX_SOURCE_KEYS
        for each in entries
    )


def _raised_haute_requirement(project_root: Path) -> tuple[str, str] | None:
    """``pyproject.toml``'s text and the haute requirement in it raised to ``>=`` the running
    Haute, when the CI files the running Haute writes would otherwise run an older one; ``None``
    when they would not."""
    import tomlkit
    from packaging.requirements import InvalidRequirement, Requirement
    from packaging.utils import canonicalize_name
    from packaging.version import InvalidVersion, Version
    from tomlkit.exceptions import TOMLKitError

    running = haute.__version__
    version = Version(running)
    if version.is_devrelease or version.local is not None:
        raise CiLockError(
            f"This editor runs a development build of Haute ({running}), which no package "
            "index serves, so CI could not install it. Install a released Haute to turn "
            "this on."
        )
    path = project_root / "pyproject.toml"
    try:
        document = tomlkit.parse(read_user_text(path))
    except (OSError, UnicodeError, TOMLKitError) as exc:
        raise CiLockError(f"pyproject.toml could not be read: {exc}") from exc
    project = document.get("project")
    dependencies = project.get("dependencies") if isinstance(project, Mapping) else None
    # Every haute requirement: a project may split it by markers, one per platform or Python
    # (second branch review P05-2: the first alone was raised).
    hautes: list[tuple[int, Requirement]] = []
    for position, entry in enumerate(dependencies if isinstance(dependencies, list) else []):
        try:
            parsed = Requirement(str(entry))
        except InvalidRequirement:
            continue
        if canonicalize_name(parsed.name) == "haute":
            hautes.append((position, parsed))
    if not hautes or not isinstance(dependencies, list):
        raise CiLockError(
            "pyproject.toml lists no haute under [project] dependencies, so CI would not "
            "install the Haute its checks run."
        )
    tool = document.get("tool")
    uv = tool.get("uv") if isinstance(tool, Mapping) else None
    sources = uv.get("sources") if isinstance(uv, Mapping) else None
    haute_sources = (
        [entry for name, entry in sources.items() if canonicalize_name(str(name)) == "haute"]
        if isinstance(sources, Mapping)
        else []
    )
    if any(requirement.url is not None for _, requirement in hautes) or not all(
        _from_an_index(each) for each in haute_sources
    ):
        # pip, checking hashes, refuses a package from a path or a link, and no version
        # bound can be set on one.
        raise CiLockError(
            "pyproject.toml takes haute from a path or a link, not a package index: a "
            "computer without uv installs only released packages, so depend on a released "
            "Haute first."
        )
    locked_versions = []
    for locked in _locked_haute(project_root):
        try:
            locked_versions.append(Version(locked))
        except InvalidVersion:
            continue
    newer = [locked for locked in locked_versions if locked > version]
    if newer:
        raise CiLockError(
            f"The project locks Haute {max(newer)}, newer than this editor's {running}. "
            f"Install Haute {max(newer)} on this computer and turn it on from there."
        )
    # CI's `uv lock` keeps a locked version only while the requirement allows it, so the
    # requirement is read whatever the lock holds.
    older_locked = any(locked < version for locked in locked_versions)
    raised_any: list[str] = []
    for position, requirement in hautes:
        if requirement.specifier.contains(version, prereleases=True) and not older_locked:
            continue
        raised = str(raised_lower_bound(requirement, version))
        if raised != str(requirement):
            dependencies[position] = raised
            raised_any.append(raised)
    if not raised_any:
        return None
    text = tomlkit.dumps(document)
    tomllib.loads(text)  # what is written must read back as TOML
    return text, "; ".join(raised_any)


def _plan(project_root: Path) -> _Plan:
    """Every file Have CI make it writes or removes, worked out before any is written."""
    from haute._ci_update import CiUpdateError, ci_update, stale_ci_files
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
    try:
        update = ci_update(project_root, deploy_config, requirements_lock=True)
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
    raised = _raised_haute_requirement(project_root)
    writes = {"haute.toml": settings_text, **update.files}
    if raised is not None:
        writes["pyproject.toml"] = raised[0]
    return _Plan(
        writes=writes,
        removes=stale_ci_files(project_root, update.generated.keys()),
        haute_requirement=raised[1] if raised is not None else None,
    )


def turn_on_ci_lock(project_root: Path) -> CiLockTurnedOn:
    """Have CI make it, inside the caller's ``_rewriting_tree``: the plan's files recorded as
    they are, written and removed all or none through the project's path rules
    (:func:`~haute._artifact_paths.write_project_files`), and recorded as one save
    (:data:`SAVE_MESSAGE`). Raises :class:`CiLockError`, with nothing written, for each
    refusal: a file that is a link or leads out of the project, and a write that fails part
    way, which puts every file back."""
    from haute._artifact_paths import ProjectWriteRefusedError, project_write_targets
    from haute._ci_update import remove_empty_github_folders
    from haute._git_core import _rev_parse, ledger_name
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
    # The save history checked out first, as the saves below would: the plan is worked out
    # from the files they are made over, which pending saves may have changed.
    resolve_ledger(working, cwd=project_root)
    plan = _plan(project_root)
    changed = [
        rel
        for rel, text in plan.writes.items()
        if not (project_root / rel).is_file() or (project_root / rel).read_bytes() != lf_bytes(text)
    ]
    touched = [*changed, *plan.removes]
    try:
        # Before anything is recorded, so a refusal records nothing either.
        project_write_targets(project_root, touched)
    except ProjectWriteRefusedError as exc:
        raise CiLockError(str(exc)) from exc
    # What is on disk now, recorded first: a change not yet in version history survives.
    commit_save(
        [rel for rel in touched if (project_root / rel).exists()],
        working,
        cwd=project_root,
        message=_BEFORE_MESSAGE,
    )
    # The save history's tip before the save: whether its commit landed is read from it.
    saves = ledger_name(working)
    tip = _rev_parse(saves, cwd=project_root)
    try:
        # Written, removed and saved all or none, put back with what the save staged if it
        # fails before its commit lands: the setting is never left on without the save, which
        # would hide the offer for good.
        save_project_files(
            {rel: lf_bytes(plan.writes[rel]) for rel in changed},
            plan.removes,
            working,
            message=SAVE_MESSAGE,
            cwd=project_root,
        )
    except ProjectWriteRefusedError as exc:
        raise CiLockError(str(exc)) from exc
    except OSError as exc:
        if _rev_parse(saves, cwd=project_root) != tip:
            # The save's commit landed, so its files stay recorded: the error came after it
            # (second branch review X5-1: it was reported as nothing changed).
            raise CiLockError(
                f"The change was saved, and CI now makes the package lock, but something "
                f"failed after the save: {exc}"
            ) from exc
        raise CiLockError(f"The files could not be written, so none was changed: {exc}") from exc
    # Git records no folder, so an empty one left behind changes nothing recorded.
    try:
        remove_empty_github_folders(project_root, keep=plan.writes.keys())
    except OSError as exc:
        logger.warning("ci_lock_empty_folder_kept", error=str(exc))
    return CiLockTurnedOn(files=touched, haute_requirement=plan.haute_requirement)
