"""A pricing API on Azure Container Apps: the container app a deploy updates to the image it
pushed, and the address its smoke test and impact analysis call (specs/deploy, Azure
Container Apps).

The app is reached as a workbench project's rollout reaches its own, through
``haute._workbench_rollout``: its ``ContainerAppHost``, signed in by ``azure_sign_in``, a new
revision waited on with ``wait_serving`` and the image before it put back with ``roll_back``.
What differs is the check. The scoring app has no sign-in in front of it and reports no
release, so the new revision is asked for ``/health`` at its own address, which reaches that
revision alone.

Everything that can be refused is refused before the image is built, and every failure is a
:class:`~haute.errors.DeployError`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING

from haute._workbench_config import AppEnvironment, WorkbenchError
from haute._workbench_rollout import (
    CLOCK,
    DIGEST_REFERENCE,
    HEALTH_TIMEOUT_SECONDS,
    POLL_SECONDS,
    PROVISIONED,
    RECOVERY_TIMEOUT_SECONDS,
    ROLLOUT_TIMEOUT_SECONDS,
    AppState,
    Clock,
    ContainerAppHost,
    Fetch,
    HttpAnswer,
    RevisionState,
    RolloutError,
    azure_sign_in,
    fetch,
    revision_suffix,
    roll_back,
    wait_serving,
)
from haute.errors import DeployError

if TYPE_CHECKING:
    from haute.deploy._config import DeployConfig, ResolvedDeploy
    from haute.deploy._mlflow import DeployResult

__all__ = [
    "TARGET",
    "app_address",
    "checked_app",
    "container_app_name",
    "deploy_to_container_app",
    "open_app",
    "update_app",
]

#: The deploy target this module serves.
TARGET = "azure-container-apps"
_TABLE = f"[deploy.{TARGET}]"
#: A name Azure allows a container app: lower-case letters, digits and single hyphens,
#: starting with a letter and ending in a letter or a digit, at most 32 characters.
_APP_NAME = re.compile(r"[a-z](?:[a-z0-9]|-(?=[a-z0-9])){0,31}")
_NAME_RULE = (
    "lower-case letters, digits and single hyphens, starting with a letter and ending in a "
    "letter or a digit, at most 32 characters"
)
_SIGNS_IN = "haute deploy, haute smoke and haute impact reach the container apps on Azure"


@contextmanager
def _deploy_errors() -> Iterator[None]:
    """The host's and the sign-in's failures, said as a deploy's."""
    try:
        yield
    except WorkbenchError as failure:
        raise DeployError(str(failure)) from failure


def container_app_name(config: DeployConfig, *, suffix: str | None = None) -> str:
    """The container app a deploy of *config* updates: ``container_app_name`` followed by
    *suffix*, the deploy's own endpoint suffix when none is given. Refused when the table
    names no resource group or no app, or the name is one Azure does not allow."""
    settings = config.azure_container_apps
    for key, value in (
        ("resource_group", settings.resource_group),
        ("container_app_name", settings.container_app_name),
    ):
        if not value.strip():
            raise DeployError(
                f"{_TABLE} {key} is empty: a deploy updates the container app that table "
                "names, so fill it in in haute.toml."
            )
    added = (config.endpoint_suffix or "") if suffix is None else suffix
    name = settings.container_app_name + added
    if not _APP_NAME.fullmatch(name):
        made_of = f"{_TABLE} container_app_name" + (
            f" followed by the suffix {added!r}" if added else ""
        )
        raise DeployError(
            f"{name!r} is not a name Azure allows a container app ({_NAME_RULE}). It is {made_of}."
        )
    return name


def open_app(config: DeployConfig, app: str) -> ContainerAppHost:
    """The host of the container app *app* in *config*'s resource group, signed in to Azure
    as the environment says (``azure_sign_in``). Refused with no sign-in, and without the
    packages the app is reached with."""
    environment = AppEnvironment(app, config.azure_container_apps.resource_group, app)
    with _deploy_errors():
        sign_in = azure_sign_in(reaching=_SIGNS_IN)
        try:
            from haute._workbench_rollout import AzureContainerApps

            return AzureContainerApps(environment, sign_in)
        except ModuleNotFoundError as missing:
            if not (missing.name or "").startswith("azure"):
                raise
            raise DeployError(
                f"The {TARGET} target updates its container app through Azure's own packages, "
                "which this project does not have: add them with uv add 'haute[azure]'."
            ) from missing


def checked_app(host: ContainerAppHost, app: str) -> AppState:
    """*app*'s state, refused when a deploy could not update it and check it."""
    with _deploy_errors():
        state = host.state()
    if not state.single_revision:
        raise DeployError(
            f"The container app {app} keeps several revisions active: a deploy needs single "
            "revision mode, so two releases never take requests at once."
        )
    if len(state.images) != 1:
        raise DeployError(
            f"The container app {app} runs {len(state.images)} containers: a deploy sets the "
            "one container the pricing API runs in."
        )
    if state.address is None:
        raise DeployError(
            f"The container app {app} takes no requests from outside its Container Apps "
            "environment: the smoke test and the impact analysis call it, so it needs "
            "external ingress."
        )
    return state


def update_app(
    host: ContainerAppHost,
    app: str,
    image: str,
    *,
    say: Callable[[str], None],
    get: Fetch = fetch,
    clock: Clock = CLOCK,
) -> str:
    """Update *app* to *image*, named by digest, and answer the app's address once its new
    revision takes the app's requests and answers ``/health``. A revision that does not is
    replaced by the image the app served before, and the failure says what was done. An app
    whose latest revision already runs *image* is checked and not changed."""
    if not DIGEST_REFERENCE.fullmatch(image):
        raise DeployError(
            f"{image!r} names no image by digest (<repository>@sha256:...): a tag can be "
            "pointed at other bytes, so the container app is updated to the digest the push "
            "recorded."
        )
    state = checked_app(host, app)
    with _deploy_errors():
        previous = state.latest_revision
        latest = host.revision(previous) if previous else None
        deadline = clock.now() + ROLLOUT_TIMEOUT_SECONDS
        host.limit(ROLLOUT_TIMEOUT_SECONDS)
        if (
            latest is not None
            and latest.active
            and latest.provisioning == PROVISIONED
            and latest.image == image
        ):
            say(f"  ✓ {app} already runs {image}: checking it, changing nothing")
            try:
                serving = wait_serving(host, latest.name, deadline, clock, ROLLOUT_TIMEOUT_SECONDS)
                _healthy(get, serving, clock)
            except RolloutError as failure:
                raise DeployError(
                    f"{failure} Nothing was changed: {app} runs as it did."
                ) from failure
            finally:
                host.limit(None)
            return f"https://{state.address}"

        # The image the app served, which a failure puts back: its serving revision's.
        serving_name = (
            state.ready_revision if state.ready_revision in state.active_revisions else None
        )
        kept = host.revision(serving_name).image if serving_name is not None else None
        suffix = revision_suffix(clock)
        try:
            made = host.set_image(image, suffix, max(0.0, deadline - clock.now()))
            say(f"  ✓ Started the revision {made} on {image}")
            started = wait_serving(host, made, deadline, clock, ROLLOUT_TIMEOUT_SECONDS)
            say(f"  ✓ The revision {made} takes {app}'s requests")
            _healthy(get, started, clock)
        except RolloutError as failure:
            # One recovery deadline, from here: the ownership read, the update and the wait.
            recovery = clock.now() + RECOVERY_TIMEOUT_SECONDS
            host.limit(RECOVERY_TIMEOUT_SECONDS)
            try:
                undone = roll_back(host, suffix, previous, kept, recovery, clock, say)
            finally:
                host.limit(None)
            raise DeployError(f"{failure} {undone}") from failure
        host.limit(None)
    say(f"  ✓ The revision {made} answers /health")
    return f"https://{state.address}"


def _healthy(get: Fetch, revision: RevisionState, clock: Clock) -> None:
    """Ask *revision*'s own address, which reaches it alone, for ``/health`` every
    :data:`POLL_SECONDS` until it answers 200 with ``status`` ``ok``, for at most
    :data:`HEALTH_TIMEOUT_SECONDS`. No request starts once the time is spent."""
    if revision.address is None:
        raise RolloutError(
            f"Azure gave the revision {revision.name} no address of its own, so it could not "
            "be asked whether it is healthy."
        )
    url = f"https://{revision.address}/health"
    deadline = clock.now() + HEALTH_TIMEOUT_SECONDS
    last: HttpAnswer | None = None
    while True:
        if clock.now() >= deadline:
            raise RolloutError(
                f"The revision {revision.name} did not answer {url} as a healthy pricing API "
                f"within {HEALTH_TIMEOUT_SECONDS} seconds (last answer: {_said(last)})."
            )
        last = get(url, {})
        if last.status == 200 and _status(last) == "ok":
            return
        clock.sleep(POLL_SECONDS)


def _status(answer: HttpAnswer) -> object:
    try:
        body = json.loads(answer.body)
    except ValueError:
        return None
    return body.get("status") if isinstance(body, dict) else None


def _said(answer: HttpAnswer | None) -> str:
    if answer is None:
        return "no request was sent"
    if answer.status == 0:
        return "no server answered"
    return f"HTTP {answer.status}"


def app_address(config: DeployConfig, *, staging: bool) -> str:
    """The address of *config*'s staging app or its production app, read from Azure, which
    is where a smoke test and an impact analysis call it."""
    suffix = config.ci.staging_endpoint_suffix if staging else ""
    app = container_app_name(config, suffix=suffix)
    state = checked_app(open_app(config, app), app)
    return f"https://{state.address}"


def deploy_to_container_app(
    resolved: ResolvedDeploy,
    progress: Callable[[str], None] | None = None,
    *,
    keep_build: bool = False,
    host: ContainerAppHost | None = None,
    get: Fetch = fetch,
    clock: Clock = CLOCK,
) -> DeployResult:
    """Build and push the scoring image, then update the container app to it by digest
    (:func:`update_app`). The app is read first, so a deploy that could not update it is
    refused before anything is built; *host* stands in for Azure in tests."""
    from haute.deploy._container import _docker_repo_digest, build_and_push_image
    from haute.deploy._mlflow import DeployResult

    config = resolved.config
    say = progress or _silent
    app = container_app_name(config)
    if host is None:
        host = open_app(config, app)
    checked_app(host, app)
    built = build_and_push_image(resolved, progress, keep_build=keep_build)
    address = update_app(
        host, app, _docker_repo_digest(built.image_tag), say=say, get=get, clock=clock
    )
    return DeployResult(
        model_name=built.model_name,
        model_version=built.model_version,
        model_uri=built.image_tag,
        endpoint_url=address,
        build_dir=built.build_dir,
    )


def _silent(_message: str) -> None:
    """A deploy run with no progress callback says nothing as it goes."""
