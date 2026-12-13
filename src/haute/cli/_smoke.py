"""``haute smoke`` command.

Split into:

* :class:`SmokeConfig` — the typed bag of CLI inputs.
* :func:`handle_smoke` — the pure function that does the work.
* :func:`smoke` — the thin ``@click.command`` entry point.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import click

from haute._project_context import current_project
from haute._without_uv import ADD_WITHOUT_UV
from haute.cli._helpers import (
    ENDPOINT_SUFFIX_HELP,
    HauteCommand,
    check_passed,
    endpoint_suffix_refusal,
    record_check_pass,
    require_command_settings,
    resolve_transport,
    staged_check,
    staging_check_begins,
)

if TYPE_CHECKING:
    from haute.deploy._config import DeployConfig


@dataclass
class SmokeConfig:
    """Parsed inputs for the ``haute smoke`` command."""

    endpoint_suffix: str | None
    #: The staging deploy's release record of the run, whose artefact is priced; None to
    #: price the endpoint the settings name.
    staged: Path | None = None
    #: Where the smoke test's own record is written once it has passed (with ``staged``).
    record: Path | None = None


def handle_smoke(config: SmokeConfig) -> None:
    """Run the smoke-test suite against a live serving endpoint.

    Requires an existing ``haute.toml`` — smoke tests are always run
    inside a configured project.  Exits with ``SystemExit(1)`` on any
    failure (missing config, missing test quotes, endpoint error).
    """
    from haute.deploy._config import DeployConfig

    deploy_config = DeployConfig.from_settings(require_command_settings())
    if config.endpoint_suffix and deploy_config.target != "databricks":
        click.echo(endpoint_suffix_refusal(deploy_config.target), err=True)
        raise SystemExit(1)
    click.echo("  \u2713 Loaded config from haute.toml")
    if config.staged is not None:
        _smoke_staged(deploy_config, config.staged, config.record)
        return
    # Staging is the endpoint the production step releases from: Databricks' named with its
    # staging suffix, and a container app's, whose address the transport reads from Azure.
    scores_staging = deploy_config.target != "databricks" or (
        config.endpoint_suffix is not None
        and config.endpoint_suffix == deploy_config.ci.staging_endpoint_suffix
    )
    staged = deploy_config
    if config.endpoint_suffix:
        deploy_config = deploy_config.override(endpoint_suffix=config.endpoint_suffix)

    endpoint_name = deploy_config.effective_endpoint_name
    tq_dir = deploy_config.test_quotes_dir

    if tq_dir is None or not tq_dir.is_dir():
        click.echo(f"Error: No test quotes directory found (resolved: {tq_dir}).", err=True)
        raise SystemExit(1)

    from haute.deploy._config import test_quote_files

    json_files = test_quote_files(tq_dir)
    if not json_files:
        click.echo(f"Error: No test quotes in {tq_dir}.", err=True)
        raise SystemExit(1)

    click.echo(f"Smoke testing endpoint: {endpoint_name}")
    click.echo(f"  Target: {deploy_config.target}")

    # The smoke test calls staging alone, so production's address is not read.
    transport = resolve_transport(deploy_config, production=False)
    # Where the production step releases what staging runs, what is smoked is read first and
    # its pass recorded on it after, which the impact analysis requires.
    checking = staging_check_begins(
        staged, current_project().root, "smoke", scores_staging=scores_staging
    )

    all_ok = True

    if transport.kind == "databricks":
        if not endpoint_name:
            click.echo(
                "Error: No endpoint name configured. Set endpoint_name in the [deploy] "
                "table of haute.toml, or pass --endpoint-suffix to test the staging endpoint.",
                err=True,
            )
            raise SystemExit(1)
        all_ok = _smoke_databricks(endpoint_name, json_files)
    else:
        all_ok = _smoke_http(transport.staging_url, json_files)

    if not all_ok:
        click.echo("\n  \u2717 Smoke test failed.", err=True)
        raise SystemExit(1)

    click.echo("\n  \u2713 All smoke tests passed.")
    if checking is not None:
        record_check_pass(staged, current_project().root, checking, "smoke")


def _test_quote_files(deploy_config: DeployConfig) -> list[Path]:
    """The project's test-quote files, exiting 1 when there are none to send."""
    from haute.deploy._config import test_quote_files

    tq_dir = deploy_config.test_quotes_dir
    if tq_dir is None or not tq_dir.is_dir():
        click.echo(f"Error: No test quotes directory found (resolved: {tq_dir}).", err=True)
        raise SystemExit(1)
    json_files = test_quote_files(tq_dir)
    if not json_files:
        click.echo(f"Error: No test quotes in {tq_dir}.", err=True)
        raise SystemExit(1)
    return json_files


def _smoke_staged(deploy_config: DeployConfig, staged: Path, written: Path | None) -> None:
    """Price the test quotes against the artefact the staging deploy's record *staged*
    names, staging held to it before and after (specs/deploy, Production releases what the
    approved run checked): an Azure app's recorded revision at its own address, a Databricks
    endpoint by the name the record gives. Writes the smoke test's record to *written* once
    every quote has passed and staging still serves that artefact."""
    json_files = _test_quote_files(deploy_config)
    checked = staged_check(deploy_config, staged, "smoke")
    click.echo(f"Smoke testing what this run deployed: {checked.address}")
    click.echo(f"  Target: {deploy_config.target}")
    if deploy_config.target == "databricks":
        all_ok = _smoke_databricks(checked.address, json_files)
    else:
        all_ok = _smoke_http(checked.address, json_files)
    if not all_ok:
        click.echo("\n  \u2717 Smoke test failed.", err=True)
        raise SystemExit(1)
    click.echo("\n  \u2713 All smoke tests passed.")
    check_passed(deploy_config, checked.record, "smoke", written)


@click.command(cls=HauteCommand, need="project")
@click.option(
    "--endpoint-suffix",
    default=None,
    help=ENDPOINT_SUFFIX_HELP,
)
@click.option(
    "--staged",
    type=click.Path(path_type=Path, dir_okay=False),
    default=None,
    help="The staging deploy's release record of this run: price the artefact it names.",
)
@click.option(
    "--record",
    type=click.Path(path_type=Path, dir_okay=False),
    default=None,
    help="Write the smoke test's release record here once it has passed (with --staged).",
)
def smoke(endpoint_suffix: str | None, staged: Path | None, record: Path | None) -> None:
    """Score test quotes against a live serving endpoint.

    Sends each test quote JSON file as an HTTP request to the deployed
    endpoint and validates the response. Used after staging deploys to
    verify the endpoint is functional.
    """
    if record is not None and staged is None:
        raise click.UsageError("--record writes the smoke test's record of --staged's artefact.")
    if staged is not None and endpoint_suffix is not None:
        raise click.UsageError(
            "--staged prices the endpoint its record names: drop --endpoint-suffix."
        )
    handle_smoke(SmokeConfig(endpoint_suffix=endpoint_suffix, staged=staged, record=record))


def _smoke_databricks(endpoint_name: str, json_files: list[Path]) -> bool:
    """Run smoke tests against a Databricks Model Serving endpoint."""

    try:
        from databricks.sdk import WorkspaceClient  # noqa: F401 - the SDK must be installed
    except ModuleNotFoundError as exc:
        if not (exc.name or "").startswith("databricks"):
            click.echo(
                "Error: installed databricks-sdk is incomplete or incompatible. "
                f"Upgrade with: uv add --upgrade databricks-sdk; {ADD_WITHOUT_UV}",
                err=True,
            )
            raise SystemExit(1)
        click.echo(
            "Error: databricks-sdk not installed. Install with: uv add 'haute[databricks]'; "
            f"{ADD_WITHOUT_UV}",
            err=True,
        )
        raise SystemExit(1)
    except ImportError:
        click.echo(
            "Error: installed databricks-sdk is incomplete or incompatible. "
            f"Upgrade with: uv add --upgrade databricks-sdk; {ADD_WITHOUT_UV}",
            err=True,
        )
        raise SystemExit(1)
    try:
        from databricks.sdk.errors import NotFound
    except ImportError:
        click.echo(
            "Error: installed databricks-sdk is too old for endpoint readiness checks. "
            f"Upgrade with: uv add --upgrade databricks-sdk; {ADD_WITHOUT_UV}",
            err=True,
        )
        raise SystemExit(1)

    from haute.deploy._config import _load_env
    from haute.deploy._databricks_serving import (
        ServingEndpointError,
        refusal_reason,
        serving_workspace_client,
        wait_for_endpoint,
    )

    _load_env(current_project().root)

    # The endpoint is reached with the serving pair, as deploy reaches it. A deploy
    # returns once its endpoint serves, so this wait is short unless another update
    # is under way; a failed update fails here with Databricks' reason.
    click.echo(f"  \u2026 Waiting for endpoint '{endpoint_name}' to be ready...")
    try:
        ws = serving_workspace_client()
        wait_for_endpoint(
            ws, endpoint_name, progress=lambda message: click.echo(f"  \u2026 {message}")
        )
    except ServingEndpointError as exc:
        click.echo(f"  \u2717 {exc}", err=True)
        raise SystemExit(1) from exc
    except NotFound as exc:
        click.echo(
            f"  \u2717 Endpoint '{endpoint_name}' does not exist ({exc}): `haute deploy` "
            "creates it.",
            err=True,
        )
        raise SystemExit(1) from exc
    except Exception as exc:
        raise click.ClickException(
            f"Could not check Databricks endpoint '{endpoint_name}': {refusal_reason(exc)}"
        ) from exc
    click.echo("  \u2713 Endpoint ready")

    def price(record: dict[str, Any]) -> list[Any]:
        # The quote as it was sent: the model takes a request as its quotes (specs/deploy).
        response = ws.serving_endpoints.query(name=endpoint_name, inputs=[record])
        predictions = response.predictions
        if predictions is None:
            raise ValueError("Endpoint returned no predictions")
        return predictions if isinstance(predictions, list) else [predictions]

    return _smoke_files(json_files, price)


def _smoke_http(endpoint_url: str, json_files: list[Path]) -> bool:
    """Run smoke tests against an HTTP endpoint (container target)."""
    import json
    import urllib.request

    from haute.deploy._impact import score_http_endpoint_batched
    from haute.deploy._utils import checked_out_commit

    health_url = endpoint_url.rstrip("/") + "/health"

    # Check health first
    click.echo(f"  \u2026 Checking health: {health_url}")
    try:
        req = urllib.request.Request(health_url, method="GET")
        with urllib.request.urlopen(req, timeout=30) as resp:
            health = json.loads(resp.read().decode("utf-8"))
        click.echo(f"  \u2713 Health: {health.get('status', 'ok')}")
    except Exception as exc:
        click.echo(f"  \u2717 Health check failed: {exc}", err=True)
        return False

    checked_out = checked_out_commit(current_project().root)
    other = _other_build(health, checked_out, endpoint_url)
    if other is not None:
        click.echo(f"  \u2717 {other}", err=True)
        return False
    assert checked_out is not None
    click.echo(f"  \u2713 The service runs this commit's build ({checked_out[:12]})")

    def price(record: dict[str, Any]) -> list[Any]:
        return score_http_endpoint_batched(endpoint_url, [record], batch_size=1)

    return _smoke_files(json_files, price)


def _other_build(health: object, checked_out: str | None, endpoint_url: str) -> str | None:
    """Why the service whose ``/health`` answered *health* is not the build of
    *checked_out*, the commit checked out, or None when it is that build.

    A target whose deploy starts nothing (the plain ``container`` target) is answered by the
    release before until IT runs the new image, and quotes priced there would check the
    wrong release. The image names the commit it was built from, in full, so the two are
    equal or they are not; an image naming none was built before images named one, or
    outside a checkout, and is not this build either."""
    if checked_out is None:
        return (
            "git names no commit here, so the smoke test cannot tell which build should "
            "answer: run it in a clone of the project with a commit checked out."
        )
    served = health.get("commit") if isinstance(health, dict) else None
    restart = (
        "Start the image this commit's deploy pushed, then run this job again: the quotes "
        "were not sent."
    )
    if not isinstance(served, str) or not served:
        return (
            f"The service at {endpoint_url} names no commit in /health, so it is not the "
            f"build of {checked_out[:12]}, the commit checked out: its image was built "
            f"before Haute's images named their commit, or outside a git checkout. {restart}"
        )
    if served != checked_out:
        return (
            f"The service at {endpoint_url} runs the build of commit {served[:12]}, not "
            f"{checked_out[:12]}, the commit checked out. {restart}"
        )
    return None


def _smoke_files(json_files: list[Path], price: Callable[[dict[str, Any]], list[Any]]) -> bool:
    """Price every file's test quotes, each a request of its own, and check their expected
    outputs as deploy does; report each file, and whether every one passed."""
    from haute.deploy._validators import price_test_quotes_live

    all_ok = True
    for jf in json_files:
        try:
            result = price_test_quotes_live(jf, price)
        except (OSError, ValueError) as exc:
            click.echo(f"  \u2717 {jf.name}: {exc}", err=True)
            all_ok = False
            continue
        for error in result.errors:
            click.echo(f"  \u2717 {jf.name}: {error}", err=True)
        if result.errors:
            all_ok = False
            continue
        click.echo(
            f"  \u2713 {jf.name}: {result.priced} quote(s) priced, {result.checked} checked "
            "against expected outputs"
        )
    return all_ok
