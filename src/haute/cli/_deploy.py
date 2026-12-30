"""``haute deploy`` command.

Split into three pieces:

* :class:`DeployCliConfig` — the typed bag of CLI-supplied values.
* :func:`handle_deploy` — the pure function that does the work (loads the
  :class:`~haute.deploy._config.DeployConfig`, validates, and deploys).
* :func:`deploy` — the thin ``@click.command`` entry point.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

import click

from haute._ci_environment import missing_credentials_hint
from haute._project import resolve_pipeline_file
from haute._project_context import current_project
from haute._scaffold import BUILD_AND_PUSH_ONLY_TARGETS
from haute._without_uv import ADD_WITHOUT_UV
from haute.cli._helpers import (
    ENDPOINT_SUFFIX_HELP,
    EXPECTED_FAILURES,
    HauteCommand,
    command_settings,
)
from haute.errors import DeployError

if TYPE_CHECKING:
    from haute._project_settings import ProjectSettings
    from haute.deploy._config import DeployConfig
    from haute.deploy._mlflow import DeployResult

# Map of provider-name → env var set by that provider when a job is running.
# Each provider is recognised explicitly so detection is obvious to anyone
# reading the code, and so that individual providers can be enabled/disabled
# without affecting others. The generic ``CI`` variable is checked last as a
# fallback for unknown providers.
#: The targets whose version is an image's tag: the generic container, and a platform whose
#: service the deploy updated to the image.
_IMAGE_TARGETS: frozenset[str] = frozenset({"container", "azure-container-apps"})

_CI_PROVIDER_ENV_VARS: tuple[str, ...] = (
    "GITHUB_ACTIONS",
    "GITLAB_CI",
    "CIRCLECI",
    "TF_BUILD",  # Azure DevOps
    "BUILDKITE",
    "CI",
)


def _detect_ci_env(env: Mapping[str, str]) -> bool:
    """Return ``True`` iff *env* contains a recognised CI marker variable.

    A variable counts as set when its value is non-empty and not obviously
    falsy (``"0"``, ``"false"``). This matches the convention used by the
    major providers (GitHub Actions, GitLab, CircleCI, Azure DevOps,
    Buildkite), each of which sets its marker to a truthy value while a job
    is running.
    """
    falsy = {"", "0", "false", "False", "FALSE", "no", "No", "NO"}
    for var in _CI_PROVIDER_ENV_VARS:
        value = env.get(var)
        if value is not None and value not in falsy:
            return True
    return False


@dataclass
class DeployCliConfig:
    """Parsed CLI inputs for the ``haute deploy`` command.

    Distinct from :class:`haute.deploy._config.DeployConfig` — this is the
    raw shape of command-line arguments; the handle function turns it into
    a fully populated :class:`DeployConfig` via ``from_settings`` or
    ``from_cli_args``.
    """

    pipeline_file: str | None
    model_name: str | None
    endpoint_suffix: str | None
    dry_run: bool
    keep_build: bool = False
    #: The impact analysis's release record of the run to release to production, building
    #: nothing; None for a deploy that builds.
    from_staging: Path | None = None
    #: The release code the record's impact report shows, which the record must carry
    #: (GitLab's production job is given it); None when the step takes none.
    release_code: str | None = None
    #: Where the deploy writes the run's release record: a staging deploy's of what it put
    #: into service, the production step's receipt of what it released.
    record: Path | None = None


def _loaded_config(config: DeployCliConfig, settings: ProjectSettings | None) -> DeployConfig:
    """The deployment ``haute.toml`` describes, else the command line's alone (whose
    pipeline file is resolved here, as it names the model)."""
    from haute.deploy._config import DeployConfig

    if settings is not None:
        return DeployConfig.from_settings(settings)
    resolved = resolve_pipeline_file(
        Path(config.pipeline_file) if config.pipeline_file else current_project().root,
    )
    return DeployConfig.from_cli_args(
        pipeline_file=resolved,
        model_name=resolved.stem if config.model_name is None else config.model_name,
    )


def _with_cli_overrides(config: DeployCliConfig, deploy_config: DeployConfig) -> DeployConfig:
    """*deploy_config* with the command line's values applied and its pipeline file resolved.

    A model name the command line gives empty (``--model-name ""``) is applied too, for
    resolution to refuse by name, never replaced by the file's.
    """
    deploy_config = deploy_config.override(
        pipeline_file=Path(config.pipeline_file) if config.pipeline_file else None,
        model_name=config.model_name,
        endpoint_suffix=config.endpoint_suffix or None,
    )
    pipeline_candidate = (
        Path(config.pipeline_file)
        if config.pipeline_file
        else deploy_config.project_dir or current_project().root
    )
    deploy_config.pipeline_file = resolve_pipeline_file(pipeline_candidate)
    return deploy_config


def _config_failed(exc: Exception, settings: ProjectSettings | None) -> NoReturn:
    """Say a configuration that cannot be loaded in one error line and a hint, and exit 1."""
    click.echo(f"Error: {exc}", err=True)
    if settings is None:
        click.echo(
            "  Run inside a Haute project (cd to one, or run 'haute init'), "
            "or pass --model-name and a pipeline file explicitly.",
            err=True,
        )
    else:
        click.echo(
            f"  Correct {settings.path.name}, or pass the pipeline file explicitly.",
            err=True,
        )
    raise SystemExit(1) from exc


def handle_deploy(config: DeployCliConfig) -> None:
    """Execute ``haute deploy`` with parsed CLI inputs.

    Loads a :class:`haute.deploy._config.DeployConfig` from ``haute.toml``
    when present (preferred — gives access to every deploy option) or
    falls back to :meth:`DeployConfig.from_cli_args` when running
    standalone.  Blocks non-dry-run deploys outside of CI, resolves the
    pipeline, validates, scores test quotes, and finally dispatches to
    the target-specific deploy backend.
    """
    import os

    from haute._workbench_config import WorkbenchConfigError, read_workbench_config
    from haute.deploy._config import resolve_config
    from haute.deploy._validators import left_out_text, quotes_left_out, validate_deploy

    # 0. A workbench project hosts no scoring API: what it releases is the underwriter app.
    try:
        workbench = read_workbench_config(current_project().root).enabled
    except WorkbenchConfigError as exc:
        click.echo(f"Error: {exc}", err=True)
        raise SystemExit(1) from exc
    if workbench:
        click.echo(
            "Error: this project prices in the workbench, which hosts no scoring API. "
            "`haute app build` validates and builds the underwriter app it releases.",
            err=True,
        )
        raise SystemExit(1)

    # 1. Load config — prefer haute.toml when present, else build from CLI. A pipeline
    # file that is not there, or a setting of the wrong type, is one error and a hint.
    settings = command_settings()
    try:
        deploy_config = _loaded_config(config, settings)
    except EXPECTED_FAILURES as exc:
        _config_failed(exc, settings)
    if settings is not None:
        click.echo("  \u2713 Loaded config from haute.toml")

    # Production from staging builds nothing, so there is nothing of it to rehearse or
    # keep and no pipeline file to read; it names its own two services from haute.toml, so
    # it takes no suffix and no other model's name. Each is refused, never dropped.
    if config.from_staging is not None:
        given = {
            "--dry-run": config.dry_run,
            "--endpoint-suffix": config.endpoint_suffix,
            "--model-name": config.model_name is not None,
            "--keep-build": config.keep_build,
            "pipeline file": config.pipeline_file,
        }
        other = next((name for name, value in given.items() if value), None)
        if other is not None:
            click.echo(
                "Error: --from-staging releases to production what the run's checks passed "
                f"and builds nothing, so it takes no {other}.",
                err=True,
            )
            raise SystemExit(1)

    # The staging deploy's release record names what it put into service for the run's
    # checks to take: refused, before anything is resolved, where there is none to write.
    if config.record is not None and config.from_staging is None:
        _refuse_record(config, deploy_config)

    # Block local deploys - production changes must go through CI/CD.
    is_ci = _detect_ci_env(os.environ)
    if not config.dry_run and not is_ci:
        click.echo("Error: Deploys must go through CI/CD.", err=True)
        click.echo("  Use --dry-run to validate locally without deploying.", err=True)
        raise SystemExit(1)

    # A deploy's credentials are checked before any other work, so a missing secret
    # fails in seconds and names every gap at once. A dry run reaches no target.
    if not config.dry_run:
        from haute.deploy import check_credentials
        from haute.deploy._config import _load_env

        _load_env(deploy_config.project_dir or current_project().root)
        try:
            check_credentials(deploy_config)
        except DeployError as exc:
            click.echo(f"  ✗ {exc}", err=True)
            raise SystemExit(1) from exc

    if config.from_staging is not None:
        from haute.deploy import promote_staging

        record_path = config.from_staging
        click.echo(f"\nReleasing pipeline: {deploy_config.model_name}")
        click.echo(f"  From: the release the run's checks passed ({record_path})")
        result = _ship(
            deploy_config.target,
            lambda: promote_staging(
                deploy_config,
                record_path,
                release_code=config.release_code,
                progress=_say_step,
            ),
        )
        if config.record is not None:
            _write_released(record_path, result, config.record)
        return

    # Apply CLI overrides on top of the loaded config, and resolve its pipeline file.
    try:
        deploy_config = _with_cli_overrides(config, deploy_config)
    except EXPECTED_FAILURES as exc:
        _config_failed(exc, settings)

    click.echo(f"\nDeploying pipeline: {deploy_config.model_name}")
    click.echo(f"  Pipeline: {deploy_config.pipeline_file}")
    click.echo(f"  Endpoint: {deploy_config.effective_endpoint_name}")

    # 2. Resolve (parse, prune, detect I/O, collect artifacts, infer schemas)
    try:
        resolved_deploy = resolve_config(deploy_config)
    except EXPECTED_FAILURES as e:
        click.echo(f"  \u2717 Resolution failed: {e}", err=True)
        hint = missing_credentials_hint(e, os.environ)
        if hint:
            click.echo(f"    {hint}", err=True)
        raise SystemExit(1)

    n_kept = len(resolved_deploy.pruned_graph.nodes)
    n_removed = len(resolved_deploy.removed_node_ids)
    click.echo(
        f"  \u2713 Parsed pipeline ({n_kept + n_removed} nodes, "
        f"{len(resolved_deploy.pruned_graph.edges)} edges)"
    )
    click.echo(f"  \u2713 Pruned to output ancestors ({n_kept} nodes)")
    if n_removed:
        click.echo(
            f"  \u2713 Skipped {n_removed} nodes not in scoring path "
            f"({', '.join(resolved_deploy.removed_node_ids)})"
        )
    click.echo(f"  \u2713 Collected {len(resolved_deploy.artifacts)} artifacts")
    click.echo(f"  \u2713 Input node(s): {', '.join(resolved_deploy.input_node_ids)}")
    click.echo(f"  \u2713 Output node: {resolved_deploy.output_node_id}")
    click.echo(f"  \u2713 Inferred input schema ({len(resolved_deploy.input_schema)} columns)")
    click.echo(f"  \u2713 Inferred output schema ({len(resolved_deploy.output_schema)} columns)")
    # A deployment that answers a batch quote by quote still deploys; say why it does.
    request_rows = resolved_deploy.request_rows
    mark = "!" if request_rows.multi_quote == "quote_by_quote" else "\u2713"
    click.echo(f"  {mark} {request_rows.describe()}")

    # 3. Validate
    try:
        tq_results = validate_deploy(resolved_deploy)
    except DeployError as exc:
        click.echo("\n  \u2717 Validation failed:", err=True)
        context = getattr(exc, "context", {})
        structural_errors = context.get("structural_errors") if isinstance(context, dict) else None
        test_quote_errors = context.get("test_quote_errors") if isinstance(context, dict) else None
        details = [*(structural_errors or []), *(test_quote_errors or [])]
        if details:
            for err in details:
                click.echo(f"    - {err}", err=True)
        else:
            click.echo(f"    - {exc}", err=True)
        resolved_deploy.close()
        raise SystemExit(1)
    except BaseException:
        resolved_deploy.close()
        raise
    click.echo("  \u2713 Validation passed")

    # 4. Render the quote results produced by the validation gate.
    if tq_results:
        all_ok = True
        for r in tq_results:
            status_icon = "\u2713" if r["status"] == "ok" else "\u2717"
            click.echo(
                f"  {status_icon} Test quotes: {r['file']:<30s} "
                f"{r['rows']:>3} rows  {r['status']}  ({r['time_ms']}ms)"
            )
            if r["status"] != "ok":
                click.echo(f"      Error: {r['error']}", err=True)
                all_ok = False
        if left_out := quotes_left_out(tq_results):
            click.echo(f"  ! {left_out_text(left_out)}")
        if not all_ok:
            click.echo(
                "\n  \u2717 Test quote scoring failed. Fix errors before deploying.",
                err=True,
            )
            resolved_deploy.close()
            raise SystemExit(1)

    if config.dry_run:
        click.echo("\n  Dry run complete - no model was deployed.")
        resolved_deploy.close()
        return

    # 5. Deploy to target
    def ship() -> DeployResult:
        from haute.deploy import deploy_resolved

        return deploy_resolved(resolved_deploy, progress=_say_step, keep_build=config.keep_build)

    try:
        result = _ship(resolved_deploy.config.target, ship)
    finally:
        resolved_deploy.close()
    if config.record is not None:
        _write_staged(deploy_config, result, config.record)


def _refuse_record(config: DeployCliConfig, deploy_config: DeployConfig) -> None:
    """Exit 1 for a ``--record`` no staging deploy writes: a dry run's, a target's whose
    production step builds its own, or a deploy to anything but the staging endpoint."""
    from haute.deploy._config import PROMOTING_TARGETS

    staging = deploy_config.ci.staging_endpoint_suffix
    why = None
    if config.dry_run:
        why = "a dry run puts nothing into service"
    elif deploy_config.target not in PROMOTING_TARGETS:
        promoting = ", ".join(sorted(PROMOTING_TARGETS))
        why = (
            f"a {deploy_config.target} production step builds its own release, so only a "
            f"target whose production releases what staging's checks passed ({promoting}) "
            "hands a record on"
        )
    elif not staging or config.endpoint_suffix != staging:
        why = (
            f"the record is staging's, and this deploy is not to staging (--endpoint-suffix "
            f"{staging!r}, [ci.staging] endpoint_suffix)"
        )
    if why is not None:
        click.echo(
            f"Error: --record writes the staging deploy's release record, and {why}.", err=True
        )
        raise SystemExit(1)


def _write_released(checked: Path, result: DeployResult, written: Path) -> None:
    """Write the production step's receipt: the impact analysis's record at *checked*,
    released as what *result* put into service."""
    from haute.deploy._release_record import read_record, released, write_record

    if result.artefact is None:
        click.echo("  \u2717 The release named nothing it put into service.", err=True)
        raise SystemExit(1)
    record = read_record(checked, written_by="checked")
    write_record(written, released(record, result.artefact))
    click.echo(f"  \u2713 Recorded the release in {written}")


def _write_staged(deploy_config: DeployConfig, result: DeployResult, written: Path) -> None:
    """Write the staging deploy's release record of what *result* put into service."""
    from haute.deploy._promotion import commit_or_refuse, staged_artefact
    from haute.deploy._release_record import staged, write_record
    from haute.deploy._utils import checked_out_commit

    try:
        artefact = staged_artefact(deploy_config, result)
        commit = commit_or_refuse(checked_out_commit(current_project().root))
    except DeployError as exc:
        click.echo(f"  \u2717 {exc}", err=True)
        raise SystemExit(1) from exc
    record = staged(
        target=deploy_config.target,
        model=deploy_config.model_name,
        commit=commit,
        artefact=artefact,
    )
    write_record(written, record)
    click.echo(f"  \u2713 Recorded what this run deployed to staging in {written}")


def _ship(target: str, ship: Callable[[], DeployResult]) -> DeployResult:
    """Run *ship*, which puts a release on *target*, and word its outcome once: the release
    and where it serves, or the one line a failure is. The steps *ship* takes on the way are
    printed as it takes them (:func:`_say_step`)."""
    try:
        result = ship()
        if target in BUILD_AND_PUSH_ONLY_TARGETS:
            # Build and push only: the image tag is the handoff for a manual update. The
            # push was said as a step.
            click.echo(
                f"\nThe {target} service was not updated: updating it is not "
                f"implemented yet.\nPoint the service at {result.model_uri}"
            )
        else:
            if target in _IMAGE_TARGETS:
                # A container's version is its image's tag, the commit it was built from.
                click.echo(f"  \u2713 Deployed: {result.model_name} at {result.model_version}")
            else:
                click.echo(f"  \u2713 Deployed: {result.model_name} v{result.model_version}")
            if result.endpoint_url and target in _IMAGE_TARGETS:
                # The container app was updated to the image and its new revision serves.
                click.echo(f"\nImage: {result.model_uri}")
                click.echo(f"Serving at:\n  POST {result.endpoint_url}/quote")
            elif result.endpoint_url:
                click.echo(f"\nEndpoint ready:\n  POST {result.endpoint_url}")
            elif target == "container":
                click.echo(f"\nImage: {result.model_uri}")
            elif result.model_uri:
                click.echo("\nDeploy complete. Serve locally with:")
                click.echo(f'  mlflow models serve -m "{result.model_uri}" -p 5001')
        if result.build_dir is not None:
            click.echo(f"\nBuild kept in {result.build_dir}")
        return result
    except ImportError as e:
        click.echo(f"\n  \u2717 Missing dependency: {e}", err=True)
        click.echo(
            "  Install the right extras for your target, e.g.: uv add 'haute[databricks]'; "
            f"{ADD_WITHOUT_UV}",
            err=True,
        )
        raise SystemExit(1)
    except NotImplementedError as e:
        click.echo(f"\n  \u2717 {e}", err=True)
        raise SystemExit(1)
    except DeployError as e:
        click.echo(f"\n  \u2717 Deployment failed: {e}", err=True)
        raise SystemExit(1)


def _say_step(message: str) -> None:
    """Print one step of a deploy as its target takes it. A deploy builds, pushes and
    waits for minutes, and a CI log is where a release is watched: a silent step shows
    neither where a long deploy is nor how far a failed one got. A line the target set
    out (indented, with its own tick) is printed as it is, and a bare one is set under
    the command's own lines."""
    click.echo(message if message.startswith(" ") else f"  \u2026 {message}")


@click.command(cls=HauteCommand, need="project_if_any")
@click.argument("pipeline_file", required=False)
@click.option("--model-name", default=None, help="Override model name from haute.toml.")
@click.option("--dry-run", is_flag=True, help="Validate and score test quotes without deploying.")
@click.option(
    "--keep-build",
    is_flag=True,
    help="Keep this build's directory under .haute_build instead of removing it.",
)
@click.option(
    "--endpoint-suffix",
    default=None,
    help=ENDPOINT_SUFFIX_HELP,
)
@click.option(
    "--from-staging",
    "from_staging",
    type=click.Path(path_type=Path, dir_okay=False),
    default=None,
    metavar="RECORD",
    help=(
        "Release to production, building nothing, the artefact the impact analysis's release "
        "record names (Azure Container Apps and Databricks)."
    ),
)
@click.option(
    "--release-code",
    default=None,
    help="The release code the record's impact report shows, which the record must carry.",
)
@click.option(
    "--record",
    type=click.Path(path_type=Path, dir_okay=False),
    default=None,
    help=(
        "Write the run's release record here: the staging deploy's of what it put into "
        "service, or with --from-staging the receipt of what it released."
    ),
)
def deploy(
    pipeline_file: str | None,
    model_name: str | None,
    endpoint_suffix: str | None,
    dry_run: bool,
    keep_build: bool,
    from_staging: Path | None,
    release_code: str | None,
    record: Path | None,
) -> None:
    """Deploy a pipeline as a live scoring API.

    Reads config from haute.toml + credentials from .env.
    Pipeline file, model name, and target are all optional -
    defaults come from [project] and [deploy] in haute.toml.
    """
    if release_code is not None and from_staging is None:
        raise click.UsageError("--release-code is the code of the release --from-staging takes.")
    config = DeployCliConfig(
        pipeline_file=pipeline_file,
        model_name=model_name,
        endpoint_suffix=endpoint_suffix,
        dry_run=dry_run,
        keep_build=keep_build,
        from_staging=from_staging,
        release_code=release_code,
        record=record,
    )
    handle_deploy(config)
