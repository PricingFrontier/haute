"""``haute ci`` commands: the CI files and secrets a project's deploys need.

* ``haute ci secrets`` sets the CI secrets the deploy target needs from ``.env``, and
  with ``--check`` reports which the CI provider has. It drives GitHub through the
  GitHub CLI (``gh``), by way of :mod:`haute._ci_secrets`, which the editor's Push
  shares; for GitLab and Azure DevOps it names the secrets to add by hand.
* ``haute ci update`` rewrites the CI files ``haute init`` generated, and
  ``.env.example``, for the project's provider, target, workbench and Python, so a
  project takes up a newer haute's workflows without being initialised again.
* ``haute ci registry-host`` prints the host of the registry a container target pushes
  to, which the login step of its generated deploy jobs logs in to.
* ``haute ci check-run`` is the first step of a generated staging job on GitHub Actions and
  Azure DevOps: it passes only when the provider says this run has never published its
  checked release (:mod:`haute._ci_run`).
* ``haute ci release-tag [RECORD]`` prints the git tag a generated production job pushes.

Split into the typed inputs (:class:`CiSecretsConfig`, :class:`CiReleaseTagConfig`), the
handlers (:func:`handle_ci_secrets`, :func:`handle_ci_update`, :func:`handle_ci_registry_host`,
:func:`handle_ci_check_run`, :func:`handle_ci_release_tag`) and the thin click commands.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import click

from haute._project_context import current_project
from haute.cli._helpers import HauteCommandGroup, require_command_settings

if TYPE_CHECKING:
    from haute.deploy._config import DeployConfig

#: Where each provider's guide shows adding the secrets by hand.
_PROVIDER_GUIDES = {
    "github": "https://pricingfrontier.github.io/haute/deployment/ci/github-actions/",
    "gitlab": "https://pricingfrontier.github.io/haute/deployment/ci/gitlab/",
    "azure-devops": "https://pricingfrontier.github.io/haute/deployment/ci/azure-devops/",
}


@dataclass
class CiSecretsConfig:
    """Parsed inputs for ``haute ci secrets``."""

    check_only: bool
    verify: bool


@dataclass
class CiReleaseTagConfig:
    """Parsed inputs for ``haute ci release-tag``."""

    #: The production step's record (``released.json``); None to tag the commit checked out.
    record: Path | None


def _project() -> tuple[Path, DeployConfig]:
    """The command's project and its deploy settings."""
    from haute.deploy._config import DeployConfig

    try:
        return current_project().root, DeployConfig.from_settings(require_command_settings())
    except ValueError as exc:
        # A value haute.toml cannot hold (a key of the wrong type) names its key.
        raise click.ClickException(str(exc)) from exc


def handle_ci_secrets(config: CiSecretsConfig) -> None:
    """Set the CI secrets of the project's CI credentials from ``.env``, or report which are
    set: the deploy target's, or a workbench project's app host's (``ci_credentials``).

    Values are read from the project's ``.env``, or from the environment for a name
    ``.env`` does not set, never printed, and passed to ``gh secret set`` on its standard
    input, replacing any the repository has. A value that is unset, or still
    ``.env.example``'s placeholder, sets nothing. For Databricks both credential pairs
    are first checked against the workspace, unless ``verify`` is off. Exits 1
    (``ClickException``) on any failure, and, with ``check_only``, when a secret is
    missing.
    """
    from haute import _ci_secrets
    from haute._scaffold import project_ci_secrets, uses_service_connection
    from haute._workbench_config import WorkbenchConfigError

    project_dir, deploy_config = _project()
    provider = deploy_config.ci.provider
    try:
        target, names = project_ci_secrets(project_dir, deploy_config.target, provider)
    except WorkbenchConfigError as exc:
        raise click.ClickException(str(exc)) from exc
    if not names:
        if uses_service_connection(target, provider):
            click.echo(
                "This project has no CI secrets: on Azure DevOps it signs in to Azure "
                "through the service connection [ci] service_connection names in "
                "haute.toml."
            )
        else:
            click.echo(f"The {target} target needs no CI secrets.")
        return
    if provider != "github":
        guide = _PROVIDER_GUIDES.get(provider, _PROVIDER_GUIDES["github"])
        raise click.ClickException(
            f"haute sets CI secrets on GitHub; this project's CI provider is {provider}. Add "
            "these by hand, as its guide shows (" + guide + "):\n  " + "\n  ".join(names)
        )
    try:
        gh = _ci_secrets.resolve_gh()
        if config.check_only:
            _report_secrets(names, _ci_secrets.github_secret_names(gh, project_dir))
        else:
            _set_every_secret(gh, project_dir, target, names, verify=config.verify)
    except _ci_secrets.DatabricksRefusedError as exc:
        raise click.ClickException(f"{exc} Or pass --no-verify to set them unchecked.") from exc
    except _ci_secrets.CiSecretsError as exc:
        raise click.ClickException(str(exc)) from exc


def _report_secrets(names: list[str], present: set[str]) -> None:
    """Mark each of the deploy's secrets set or missing; a ``ClickException`` if any is missing."""
    for name in names:
        mark = "✓" if name in present else "✗"
        click.echo(f"  {mark} {name}")
    missing = [name for name in names if name not in present]
    if missing:
        raise click.ClickException(
            f"The repository is missing {len(missing)} of the {len(names)} secrets the "
            f"deploy needs: {', '.join(missing)}. Set them from .env with "
            "`haute ci secrets`."
        )
    click.echo(f"All {len(names)} secrets the deploy needs are set.")


def _set_every_secret(
    gh: str, project_dir: Path, target: str, names: list[str], *, verify: bool
) -> None:
    """Set every one of the deploy's secrets from ``.env``, replacing any the repository has."""
    from haute import _ci_secrets

    values, sources = _ci_secrets.usable_secret_values(project_dir, target, names)
    if verify and target == "databricks":
        for host_name, token_name, user in _ci_secrets.verify_databricks(values):
            click.echo(f"  ✓ {host_name}/{token_name} authenticate as {user}")
    for name in names:
        _ci_secrets.set_github_secret(gh, project_dir, name, values[name])
        click.echo(f"  ✓ {name} (from {sources[name]})")
    click.echo(f"Set the {len(names)} secrets the deploy needs on the GitHub repository.")


def handle_ci_update() -> None:
    """Rewrite the generated CI files and ``.env.example`` for the installed haute.

    The files are generated as ``haute init`` would for the project's ``[ci]
    provider``, ``connections.toml`` and Python: a workbench project's for its
    ``[workbench.app] host``, an automated project's for its ``[deploy] target``, with the
    staging steps on its
    ``[ci.staging] endpoint_suffix`` and the production job under its ``[ci.production]
    environment``; every other generated file (another provider's, or the other kind of
    project's) is removed, and every other file is left alone, but for the
    ``.python-version`` a project without one gains, the Python the files were generated on.
    Reports each file as written, updated, unchanged or removed, an existing
    ``.python-version`` among them, and records those Git does not track
    yet in version history: Commit would never take them. One :class:`FileReport` holds what
    it prints and what it records. The files are :func:`haute._ci_update.ci_update`'s, which
    the editor's offer to have CI make the package lock writes too. With ``[ci]
    requirements_lock`` on, the checks lock the packages and the lint job runs ``haute ci
    lock``, and a project without ``requirements.lock.txt`` is told CI makes it; the haute
    requirement in ``pyproject.toml`` is raised to this Haute where CI would otherwise install
    an older one, which it says, and a requirement that cannot be is refused in its words.
    """
    from haute._ci_update import CiUpdateError, ci_update, remove_stale_ci_files
    from haute._scaffold import REQUIREMENTS_LOCK_FILE
    from haute.cli._init_cmd import FileReport

    project_dir, deploy_config = _project()
    try:
        update = ci_update(project_dir, deploy_config)
    except CiUpdateError as exc:
        raise click.ClickException(str(exc)) from exc
    requirements_lock = deploy_config.ci.requirements_lock
    files = update.files
    report = FileReport()
    for rel in remove_stale_ci_files(project_dir, keep=update.generated.keys()):
        report.add(rel, "removed")
    # Every generated file, not only those just changed: one written by an earlier run and
    # never committed is recorded now.
    report.write_generated(project_dir, files)
    # A pin already there must reach the repository too: every computer and CI read it.
    if ".python-version" not in files:
        report.add(".python-version", "unchanged")
    report.echo()
    report.capture(project_dir)
    if update.haute_requirement is not None:
        click.echo(
            f"pyproject.toml now asks for {update.haute_requirement}, so CI installs the Haute "
            "these CI files were written for, whose haute ci lock the lint job runs."
        )
    if report.changed:
        click.echo("Review the changes (git status, then git diff) and commit them.")
    else:
        click.echo("The CI files are up to date.")
    if requirements_lock and not (project_dir / REQUIREMENTS_LOCK_FILE).exists():
        made = (
            "in the Package lock run the editor's Push starts, and a Push once that run has "
            "finished brings both in."
            if deploy_config.ci.provider == "azure-devops"
            else "at the next push, in its Package lock run, and Push in the editor brings both in."
        )
        click.echo(
            f"[ci] requirements_lock is on and there is no {REQUIREMENTS_LOCK_FILE} yet. CI "
            f"makes it, with uv.lock, {made}"
        )


def handle_ci_lock() -> None:
    """``haute ci lock``: CI's lock check of a project whose computers bar uv
    (:func:`haute._package_lock.check_lock`), exiting 1 when the commit lacks the lock."""
    from haute._package_lock import PackageLockError, check_lock

    project_dir, deploy_config = _project()
    try:
        passed = check_lock(project_dir, click.echo, provider=deploy_config.ci.provider)
    except PackageLockError as exc:
        raise click.ClickException(str(exc)) from exc
    if not passed:
        raise SystemExit(1)


def registry_host(registry: str) -> str:
    """The host ``docker login`` takes for images pushed under *registry*, ``""`` for none.

    Docker reads a reference's first ``/`` segment as its registry's host when the segment
    holds a ``.`` or a ``:`` or is ``localhost``; anything else is a Docker Hub namespace,
    whose host is ``docker.io``.
    """
    if not registry:
        return ""
    first = registry.split("/", 1)[0]
    if "." in first or ":" in first or first == "localhost":
        return first
    return "docker.io"


def handle_ci_registry_host() -> None:
    """Print the host of the project's ``[deploy.container] registry`` as the last line.

    A container-based target's generated deploy jobs, and a workbench project's release job,
    log in to it before ``haute deploy`` or ``haute app build --push`` pushes, reading the
    last line, since a log line may come first. An empty registry is refused in the push's
    words where the push needs one (``push_registry_problem``), so the job stops at its login
    step; a ``container`` target's prints an empty line, its image then staying local.
    """
    from haute._workbench_config import WorkbenchConfigError, read_workbench_config
    from haute.deploy._config import push_registry_problem

    project_dir, deploy_config = _project()
    try:
        workbench = read_workbench_config(project_dir).enabled
    except WorkbenchConfigError as exc:
        raise click.ClickException(str(exc)) from exc
    problem = push_registry_problem(deploy_config, workbench=workbench)
    if problem is not None:
        raise click.ClickException(problem)
    click.echo(registry_host(deploy_config.container.registry))


def handle_ci_check_run() -> None:
    """Print that this run may deploy staging, or exit 1 (``ClickException``) in the words of
    :func:`haute._ci_run.check_run`, which asks the provider with the step's token."""
    from haute import _ci_run

    try:
        said = _ci_run.check_run(os.environ, _ci_run.http_get)
    except _ci_run.CheckRunError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(said)


def handle_ci_release_tag(config: CiReleaseTagConfig) -> None:
    """Print the git tag a generated production job pushes, one line.

    With a record, the tag of the release the production step's record names
    (:func:`haute.deploy._release_record.release_tag`); a record of another step exits 1 in
    the validator's words. Without one, ``deploy/`` and the short commit checked out, exiting
    1 when git names none.
    """
    from haute.deploy._release_record import read_record, release_tag
    from haute.errors import DeployError

    if config.record is not None:
        try:
            record = read_record(config.record, written_by="released")
        except DeployError as exc:
            raise click.ClickException(str(exc)) from exc
        click.echo(release_tag(record))
        return
    from haute._scaffold import RELEASE_TAG_PREFIX
    from haute.deploy._utils import checked_out_commit

    root = current_project().root
    commit = checked_out_commit(root)
    if commit is None:
        raise click.ClickException(
            f"git names no commit checked out in {root}: run this in the checkout of the "
            "commit to tag, or give the production step's record."
        )
    click.echo(f"{RELEASE_TAG_PREFIX}{commit[:7]}")


@click.group(name="ci", cls=HauteCommandGroup)
def ci() -> None:
    """The CI files and secrets a project's deploys need."""


@ci.command(name="secrets", need="project")
@click.option(
    "--check",
    "check_only",
    is_flag=True,
    help="Report which of the deploy's secrets the CI provider has, without setting any.",
)
@click.option(
    "--no-verify",
    is_flag=True,
    help="Set the secrets without first checking that Databricks accepts them.",
)
def secrets(check_only: bool, no_verify: bool) -> None:
    """Set the CI secrets the deploy needs, from .env (GitHub, through gh)."""
    handle_ci_secrets(CiSecretsConfig(check_only=check_only, verify=not no_verify))


@ci.command(name="update", need="project")
def update() -> None:
    """Rewrite the generated CI files and .env.example for this haute."""
    handle_ci_update()


@ci.command(name="lock", need="project")
def lock() -> None:
    """Lock the packages, and keep the lock for the run when the commit lacks it ([ci]
    requirements_lock)."""
    handle_ci_lock()


@ci.command(name="registry-host", need="project")
def registry_host_command() -> None:
    """Print the host of the registry a container deploy pushes to."""
    handle_ci_registry_host()


@ci.command(name="check-run", need="none")
def check_run_command() -> None:
    """Pass only when this CI run has never published its checked release."""
    handle_ci_check_run()


@ci.command(name="release-tag", need="none")
@click.argument("record", required=False, type=click.Path(path_type=Path, dir_okay=False))
def release_tag_command(record: Path | None) -> None:
    """Print the git tag a production release is tagged with."""
    handle_ci_release_tag(CiReleaseTagConfig(record=record))
