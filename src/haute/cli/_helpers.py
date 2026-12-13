"""Shared CLI utilities."""

from __future__ import annotations

import os
import shutil
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, NoReturn

import click

from haute._project_context import (
    ProjectContext,
    current_project,
    find_project,
    installed_project,
    project_scope,
    resolve_project,
)
from haute._project_settings import ProjectSettings, has_settings, read_project_settings
from haute._temp_folder import TemporaryFolderError, haute_temp_root

if TYPE_CHECKING:
    from haute.deploy._config import DeployConfig
    from haute.deploy._promotion import Check
    from haute.deploy._release_record import ReleaseRecord

from haute._logging import get_logger
from haute.errors import HauteError

logger = get_logger(component="cli")

#: The failures a command reports in its own words, as one line and exit 1, when Haute names
#: nothing more of them: Haute's own errors (a refused configuration, a pipeline that does
#: not parse, a deploy that cannot go ahead), a value that cannot be used and a file that
#: cannot be read. A terminal is the analyst's own, so their text is said as it is.
EXPECTED_FAILURES: tuple[type[Exception], ...] = (HauteError, ValueError, OSError)

#: Where a command's incidents are recorded, under the project's untracked state folder.
INCIDENTS_FOLDER = (".haute", "incidents")


def answer_command_failure(exc: Exception, *, command: str) -> NoReturn:
    """End *command* on *exc* with one line and exit 1, as every command ends on a failure.

    A failure Haute names (``haute._failure_answers.classify_failure``: memory, a file the
    operating system refused, a node's own code, a refusal) is said in the words every
    edge gives it; an expected failure (:data:`EXPECTED_FAILURES`) in its own; anything
    else names an incident whose traceback is written to the project's
    ``.haute/incidents/<id>.txt``, or the system's temporary folder outside a project,
    never to the terminal.
    """
    from haute._failure_answers import classify_failure, unexpected_failure

    answer = classify_failure(exc)
    if answer is not None:
        message = answer.message
    elif isinstance(exc, EXPECTED_FAILURES):
        message = str(exc)
    else:
        written: list[str] = []

        def record(incident: str, failed: BaseException, **_known: object) -> None:
            written.append(_write_incident(incident, failed, command=command))

        message = f"{unexpected_failure(exc, operation=command, record=record).message} "
        message += written[0]
    click.echo(f"Error: {message}", err=True)
    raise SystemExit(1) from exc


def _write_incident(incident: str, exc: BaseException, *, command: str) -> str:
    """Write *exc*'s traceback as *incident*'s record and say where; a record that cannot be
    written is said with its reason, and the traceback follows on the terminal instead."""
    from haute._failure_answers import failure_traceback
    from haute._file_ops import atomic_write_text
    from haute._project_context import installed_project

    project = installed_project()
    record = f"haute {command}\nincident {incident}\n\n{failure_traceback(exc)}"
    target: Path | None = None
    try:
        # Outside a project the folder is Haute's temporary folder, and any write takes
        # the process's writer lock there: either can find it is not the user's own.
        folder = (
            project.root.joinpath(*INCIDENTS_FOLDER)
            if project is not None
            else haute_temp_root() / "incidents"
        )
        target = folder / f"{incident}.txt"
        folder.mkdir(parents=True, exist_ok=True)
        atomic_write_text(target, record)
    except (OSError, TemporaryFolderError) as cannot:
        where = "" if target is None else f" to {target}"
        return f"Its details could not be written{where} ({cannot}), so they follow.\n{record}"
    shown = target.relative_to(project.root).as_posix() if project is not None else str(target)
    return f"The details are in {shown}."


# ---------------------------------------------------------------------------
# Shared Click option help strings
# ---------------------------------------------------------------------------
#
# A single source of truth for option help that appears on more than one
# command — without this the wording drifts over time and tooling that
# parses ``--help`` output has to special-case each command.
#
# Any command that accepts ``--endpoint-suffix`` MUST use this constant.

#: The target whose services are container apps a deploy updates itself.
_AZURE_CONTAINER_APPS = "azure-container-apps"

ENDPOINT_SUFFIX_HELP = 'Suffix appended to endpoint name (e.g. "-staging"). Databricks only.'


def endpoint_suffix_refusal(target: str) -> str:
    """What ``haute smoke`` and ``haute impact`` answer ``--endpoint-suffix`` with on a
    target other than Databricks, which names its staging service another way: where that
    is, for *target*."""
    only = "Error: --endpoint-suffix is only supported for Databricks. "
    if target == _AZURE_CONTAINER_APPS:
        return (
            f"{only}An {target} project's staging app is its container app's name with "
            "[ci.staging] endpoint_suffix after it, set in haute.toml, and its address is "
            "read from Azure."
        )
    return f"{only}Set the full [ci.staging].endpoint_url in haute.toml for HTTP targets."


# ---------------------------------------------------------------------------
# What a command needs of the project
# ---------------------------------------------------------------------------

#: What a command needs of the project, as the CLI specification's table states it:
#:
#: * ``none`` — the shell's folder; no project is looked for (``init``, ``gpu-setup``).
#: * ``pipeline_file`` — the shell's folder, where the pipeline file is found; the command
#:   then runs in the project holding the file (:func:`pipeline_file_project`).
#: * ``project_if_any`` — the project holding the shell's folder, from any folder inside it;
#:   the shell's folder when no ``haute.toml`` is above it.
#: * ``project`` — the project holding the shell's folder; refused without one.
ProjectNeed = Literal["none", "pipeline_file", "project_if_any", "project"]
PROJECT_NEEDS: tuple[ProjectNeed, ...] = ("none", "pipeline_file", "project_if_any", "project")


def project_for(need: ProjectNeed, start: Path) -> ProjectContext:
    """The project a command with *need* works in, found from *start* by the one finder.

    A project found has its ``haute.toml`` parsed once here, so a file the settings parse
    refuses ends every command that finds it in the parse's words before the command runs.
    Raises :class:`~haute._project.NoProjectError` for a ``project`` need with no
    ``haute.toml`` at or above *start*, and
    :class:`~haute._project.ProjectOutsideGitError` for a ``haute.toml`` outside a git
    repository, for the ``project_if_any`` and ``project`` needs.
    """
    if need in ("none", "pipeline_file"):
        return ProjectContext.at(start)
    found = resolve_project(start) if need == "project" else find_project(start)
    if found is None:
        return ProjectContext.at(start)
    read_project_settings(found.root)
    return found


def _installed_meets(need: ProjectNeed, installed: ProjectContext) -> None:
    """A project a caller installed (a test) is kept; it still meets the need's checks."""
    if need in ("none", "pipeline_file"):
        return
    if not has_settings(installed.root):
        if need == "project":
            from haute._project import NoProjectError

            raise NoProjectError(installed.root)
        return
    read_project_settings(installed.root)


class HauteCommand(click.Command):
    """A ``haute`` command, built with what it needs of the project (``need``).

    Before the command runs, :meth:`invoke` reads the shell's working directory once and
    installs the project :func:`project_for` finds there; a caller that installed one already
    keeps it. A refusal ends at the ``haute`` group in one line, the same for every command
    with the same need.
    """

    def __init__(self, *args: Any, need: ProjectNeed, **kwargs: Any) -> None:
        if need not in PROJECT_NEEDS:
            raise ValueError(f"A command's need is one of {PROJECT_NEEDS}, not {need!r}.")
        super().__init__(*args, **kwargs)
        self.need: ProjectNeed = need

    def invoke(self, ctx: click.Context) -> Any:
        installed = installed_project()
        if installed is None:
            # The CLI is an entry point: the command starts from the shell's folder. The
            # project stays installed on the root context until the command line ends, so the
            # ``haute`` group answers a failure in it (an incident under its ``.haute/``).
            ctx.find_root().with_resource(project_scope(project_for(self.need, Path.cwd())))
        else:
            _installed_meets(self.need, installed)
        return super().invoke(ctx)


class HauteCommandGroup(click.Group):
    """A ``haute`` sub-group (``ci``, ``app``), whose commands are :class:`HauteCommand`."""

    command_class = HauteCommand


def pipeline_file_project(pipeline_file: Path) -> ProjectContext:
    """The project a ``pipeline_file`` command runs in: the one holding the file, or the
    file's folder when no ``haute.toml`` is above it; its settings parsed once, as
    :func:`project_for` parses a found project's."""
    from haute._project_context import project_holding

    context = project_holding(pipeline_file.resolve().parent)
    read_project_settings(context.root)
    return context


def command_settings() -> ProjectSettings | None:
    """The settings of the command's project, read now; ``None`` without a ``haute.toml``."""
    return read_project_settings(current_project().root)


def require_command_settings() -> ProjectSettings:
    """The settings of a ``project`` command's project, whose need guarantees a ``haute.toml``."""
    settings = command_settings()
    if settings is None:
        from haute._project import NoProjectError

        raise NoProjectError(current_project().root)
    return settings


# ---------------------------------------------------------------------------
# Model name resolution — CLI > HAUTE_MODEL_NAME > haute.toml > error
# ---------------------------------------------------------------------------


def resolve_model_name(cli_arg: str | None, settings: ProjectSettings | None) -> str:
    """Resolve the model name for a CLI command.

    Encodes the precedence rule used across every CLI command that accepts
    a model name:

        CLI value  >  HAUTE_MODEL_NAME  >  haute.toml [deploy].model_name  >  error

    Parameters
    ----------
    cli_arg:
        The value supplied on the command line (``--model-name`` flag or
        positional argument).  ``None`` or an empty string means no CLI value
        was given, and a non-empty ``HAUTE_MODEL_NAME`` environment variable
        is used next.
    settings:
        The project's parsed ``haute.toml`` to read ``[deploy].model_name`` from.
        ``None`` means no project config is available.

    Returns
    -------
    str
        The resolved model name.

    Raises
    ------
    ValueError
        When neither *cli_arg* nor ``HAUTE_MODEL_NAME`` gives a name and no usable
        TOML source is available
        — either *toml_path* is ``None``, or the TOML file lacks a
        ``[deploy].model_name`` entry.  The message always names both
        user-facing fixes (``--model-name`` flag or
        ``[deploy].model_name`` in ``haute.toml``).
    """
    if cli_arg is not None and cli_arg != "":
        return cli_arg

    environment_name = os.environ.get("HAUTE_MODEL_NAME")
    if environment_name:
        return environment_name

    if settings is None:
        raise ValueError(
            "model_name is required — pass --model-name on the command line "
            "or run inside a Haute project with [deploy].model_name set in "
            "haute.toml."
        )

    deploy_section = settings.table("deploy")
    if deploy_section is None:
        raise ValueError(
            f"haute.toml at {settings.path} has no [deploy] section. "
            "Add a [deploy] block with model_name, or pass --model-name."
        )

    model_name = deploy_section.get("model_name")
    if not model_name:
        raise ValueError(
            f"haute.toml at {settings.path} has no [deploy].model_name. "
            "Add model_name under [deploy], or pass --model-name."
        )

    return str(model_name)


def _open_browser(url: str) -> None:
    """Open *url* in the default browser.

    Delegates to :func:`webbrowser.open` which already handles platform
    detection internally.  When the browser cannot be launched the URL is
    printed to stdout so the user can paste it themselves — that is the
    only sensible fallback.
    """
    try:
        opened = webbrowser.open(url)
    except Exception as exc:
        click.echo(
            f"Could not open browser ({exc}). Open this URL manually: {url}",
        )
        return
    if not opened:
        click.echo(f"Could not open browser. Open this URL manually: {url}")


def _node_env() -> dict[str, str] | None:
    """Return ``None`` when Node is on PATH, or raise if it's missing.

    Node is required for the dev-mode frontend.  When :func:`shutil.which`
    finds ``node`` nothing extra is needed and ``None`` is returned (the
    caller then inherits the ambient environment).  When Node is absent
    this function fails loudly with a clear install hint rather than
    silently injecting the default MSI path — that silent fallback only
    works on a specific machine layout and hides the real problem (Node
    isn't installed) from the user.
    """
    if shutil.which("node"):
        return None
    msg = (
        "Node.js is required but was not found on PATH. "
        "Install Node.js from https://nodejs.org and restart your terminal."
    )
    raise click.ClickException(msg)


def _npm() -> str:
    """Return the npm executable from PATH, or fail loud if it's missing.

    Same contract as :func:`_node_env`: no hardcoded Windows install path
    fallback.  If :func:`shutil.which` can't find ``npm`` the user gets a
    clear install hint rather than a silent guess at a specific machine
    layout that hides the real problem (npm isn't on PATH).
    """
    found = shutil.which("npm")
    if found:
        return found
    msg = (
        "npm not found on PATH. Install Node.js from https://nodejs.org and restart your terminal."
    )
    raise click.ClickException(msg)


def _find_frontend_dir() -> Path:
    """Walk up from cwd looking for a ``frontend/`` dir with ``package.json``.

    Raises :class:`FileNotFoundError` when no such directory exists anywhere
    in the ancestor chain.  Callers are expected to catch the exception
    when a missing frontend is acceptable (e.g. production mode serves
    built static files).  Making the absence explicit removes the silent
    ``None`` that previously forced every call-site to implement its own
    "dev-vs-prod" check.
    """
    cwd = current_project().root
    for parent in [cwd, *cwd.parents]:
        candidate = parent / "frontend"
        if (candidate / "package.json").exists():
            return candidate
    raise FileNotFoundError(
        f"No frontend/ directory with package.json found in {cwd} or any parent."
    )


# ---------------------------------------------------------------------------
# Transport dispatch helper — shared by ``smoke`` and ``impact`` commands
# ---------------------------------------------------------------------------


class TransportInfo:
    """Result of :func:`resolve_transport` — describes the transport layer."""

    __slots__ = ("kind", "staging_url", "prod_url")

    def __init__(
        self,
        kind: str,
        staging_url: str = "",
        prod_url: str = "",
    ) -> None:
        self.kind = kind
        self.staging_url = staging_url
        self.prod_url = prod_url


def resolve_transport(config: DeployConfig, *, production: bool = True) -> TransportInfo:
    """Determine the transport layer from *config.target*.

    Returns a :class:`TransportInfo` with ``kind`` set to one of:

    - ``"databricks"`` — Databricks Model Serving
    - ``"http"`` — container-based HTTP endpoint, every other target a deploy can go to

    For ``"http"`` targets the ``staging_url`` (and ``prod_url`` when
    available) are populated from ``config.ci``, but for ``azure-container-apps``, whose
    deploy updates the container apps: each app's address is read from Azure and nowhere
    else, production's only with *production*, and an ``endpoint_url`` set for the target is
    refused naming it.  Raises
    :class:`click.ClickException` if the staging URL is required but missing, and
    :class:`~haute.errors.DeployError` for a target no deploy can go to
    (``check_deploy_target``), which a configuration read from ``haute.toml`` never holds.
    """
    from haute.deploy._config import check_deploy_target

    check_deploy_target(config.target)
    if config.target == "databricks":
        return TransportInfo(kind="databricks")
    if config.target == _AZURE_CONTAINER_APPS:
        from haute.deploy._azure_container_apps import app_address

        for table, url in (
            ("[ci.staging]", config.ci.staging_endpoint_url),
            ("[ci.production]", config.ci.production_endpoint_url),
        ):
            if url:
                raise click.ClickException(
                    f"{table} endpoint_url is set, but an {_AZURE_CONTAINER_APPS} project's "
                    "services are the container apps its deploy updates, whose addresses are "
                    "read from Azure: remove the setting from haute.toml."
                )
        return TransportInfo(
            kind="http",
            staging_url=app_address(config, staging=True),
            prod_url=app_address(config, staging=False) if production else "",
        )
    staging_url = config.ci.staging_endpoint_url
    if not staging_url:
        raise click.ClickException(
            "No staging endpoint URL configured. Set [ci.staging] endpoint_url in haute.toml."
        )
    prod_url = config.ci.production_endpoint_url
    return TransportInfo(kind="http", staging_url=staging_url, prod_url=prod_url)


def staging_check_begins(
    deploy_config: DeployConfig, project_root: Path, check: Check, *, scores_staging: bool
) -> str | None:
    """What staging runs as *check* begins, the artefact its pass will be recorded on
    (``haute.deploy._promotion``): None when the endpoint it scores is not the staging the
    production step releases from, or the target's production step builds its own, so
    nothing is recorded. Exits 1 with the refusal when staging cannot be read, or, for the
    impact analysis, runs what the smoke test has not passed."""
    if not scores_staging:
        return None
    from haute.deploy._promotion import staging_under_check
    from haute.errors import DeployError

    try:
        return staging_under_check(deploy_config, project_root, check)
    except DeployError as exc:
        click.echo(f"Error: {exc}", err=True)
        raise SystemExit(1) from exc


def record_check_pass(
    deploy_config: DeployConfig, project_root: Path, checking: str, check: Check
) -> None:
    """Record on staging that *check* passed *checking*, what :func:`staging_check_begins`
    read: the smoke test's pass, which the impact analysis requires, or the impact analysis's,
    which the production step requires. Exits 1 when it cannot be recorded, or when a deploy
    changed staging while the check ran."""
    from haute.deploy._promotion import record_staging_pass
    from haute.errors import DeployError

    try:
        recorded = record_staging_pass(deploy_config, project_root, checking, check)
    except DeployError as exc:
        click.echo(f"Error: {exc}", err=True)
        raise SystemExit(1) from exc
    if not recorded:
        click.echo(
            f"Error: staging no longer runs {checking}, which this check scored: a deploy "
            "changed it meanwhile, so no pass is recorded and production will not take what "
            "it runs now. Run the staging pipeline again.",
            err=True,
        )
        raise SystemExit(1)
    what = "smoke test" if check == "smoke" else "checks"
    click.echo(f"  ✓ Recorded on staging that its {what} passed {checking}")


@dataclass(frozen=True)
class StagedCheck:
    """What ``--staged`` gives a check: the record it takes, and the address it scores the
    recorded artefact at (an Azure revision's own, or a Databricks endpoint's name)."""

    record: ReleaseRecord
    address: str


def _check_failed(exc: Exception) -> NoReturn:
    click.echo(f"Error: {exc}", err=True)
    raise SystemExit(1) from exc


def staged_check(deploy_config: DeployConfig, staged: Path, check: Check) -> StagedCheck:
    """The record *check* takes at *staged* (the staging deploy's for the smoke test, the
    smoke test's for the impact analysis), held to the commit checked out, with staging held
    to it (``haute.deploy._promotion.hold_staging``) and the address to score it at. Exits 1
    in its words for a target that writes no record, a record it does not take, another
    commit, or staging serving anything else."""
    from haute.deploy._config import PROMOTING_TARGETS
    from haute.deploy._promotion import check_address, hold_staging
    from haute.deploy._release_record import TAKES, read_record
    from haute.deploy._utils import checked_out_commit
    from haute.errors import DeployError

    if deploy_config.target not in PROMOTING_TARGETS:
        click.echo(
            f"Error: --staged takes a release record, which a {deploy_config.target} "
            "deploy does not write: only a target whose production step releases what "
            f"staging's checks passed ({', '.join(sorted(PROMOTING_TARGETS))}) hands one on.",
            err=True,
        )
        raise SystemExit(1)
    try:
        record = read_record(
            staged,
            written_by=TAKES["smoked" if check == "smoke" else "checked"],
            target=deploy_config.target,
            model=deploy_config.model_name,
        )
        commit = checked_out_commit(current_project().root)
        if record.commit != commit:
            raise DeployError(
                f"{staged} is a record of commit {record.commit[:12]}, and "
                f"{(commit or 'no commit')[:12]} is checked out: a check runs in the job that "
                "deployed what it checks."
            )
        hold_staging(deploy_config, record)
        address = check_address(deploy_config, record)
    except DeployError as exc:
        _check_failed(exc)
    return StagedCheck(record, address)


def check_passed(
    deploy_config: DeployConfig, record: ReleaseRecord, check: Check, written: Path | None
) -> ReleaseRecord:
    """Once *check* has passed on *record*'s artefact: staging held to it again, then the
    check's own record, which it answers, written to *written* when given. Exits 1, writing
    nothing, when staging changed while the check ran."""
    from haute.deploy._promotion import hold_staging
    from haute.deploy._release_record import passed, write_record
    from haute.errors import DeployError

    try:
        hold_staging(deploy_config, record)
    except DeployError as exc:
        what = "smoke test" if check == "smoke" else "impact analysis"
        click.echo(
            f"Error: staging changed while the {what} ran, so what it scored may not be the "
            f"artefact this run deployed; no record is written. {exc}",
            err=True,
        )
        raise SystemExit(1) from exc
    mine = passed(record, "smoked" if check == "smoke" else "checked")
    if written is not None:
        write_record(written, mine)
        click.echo(f"  ✓ Staging still serves what was checked: wrote {written}")
    return mine
