"""A pricing API on Azure Container Apps: the container app a deploy updates to the image it
pushed, and the address its smoke test and impact analysis call (specs/deploy, Azure
Container Apps).

The app is reached as a workbench project's rollout reaches its own, through
``haute._workbench_rollout``: its ``ContainerAppHost``, signed in by ``azure_sign_in``, a new
revision waited on with ``wait_serving`` and the image before it put back with ``roll_back``.
What differs is the check. The scoring app has no sign-in in front of it and reports no
release, so the new revision is asked for ``/health`` at its own address, which reaches that
revision alone.

The release that answers is recorded on the app as the rollout records its own (the image
by digest, its version and its commit, as Azure tags). Production takes the image the run's
impact analysis checked from its release record: :func:`promote_to_container_app` builds
nothing, so the image the smoke test and the impact analysis checked is the one released.

Everything that can be refused is refused before the image is built, and every failure is a
:class:`~haute.errors.DeployError`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from haute._workbench_config import AppEnvironment, WorkbenchError
from haute._workbench_rollout import (
    CLOCK,
    DIGEST_REFERENCE,
    HEALTH_TIMEOUT_SECONDS,
    POLL_SECONDS,
    PROVISIONED,
    RECORD_TAGS,
    RECOVERY_TIMEOUT_SECONDS,
    ROLLOUT_TIMEOUT_SECONDS,
    TAG_LIMIT,
    TAG_VALUE_LIMIT,
    AppState,
    Clock,
    ContainerAppHost,
    Fetch,
    HttpAnswer,
    Recorded,
    RevisionState,
    RolloutError,
    azure_sign_in,
    fetch,
    revision_suffix,
    roll_back,
    wait_serving,
)
from haute.deploy._promotion import STAGING, commit_or_refuse, not_behind
from haute.deploy._utils import checked_out_commit
from haute.errors import DeployError

if TYPE_CHECKING:
    from haute.deploy._config import DeployConfig, ResolvedDeploy
    from haute.deploy._mlflow import DeployResult
    from haute.deploy._release_record import ReleaseRecord

__all__ = [
    "TARGET",
    "app_address",
    "checked_app",
    "container_app_name",
    "deploy_to_container_app",
    "open_app",
    "promote_to_container_app",
    "revision_address",
    "runs_record",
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


def _record_fits(state: AppState, app: str, length: int) -> None:
    """Refuse an app, or an image reference *length* characters long, whose release could
    not be recorded, before anything is built or changed: found after the update, the app
    would run an image its record does not name."""
    if length > TAG_VALUE_LIMIT:
        raise DeployError(
            f"The image reference is {length} characters, past the {TAG_VALUE_LIMIT} an "
            "Azure tag holds, so the release could not be recorded on the container app: use "
            "a shorter registry path."
        )
    needed = set(RECORD_TAGS.values())
    if len(state.tag_names | needed) > TAG_LIMIT:
        raise DeployError(
            f"The container app {app} has {len(state.tag_names)} Azure tags, and a deploy "
            f"records its release in {len(needed)} of the {TAG_LIMIT} Azure allows: remove "
            "some."
        )


def _registry(reference: str) -> str:
    """The registry an image *reference*, or a ``[deploy.container] registry``, names: its
    host, the part before the first ``/``, as a container app names the registries it may
    pull from."""
    return reference.split("/", 1)[0].lower()


def _can_pull(state: AppState, app: str, registry: str, config: DeployConfig) -> None:
    """Refuse an app that holds no settings for *registry*, the registry of the image it is
    about to be given, before anything is built or changed.

    Azure refuses such an update only once the image is built and pushed, and the deploy
    then waits on putting back whatever the app ran: ten minutes on a first deploy, whose
    placeholder never serves. This reads that the registry is set on the app. It cannot
    read whether the identity or password set there may pull, which Azure still answers
    at the update (``UNAUTHORIZED``)."""
    if registry in state.registries:
        return
    group = config.azure_container_apps.resource_group
    raise DeployError(
        f"The container app {app} has no registry {registry} set on it, so it could not "
        "pull the image a deploy gives it. Ask IT to let the app pull from the registry: "
        "give the app's identity the AcrPull role on it, then run az containerapp registry "
        f"set --name {app} --resource-group {group} --server {registry} --identity system."
    )


def _record(
    host: ContainerAppHost,
    app: str,
    ours: str,
    recorded: Recorded,
    say: Callable[[str], None],
) -> None:
    """Record the release on *app* while *ours*, the revision checked, is still its latest:
    the record says what the app runs (the image by digest, its version and commit). A
    record already there is left. A refusal of Azure's undoes nothing, since the revision
    serves; a re-run of the deploy builds an image of its own (each build stamps its time
    into the image), puts it into service and records it."""
    try:
        state = host.state()
        if state.latest_revision != ours:
            raise DeployError(
                f"Another change made {state.latest_revision} the container app {app}'s "
                "latest revision before the release was recorded: nothing was recorded or "
                "undone."
            )
        if state.recorded == recorded:
            return
        host.record(recorded)
    except RolloutError as failure:
        raise DeployError(
            f"{failure} {app} runs {recorded.image}, but that is not recorded on it. Run the "
            "deploy again, which builds an image of its own, puts it into service and records "
            "it."
        ) from failure
    say(f"  ✓ Recorded release {recorded.release} on {app}")


class Updated(NamedTuple):
    """An app updated and checked: its address, and the revision that serves the image."""

    address: str
    revision: str


def update_app(
    host: ContainerAppHost,
    app: str,
    image: str,
    *,
    release: str,
    commit: str,
    say: Callable[[str], None],
    get: Fetch = fetch,
    clock: Clock = CLOCK,
) -> Updated:
    """Update *app* to *image*, named by digest, record the release on it (*image*, its
    version *release* and *commit*) and answer the app's address and the revision that
    serves it, once its new revision takes the app's requests and answers ``/health``. A
    revision that does not is replaced by the image the app served before, nothing is
    recorded, and the failure says what was done. An app whose latest revision already runs
    *image* is checked and not changed."""
    if not DIGEST_REFERENCE.fullmatch(image):
        raise DeployError(
            f"{image!r} names no image by digest (<repository>@sha256:...): a tag can be "
            "pointed at other bytes, so the container app is updated to the digest the push "
            "recorded."
        )
    state = checked_app(host, app)
    _record_fits(state, app, len(image))
    recorded = Recorded(image, release, commit)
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
            _record(host, app, latest.name, recorded, say)
            return Updated(f"https://{state.address}", latest.name)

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
    _record(host, app, made, recorded, say)
    return Updated(f"https://{state.address}", made)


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
    """Build and push the scoring image, then update the container app to it by digest and
    record the release on the app (:func:`update_app`). The app is read first, so a deploy
    that could not update it or record its release is refused before anything is built;
    *host* stands in for Azure in tests."""
    from haute.deploy._container import _docker_repo_digest, build_and_push_image
    from haute.deploy._mlflow import DeployResult
    from haute.deploy._release_record import AppImage

    config = resolved.config
    say = progress or _silent
    app = container_app_name(config)
    commit = commit_or_refuse(checked_out_commit(resolved.project_root))
    if host is None:
        host = open_app(config, app)
    repository = f"{config.container.registry.rstrip('/')}/{config.model_name}"
    state = checked_app(host, app)
    # A digest reference is the repository, "@sha256:" and 64 hexadecimal digits.
    _record_fits(state, app, len(repository) + len("@sha256:") + 64)
    _can_pull(state, app, _registry(repository), config)
    built = build_and_push_image(resolved, progress, keep_build=keep_build)
    image = _docker_repo_digest(built.image_tag)
    updated = update_app(
        host,
        app,
        image,
        release=built.model_version,
        commit=commit,
        say=say,
        get=get,
        clock=clock,
    )
    return DeployResult(
        model_name=built.model_name,
        model_version=built.model_version,
        model_uri=built.image_tag,
        endpoint_url=updated.address,
        build_dir=built.build_dir,
        artefact=AppImage(
            app=app, image=image, version=built.model_version, revision=updated.revision
        ),
    )


def _staging_app(config: DeployConfig) -> str:
    """The staging app's name, refused when there is no staging suffix to name it with."""
    suffix = config.ci.staging_endpoint_suffix
    if not suffix:
        raise DeployError(
            "[ci.staging] endpoint_suffix is empty, so staging and production are one "
            "container app: there is no staging app to take the image from."
        )
    return container_app_name(config, suffix=suffix)


def _repository(reference: str) -> str:
    """The repository *reference*, an image by digest or by tag, is of, in lower case."""
    name = reference.split("@", 1)[0]
    folder, slash, last = name.rpartition("/")
    return f"{folder}{slash}{last.split(':', 1)[0]}".lower()


#: The repositories of Microsoft's sample images, one of which the setup puts on an app before
#: its first release (docs/deployment/targets/azure.md: ``mcr.microsoft.com/k8se/quickstart``;
#: Azure's portal offers the other): an app serving one with no record runs nothing recorded.
PLACEHOLDER_REPOSITORIES = frozenset(
    {"mcr.microsoft.com/k8se/quickstart", "mcr.microsoft.com/azuredocs/containerapps-helloworld"}
)
#: The placeholder the refusal of an unrecorded image names, the one the setup uses.
PLACEHOLDER_IMAGE = "mcr.microsoft.com/k8se/quickstart:latest"


def _record_describes(host: ContainerAppHost, state: AppState, app: str, image: str) -> None:
    """Refuse, changing nothing, when *app* serves an image other than *image*, the one being
    released, that its record does not name, or, with no record, any image but Microsoft's
    sample one (:data:`PLACEHOLDER_REPOSITORIES`). A record is written once its release
    serves (:func:`_record`), so a release whose record could not be written leaves the app
    serving it under the record of the release before, or under none, and that record's
    commit would let an older run back in (specs/deploy, Never behind what production runs).
    An image without a record is a release until it is known to be the placeholder: a
    repository other than the released image's proves nothing, since a project may move its
    images. The production step that released it, run again, changes nothing and records it,
    so *image* being the one served passes."""
    serving_name = state.ready_revision if state.ready_revision in state.active_revisions else None
    if serving_name is None:
        return
    with _deploy_errors():
        serving = host.revision(serving_name).image
    if serving is None or serving == image:
        return
    if state.recorded is not None:
        if serving == state.recorded.image:
            return
        named = f"which its record does not name (it names {state.recorded.image})"
        otherwise = ""
    elif _repository(serving) in PLACEHOLDER_REPOSITORIES:
        return
    else:
        named = "which no record on it names"
        otherwise = (
            f" If it is not a release of this project, put Microsoft's sample image "
            f"({PLACEHOLDER_IMAGE}) on the app first, as its setup does."
        )
    raise DeployError(
        f"The container app {app} serves {serving}, {named}: a release put it into service "
        "and could not record itself, so whether this run is behind it cannot be told. Run the "
        "production step that released it again, which records it, then release this run."
        f"{otherwise} Nothing was changed."
    )


def promote_to_container_app(
    config: DeployConfig,
    project_root: Path,
    record: ReleaseRecord,
    progress: Callable[[str], None] | None = None,
    *,
    host: ContainerAppHost | None = None,
    get: Fetch = fetch,
    clock: Clock = CLOCK,
) -> DeployResult:
    """Release the image the impact analysis's *record* names to the production app,
    building nothing and whatever staging runs now: the image the run's checks passed and its
    approver approved is the one released.

    The record's commit is held to the commit checked out in *project_root*; the production
    app is checked, and refused when it cannot pull from the image's registry, before it
    changes. *host* stands in for Azure in tests."""
    from haute.deploy._mlflow import DeployResult
    from haute.deploy._release_record import AppImage

    say = progress or _silent
    _staging_app(config)
    _, image, _ = _recorded_image(record)
    assert isinstance(record.staging, AppImage)
    release = record.staging.version
    commit = commit_or_refuse(checked_out_commit(project_root))
    if record.commit != commit:
        raise DeployError(
            f"The release record is of commit {record.commit[:12]}, and {commit[:12]} is "
            "checked out: production is released from the commit its run checked."
        )
    app = container_app_name(config, suffix="")
    if host is None:
        host = open_app(config, app)
    state = checked_app(host, app)
    _record_describes(host, state, app, image)
    not_behind(
        commit,
        () if state.recorded is None else (state.recorded.commit,),
        project_root,
        untag=f"the {RECORD_TAGS['commit']} tag from the container app {app}",
    )
    _record_fits(state, app, len(image))
    # The registry the checked image is in, which is where production pulls it from.
    _can_pull(state, app, _registry(image), config)
    say(f"  \u2713 The run checked {image} for commit {commit[:12]}")
    updated = update_app(
        host,
        app,
        image,
        release=release,
        commit=commit,
        say=say,
        get=get,
        clock=clock,
    )
    return DeployResult(
        model_name=config.model_name,
        model_version=release,
        model_uri=image,
        endpoint_url=updated.address,
        artefact=AppImage(app=app, image=image, version=release, revision=updated.revision),
    )


def _recorded_image(record: ReleaseRecord) -> tuple[str, str, str]:
    """The record's staging app, image and revision; refused for a record of another
    target's artefact."""
    from haute.deploy._release_record import AppImage

    staged = record.staging
    if not isinstance(staged, AppImage):
        raise DeployError(
            f"The release record names a model version, not an image on a container app: it "
            f"is a record of a {record.target} release."
        )
    return staged.app, staged.image, staged.revision


def runs_record(record: ReleaseRecord, *, host: ContainerAppHost) -> None:
    """Refuse unless the record's app runs exactly what the record names: its latest
    revision the recorded one, active, provisioned and on the recorded image. *host* is the
    record's app's."""
    app, image, revision = _recorded_image(record)
    state = checked_app(host, app)
    if state.latest_revision != revision:
        raise DeployError(
            f"{STAGING} ({app}) no longer runs the revision {revision} this run deployed: "
            f"{state.latest_revision or 'no revision'} is its latest now, so another deploy "
            "changed it. Start a new run to deploy and check staging again."
        )
    with _deploy_errors():
        latest = host.revision(revision)
    if not (latest.active and latest.provisioning == PROVISIONED and latest.image == image):
        raise DeployError(
            f"The revision {revision} of {STAGING} ({app}) is not serving the image this run "
            f"deployed (active: {latest.active}, provisioning: {latest.provisioning or 'none'}, "
            f"image: {latest.image}): start a new run to deploy and check staging again."
        )


def revision_address(record: ReleaseRecord, *, host: ContainerAppHost) -> str:
    """The recorded revision's own address, read from that revision, which reaches it
    alone: never the app's, which can still route to the revision before while traffic
    moves. Refused when Azure gives the revision none."""
    app, _, revision = _recorded_image(record)
    with _deploy_errors():
        address = host.revision(revision).address
    if address is None:
        raise DeployError(
            f"Azure gives the revision {revision} of {app} no address of its own, so a check "
            "cannot reach it alone."
        )
    return f"https://{address}"


def _silent(_message: str) -> None:
    """A deploy run with no progress callback says nothing as it goes."""
