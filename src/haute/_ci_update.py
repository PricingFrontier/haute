"""The files ``haute ci update`` writes (specs/cli), shared with the editor's offer to have CI
make the package lock (``haute._ci_lock_offer``), so both write one set.

The generation is the command's: for ``[ci] provider``, a workbench project's
``workbench_ci_files`` for its ``[workbench.app] host`` or an automated project's ``ci_files``
for its ``[deploy] target``, with the project's Python, runner and service connections, and
``.env.example`` naming the variables its ``connections.toml`` names. Every refusal it makes
before anything is written is a :class:`CiUpdateError` in the command's words.

With ``[ci] requirements_lock`` on, the lint job runs the running Haute's ``haute ci lock``
over whatever Haute ``pyproject.toml`` lets CI install, so the haute requirement is readied
for it too (:func:`raised_haute_requirement`). It is the one preparation: ``haute init``
makes it for the files it writes, and the offer through :func:`ci_update` (second branch
review P05-3: the offer alone made it, so the other two wrote lint jobs that failed over an
older Haute the requirement allowed).
"""

from __future__ import annotations

import tomllib
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import haute
from haute._io import read_user_text

if TYPE_CHECKING:
    from packaging.requirements import Requirement
    from packaging.version import Version

    from haute.deploy._config import DeployConfig


class CiUpdateError(Exception):
    """A project whose CI files cannot be generated, said as ``haute ci update`` says it."""


#: Why the haute requirement cannot be readied for CI's lock check.
HauteRefusal = Literal[
    "unreadable",
    "no_haute",
    "not_released",
    "development",
    "newer_locked",
    "newer_asked",
    "excluded",
]


class HauteRequirementError(CiUpdateError):
    """The haute requirement CI's lock check installs cannot be readied for it, so nothing is
    written. *kind* says why; *running* is the Haute running here, and *subject* the
    requirement concerned (``newer_asked``, ``excluded``), the newer Haute locked
    (``newer_locked``) or why ``pyproject.toml`` did not read (``unreadable``).

    Each caller says it of its own Haute and of what it does next (:meth:`said`); as a
    :class:`CiUpdateError` its message is ``haute ci update``'s."""

    def __init__(self, kind: HauteRefusal, *, running: str, subject: str = "") -> None:
        self.kind = kind
        self.running = running
        self.subject = subject
        super().__init__(self.said(haute="this Haute", then="run haute ci update"))

    def said(self, *, haute: str, then: str) -> str:
        """The refusal in a caller's words: *haute* names the Haute running (``this Haute``,
        ``this editor's Haute``), and *then* what the caller is to do once it is put right
        (``run haute ci update``, ``turn it on``)."""
        kind, running, subject = self.kind, self.running, self.subject
        match kind:
            case "unreadable":
                return f"pyproject.toml could not be read: {subject}"
            case "no_haute":
                return (
                    "pyproject.toml lists no haute under [project] dependencies, so CI would not "
                    "install the Haute its checks run."
                )
            case "not_released":
                # pip, checking hashes, refuses a package from a path or a link, and no version
                # bound can be set on one.
                return (
                    "pyproject.toml takes haute from a path or a link, not a package index: a "
                    "computer without uv installs only released packages, so depend on a "
                    "released Haute first."
                )
            case "development":
                return (
                    f"pyproject.toml's haute requirement would be raised to {haute}, {running}, "
                    "for CI's lock check, but that is a development build, which no package "
                    f"index serves. Install a released Haute on this computer and {then} from "
                    "there."
                )
            case "newer_locked":
                return (
                    f"The project locks Haute {subject}, newer than {haute} {running}. "
                    f"Install Haute {subject} on this computer and {then} from there."
                )
            case "newer_asked":
                return (
                    f"pyproject.toml asks for {subject}, newer than {haute} {running}. Install "
                    f"that Haute on this computer and {then} from there."
                )
            case "excluded":
                return (
                    f"pyproject.toml asks for {subject}, which excludes {haute} {running} by "
                    f"more than its lower bound: change it to allow {running}, then {then}."
                )


@dataclass(frozen=True)
class CiUpdate:
    """What ``haute ci update`` writes: *generated*, the provider's CI files, and *files*,
    those with ``.env.example``, on a GitHub project with none ``.python-version``, and
    ``pyproject.toml`` when its haute requirement was raised for the lock check;
    *python_pin* is true on GitHub, whose jobs run the Python uv reads from that file, and
    *haute_requirement* is the requirement written when it was raised."""

    generated: dict[str, str]
    files: dict[str, str]
    python_pin: bool
    haute_requirement: str | None


@dataclass(frozen=True)
class RaisedHaute:
    """``pyproject.toml`` readied for CI's lock check: its *text*, and *requirement*, each haute
    requirement raised as it is now written, joined by ``; ``."""

    text: str
    requirement: str


def development_build(running: str) -> bool:
    """Whether *running*, a Haute version, is a development or local build, which no package
    index serves."""
    from packaging.version import Version

    version = Version(running)
    return version.is_devrelease or version.local is not None


def _locked_haute(project_dir: Path) -> list[str]:
    """Every Haute version the project's ``uv.lock`` locks (a resolution split by markers
    locks one per fork); none with no lock, no Haute in it, or a lock that does not read,
    which CI's ``uv lock`` makes again anyway."""
    try:
        lock = tomllib.loads(read_user_text(project_dir / "uv.lock"))
    except (OSError, tomllib.TOMLDecodeError):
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
    ``>=running``. Raises :class:`HauteRequirementError` for a lower bound above *running*
    (the project asks for a newer Haute than this one) and for a requirement the rest of which
    still excludes *running* (second branch review P05-1: the whole specifier was replaced,
    which could lower ``haute>=1.0.0`` to the running one and dropped every other bound)."""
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
            raise HauteRequirementError(
                "newer_asked", running=str(running), subject=str(requirement)
            )
        # A plain lower bound gives way to the raised one; a pin or a compatible release
        # that allows the running Haute stays, and an upper bound or an exclusion always does.
        if clause.operator in (">=", ">") or (lower and excludes):
            continue
        kept.append(str(clause))
    raised = Requirement(str(requirement))
    raised.specifier = SpecifierSet(",".join([*kept, str(Specifier(f">={running}"))]))
    if not raised.specifier.contains(running, prereleases=True):
        raise HauteRequirementError("excluded", running=str(running), subject=str(requirement))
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


def raised_haute_requirement(project_dir: Path, pyproject_text: str) -> RaisedHaute | None:
    """*pyproject_text*, the project's ``pyproject.toml``, with every haute requirement raised to
    ``>=`` the running Haute (:func:`raised_lower_bound`) when the CI files the running Haute
    writes would otherwise run an older one: a requirement that does not allow the running
    version, or any when ``uv.lock`` locks an older one, since CI's ``uv lock`` keeps a locked
    version only while the requirement allows it. ``None`` when none needs raising.

    Raises :class:`HauteRequirementError` for a text that does not read, no haute requirement,
    one taken from a path or a link, a development build where a raise is needed, a newer
    locked Haute, and a requirement raising its lower bound cannot ready."""
    import tomlkit
    from packaging.requirements import InvalidRequirement, Requirement
    from packaging.utils import canonicalize_name
    from packaging.version import InvalidVersion, Version
    from tomlkit.exceptions import TOMLKitError

    # Read when called, so the version a test sets is the one used.
    running = haute.__version__
    try:
        document = tomlkit.parse(pyproject_text)
    except TOMLKitError as exc:
        raise HauteRequirementError("unreadable", running=running, subject=str(exc)) from exc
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
        raise HauteRequirementError("no_haute", running=running)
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
        raise HauteRequirementError("not_released", running=running)
    locked_versions = []
    for locked in _locked_haute(project_dir):
        try:
            locked_versions.append(Version(locked))
        except InvalidVersion:
            continue
    version = Version(running)
    older_locked = any(locked < version for locked in locked_versions)
    needed = [
        (position, requirement)
        for position, requirement in hautes
        if older_locked or not requirement.specifier.contains(version, prereleases=True)
    ]
    # Decided before any comparison of versions: no package index serves a development build,
    # and the 0.0.0-dev of a checkout without metadata sorts below every release. One that
    # needs no raise is left, so a checkout's own Haute still writes the files.
    if development_build(running):
        if needed:
            raise HauteRequirementError("development", running=running)
        return None
    newer = [locked for locked in locked_versions if locked > version]
    if newer:
        raise HauteRequirementError("newer_locked", running=running, subject=str(max(newer)))
    raised_any: list[str] = []
    for position, requirement in needed:
        raised = str(raised_lower_bound(requirement, version))
        if raised != str(requirement):
            dependencies[position] = raised
            raised_any.append(raised)
    if not raised_any:
        return None
    text = tomlkit.dumps(document)
    tomllib.loads(text)  # what is written must read back as TOML
    return RaisedHaute(text=text, requirement="; ".join(raised_any))


def ci_update(
    project_dir: Path, deploy_config: DeployConfig, *, requirements_lock: bool | None = None
) -> CiUpdate:
    """The files ``haute ci update`` writes for *project_dir*, *requirements_lock* standing for
    ``[ci] requirements_lock`` when given; with it on, ``pyproject.toml`` among them when its
    haute requirement is raised for the lock check (:func:`raised_haute_requirement`). Raises
    :class:`CiUpdateError` for each refusal, a :class:`HauteRequirementError` among them."""
    from haute._connections import ConnectionsError
    from haute._project_python import ProjectPythonError, project_python_version
    from haute._scaffold import (
        app_env_example,
        ci_credentials,
        ci_files,
        ci_lock_refused,
        ci_server_engine,
        connection_variables,
        env_example,
        production_environment_problem,
        runner_problem,
        service_connection_problem,
        staging_suffix_problem,
        uses_service_connection,
        workbench_ci_files,
    )
    from haute._workbench_config import WorkbenchConfigError, read_workbench_config

    provider = deploy_config.ci.provider
    try:
        workbench_config = read_workbench_config(project_dir)
        workbench = workbench_config.enabled
        # A workbench project's CI reads its app host's credentials, a host it must name.
        credentials = ci_credentials(project_dir, deploy_config.target)
    except WorkbenchConfigError as exc:
        raise CiUpdateError(str(exc)) from exc
    staging_suffix = deploy_config.ci.staging_endpoint_suffix
    production_environment = deploy_config.ci.production_environment
    runner = deploy_config.ci.runner
    service_connection = deploy_config.ci.service_connection
    lock = deploy_config.ci.requirements_lock if requirements_lock is None else requirements_lock
    # Refused in its own words before the generators run, which would refuse it as a provider.
    refused = ci_lock_refused(provider) if lock else None
    if refused is not None:
        raise CiUpdateError(refused)
    # A workbench project's workflows deploy no endpoint, so neither key reaches them.
    endpoint_checks = (
        ()
        if workbench
        else (
            ("[ci.staging] endpoint_suffix", staging_suffix_problem(staging_suffix)),
            ("[ci.production] environment", production_environment_problem(production_environment)),
        )
    )
    # Only a pipeline that signs in to Azure through a service connection reads its name, and
    # a workbench project's, which always holds the dev stage, the dev stage's too.
    dev_service_connection = deploy_config.ci.dev_service_connection
    connected = uses_service_connection(credentials, provider)
    connection_checks = (
        *(
            (("[ci] service_connection", service_connection_problem(service_connection)),)
            if connected
            else ()
        ),
        *(
            (
                (
                    "[ci.dev] service_connection",
                    service_connection_problem(dev_service_connection),
                ),
            )
            if connected and workbench
            else ()
        ),
    )
    checked = (*endpoint_checks, ("[ci] runner", runner_problem(runner)), *connection_checks)
    for key, problem in checked:
        if problem is not None:
            raise CiUpdateError(f"{key} in haute.toml {problem}.")
    try:
        python_version = project_python_version(project_dir)
    except ProjectPythonError as exc:
        raise CiUpdateError(str(exc)) from exc
    try:
        generated = (
            workbench_ci_files(
                credentials,
                provider,
                store=ci_server_engine(workbench_config.store),
                python_version=python_version,
                runner=runner,
                service_connection=service_connection,
                requirements_lock=lock,
                dev_service_connection=dev_service_connection,
            )
            if workbench
            else ci_files(
                credentials,
                provider,
                python_version=python_version,
                staging_suffix=staging_suffix,
                production_environment=production_environment,
                runner=runner,
                service_connection=service_connection,
                requirements_lock=lock,
            )
        )
    except ValueError as exc:
        raise CiUpdateError(f"{exc} in [ci] provider of haute.toml.") from exc
    try:
        variables = connection_variables(project_dir)
    except ConnectionsError as exc:
        raise CiUpdateError(str(exc)) from exc
    env_text = (
        app_env_example(credentials, variables, ci=provider)
        if workbench
        else env_example(credentials, variables, ci=provider)
    )
    files = {**generated, ".env.example": env_text}
    # GitHub's jobs name no Python: the pin they run on must exist and reach the repository.
    python_pin = provider == "github"
    if python_pin and not (project_dir / ".python-version").exists():
        files[".python-version"] = f"{python_version}\n"
    haute_requirement: str | None = None
    # The lock check runs only in CI files: a project with none has no requirement to ready.
    if lock and generated:
        try:
            pyproject_text = read_user_text(project_dir / "pyproject.toml")
        except OSError as exc:
            raise HauteRequirementError(
                "unreadable", running=haute.__version__, subject=str(exc)
            ) from exc
        raised = raised_haute_requirement(project_dir, pyproject_text)
        if raised is not None:
            files["pyproject.toml"] = raised.text
            haute_requirement = raised.requirement
    return CiUpdate(
        generated=generated,
        files=files,
        python_pin=python_pin,
        haute_requirement=haute_requirement,
    )


def stale_ci_files(project_dir: Path, keep: Collection[str]) -> list[str]:
    """Each of :data:`~haute._scaffold.GENERATED_CI_FILES` that *keep*, the set about to be
    written, does not hold, and Haute wrote.

    A file is Haute's when it holds the record every generated CI file is headed by
    (``haute._scaffold.is_haute_ci_file``); one at a listed path without it is the team's own
    (a GitHub project's ``release.yml``, a ``.gitlab-ci.yml`` kept for a mirror) and is left.
    """
    from haute._scaffold import GENERATED_CI_FILES, is_haute_ci_file

    return [
        rel
        for rel in GENERATED_CI_FILES
        if rel not in keep
        and (project_dir / rel).is_file()
        and is_haute_ci_file(read_user_text(project_dir / rel))
    ]


def remove_stale_ci_files(project_dir: Path, keep: Collection[str]) -> list[str]:
    """Remove each of :func:`stale_ci_files`, then the folders that leaves empty
    (:func:`remove_empty_github_folders`); return those removed."""
    removed = stale_ci_files(project_dir, keep)
    for rel in removed:
        (project_dir / rel).unlink()
    remove_empty_github_folders(project_dir, keep)
    return removed


def remove_empty_github_folders(project_dir: Path, keep: Collection[str]) -> None:
    """When *keep*, the CI files written, holds no GitHub file, remove the now-empty folders
    under ``.github``, and ``.github`` itself, each only if empty, so a team's other GitHub
    configuration is left alone. A folder reached through a link or junction, or leading out
    of the project, is not the project's own and is left as it is
    (:func:`haute._artifact_paths.ordinary_path_problem`)."""
    from haute._artifact_paths import ordinary_path_problem

    if not any(rel.startswith(".github/") for rel in keep):
        for folder in (
            ".github/workflows",
            ".github/actions/setup",
            ".github/actions",
            ".github",
        ):
            path, problem = ordinary_path_problem(project_dir, folder)
            if problem is None and path.is_dir() and not any(path.iterdir()):
                path.rmdir()
