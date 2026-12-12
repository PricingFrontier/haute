"""The files ``haute ci update`` writes (specs/cli), shared with the editor's offer to have CI
make the package lock (``haute._ci_lock_offer``), so both write one set.

The generation is the command's: for ``[ci] provider``, a workbench project's
``workbench_ci_files`` for its ``[workbench.app] host`` or an automated project's ``ci_files``
for its ``[deploy] target``, with the project's Python, runner and service connections, and
``.env.example`` naming the variables its ``connections.toml`` names. Every refusal it makes
before anything is written is a :class:`CiUpdateError` in the command's words.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from haute._io import read_user_text

if TYPE_CHECKING:
    from haute.deploy._config import DeployConfig


class CiUpdateError(Exception):
    """A project whose CI files cannot be generated, said as ``haute ci update`` says it."""


@dataclass(frozen=True)
class CiUpdate:
    """What ``haute ci update`` writes: *generated*, the provider's CI files, and *files*,
    those with ``.env.example`` and, on a GitHub project with none, ``.python-version``;
    *python_pin* is true on GitHub, whose jobs run the Python uv reads from that file."""

    generated: dict[str, str]
    files: dict[str, str]
    python_pin: bool


def ci_update(
    project_dir: Path, deploy_config: DeployConfig, *, requirements_lock: bool | None = None
) -> CiUpdate:
    """The files ``haute ci update`` writes for *project_dir*, *requirements_lock* standing for
    ``[ci] requirements_lock`` when given. Raises :class:`CiUpdateError` for each refusal."""
    from haute._connections import ConnectionsError
    from haute._project_python import ProjectPythonError, project_python_version
    from haute._scaffold import (
        app_env_example,
        ci_credentials,
        ci_files,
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
    return CiUpdate(generated=generated, files=files, python_pin=python_pin)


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
