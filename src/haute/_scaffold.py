"""Scaffold templates for ``haute init``.

Each function returns a string for a specific file, parameterised by
project name, deploy target, and CI provider.
"""

from __future__ import annotations

import re
import textwrap
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from haute._workbench_config import StoreEnvironment

from haute._project_python import DEFAULT_PYTHON, container_base_image
from haute._scaffold_files import PRE_COMMIT_HOOK, REQUIREMENTS_LOCK_FILE
from haute._workbench_folder import folder_files
from haute._workbench_form import blank_form
from haute.deploy._config import DEFAULT_STAGING_ENDPOINT_SUFFIX, DEFAULT_TEST_QUOTES_DIR

# ── Per-target configuration ─────────────────────────────────────────
#
# Central registry of every deploy target ``haute init`` offers.  Each entry carries:
#   label        – human-readable name for .env.example header
#   env_body     – literal body appended after the .env.example header
#   secrets      – ordered list of CI secret / env-var names
#   toml_section – callable(name) -> TOML string for [deploy.*] block
#   registry_login – a container-based target's shell command that pipes its
#                  credential to `docker login "$registry"` (_registry_login_script)

_TargetConfig = dict[str, str | list[str] | Callable[[str], str]]

TARGETS: dict[str, _TargetConfig] = {
    "databricks": {
        "label": "Databricks",
        "env_body": """
# Data access credentials — SQL warehouse reads and writes, workspace browsing
DATABRICKS_HOST=https://adb-1234567890123456.12.azuredatabricks.net
DATABRICKS_TOKEN=your_databricks_token_here

# MLflow credentials — experiment tracking, the model registry, loading logged
# models, and deploy's model registration. MLflow never uses the data access
# pair above; copy its values here if one token's scopes cover both.
# (Alternatively set MLFLOW_TRACKING_URI=databricks://<profile> to use a profile.)
DATABRICKS_MLFLOW_HOST=https://adb-1234567890123456.12.azuredatabricks.net
DATABRICKS_MLFLOW_TOKEN=your_databricks_mlflow_token_here

# Production serving endpoint credentials
DATABRICKS_RATING_HOST=https://adb-1234567890123456.12.azuredatabricks.net
DATABRICKS_RATING_TOKEN=your_databricks_token_here
""",
        "secrets": [
            "DATABRICKS_MLFLOW_HOST",
            "DATABRICKS_MLFLOW_TOKEN",
            "DATABRICKS_RATING_HOST",
            "DATABRICKS_RATING_TOKEN",
        ],
        "toml_section": lambda name: (
            f"""\
[deploy.databricks]
experiment_name = "/Shared/haute/{name}"
catalog = "main"
schema = "pricing"
serving_workload_size = "Small"
serving_scale_to_zero = true
"""
        ),
    },
    "container": {
        "label": "Container registry",
        "env_body": """
# The registry account CI pushes the image with: its user name
DOCKER_USERNAME=
# That account's password or access token
DOCKER_PASSWORD=
""",
        "secrets": [
            "DOCKER_USERNAME",
            "DOCKER_PASSWORD",
        ],
        "registry_login": (
            "printf '%s' \"$DOCKER_PASSWORD\""
            ' | docker login "$registry" --username "$DOCKER_USERNAME" --password-stdin'
        ),
        "toml_section": lambda name: (
            """\
[deploy.container]
registry = ""
base_image = "python:3.11.9-slim"
"""
        ),
    },
    "azure-container-apps": {
        "label": "Azure Container Apps",
        "env_body": """
# The Azure subscription holding the container registry and the app
AZURE_SUBSCRIPTION_ID=
# The Microsoft Entra tenant the service principal belongs to
AZURE_TENANT_ID=
# The service principal CI signs in as: its application (client) id
AZURE_CLIENT_ID=
# That service principal's client secret
AZURE_CLIENT_SECRET=
""",
        "secrets": [
            "AZURE_SUBSCRIPTION_ID",
            "AZURE_TENANT_ID",
            "AZURE_CLIENT_ID",
            "AZURE_CLIENT_SECRET",
        ],
        # The service principal logs in to the Azure Container Registry: it needs AcrPush.
        "registry_login": (
            "printf '%s' \"$AZURE_CLIENT_SECRET\""
            ' | docker login "$registry" --username "$AZURE_CLIENT_ID" --password-stdin'
        ),
        "toml_section": lambda name: (
            f"""\
[deploy.container]
registry = ""
base_image = "python:3.11.9-slim"

# A deploy updates the container app this table names to the image it pushed, then
# waits until the new revision serves. Staging's app is this name followed by
# [ci.staging] endpoint_suffix.
[deploy.azure-container-apps]
resource_group = ""
container_app_name = "{name}"
"""
        ),
    },
    "aws-ecs": {
        "label": "AWS ECS",
        "env_body": """
# The IAM user CI deploys as: its access key and secret
AWS_ACCESS_KEY_ID=
AWS_SECRET_ACCESS_KEY=
# The region the registry and the service are in
AWS_DEFAULT_REGION=eu-west-1
""",
        "secrets": [
            "AWS_ACCESS_KEY_ID",
            "AWS_SECRET_ACCESS_KEY",
            "AWS_DEFAULT_REGION",
        ],
        # An ECR password lasts 12 hours, so each login fetches one with the AWS keys,
        # through the AWS CLI v1 that uvx runs.
        "registry_login": (
            'uvx --from "awscli>=1.18,<2" aws ecr get-login-password --region "$AWS_DEFAULT_REGION"'
            ' | docker login "$registry" --username AWS --password-stdin'
        ),
        "toml_section": lambda name: (
            f"""\
[deploy.container]
registry = ""
base_image = "python:3.11.9-slim"

[deploy.aws-ecs]
region = "eu-west-1"
cluster = ""
service = "{name}"
"""
        ),
    },
    "gcp-run": {
        "label": "GCP Cloud Run",
        "env_body": """
# The Google Cloud project holding the registry and the service
GCP_PROJECT_ID=
# The service account CI deploys as: its JSON key, on one line
GCP_SERVICE_ACCOUNT_KEY=
""",
        "secrets": [
            "GCP_PROJECT_ID",
            "GCP_SERVICE_ACCOUNT_KEY",
        ],
        # The service account's JSON key logs in as Artifact Registry's `_json_key` user.
        "registry_login": (
            "printf '%s' \"$GCP_SERVICE_ACCOUNT_KEY\""
            ' | docker login "$registry" --username _json_key --password-stdin'
        ),
        "toml_section": lambda name: (
            f"""\
[deploy.container]
registry = ""
base_image = "python:3.11.9-slim"

[deploy.gcp-run]
project = ""
region = "europe-west1"
service = "{name}"
"""
        ),
    },
}


# Container platforms whose service update is not implemented: ``haute deploy``
# builds and pushes the image and finishes without updating the service. With the
# platforms a deploy updates itself, below, they are
# ``haute.deploy._CONTAINER_PLATFORM_TARGETS`` (a test keeps them so).
BUILD_AND_PUSH_ONLY_TARGETS = ("aws-ecs", "gcp-run")

# Container platforms whose service a deploy updates to the image it pushed, so their
# generated CI smoke-tests and compares what the deploy put into service: the same set as
# ``haute.deploy._config.SERVICE_UPDATED_TARGETS``. Each service's address is read from the
# platform, never from ``haute.toml``.
SERVICE_UPDATED_TARGETS = ("azure-container-apps",)


#: The targets whose production step releases what staging runs in place of building it
#: again, so what the smoke test and the impact analysis checked is what is released: a
#: Databricks endpoint's model version, and a container app's image. The same set as
#: ``haute.deploy._config.PROMOTING_TARGETS`` (a test keeps them so).
PROMOTING_TARGETS = ("databricks", *SERVICE_UPDATED_TARGETS)

#: The files a promoting target's jobs hand on (specs/deploy, Production releases what the
#: approved run checked): the staging deploy's release record, the smoke test's, the impact
#: analysis's with the report it writes beside it, and the production step's.
_STAGED_RECORD = "staged.json"
_SMOKED_RECORD = "smoked.json"
_CHECKED_RECORD = "checked.json"
_IMPACT_REPORT = "impact_report.md"
_RELEASED_RECORD = "released.json"

#: The staging deploy, on the default staging suffix ``_pin_staging_suffix`` moves.
_DEPLOY_STAGING = 'uv run haute deploy --endpoint-suffix "-staging"'

#: The production step's command: a release of the impact analysis's record for a promoting
#: target, a deploy, which builds, for every other.
_DEPLOY_PRODUCTION = "uv run haute deploy"
_PROMOTE_PRODUCTION = "uv run haute deploy --from-staging"

#: The first step of a promoting target's staging job on GitHub and Azure DevOps: it refuses a
#: run that has published its checked release already (:mod:`haute._ci_run`).
_CHECK_RUN = "uv run haute ci check-run"
_CHECK_RUN_STEP_NAME = "Check this run has not checked a release"

#: How GitLab's production job gives the release code of the report its starter read: the
#: variable they set on the job's page.
_GITLAB_RELEASE_CODE = '--release-code "$HAUTE_RELEASE_CODE"'


def _staging_deploy_command(target: str) -> str:
    """The staging job's deploy: recording what it put into service for a promoting target."""
    if target in PROMOTING_TARGETS:
        return f"{_DEPLOY_STAGING} --record {_STAGED_RECORD}"
    return _DEPLOY_STAGING


def _check_commands(target: str) -> tuple[str, str] | None:
    """The staging job's smoke test and impact analysis, after its deploy; none for a
    build-and-push-only target, whose deploy updates no service to check.

    A promoting target's take the record the step before wrote and write their own, the
    impact analysis's being the one production releases; another target's call staging's and
    production's addresses and record nothing.
    """
    if target in BUILD_AND_PUSH_ONLY_TARGETS:
        return None
    if target in PROMOTING_TARGETS:
        return (
            f"uv run haute smoke --staged {_STAGED_RECORD} --record {_SMOKED_RECORD}",
            f"uv run haute impact --staged {_SMOKED_RECORD} --record {_CHECKED_RECORD}",
        )
    # The generic container target's call the addresses in [ci.staging] and [ci.production]
    # endpoint_url, and take no suffix.
    return "uv run haute smoke", "uv run haute impact"


def _production_command(
    target: str, checked: str = _CHECKED_RECORD, *, release_code: bool = False
) -> str:
    """The production step's command. A promoting target's releases the impact analysis's
    record at *checked* and records the release; with *release_code* (GitLab's) it is held to
    the code the job was started with. Every other target's deploys, which builds."""
    if target not in PROMOTING_TARGETS:
        return _DEPLOY_PRODUCTION
    code = f" {_GITLAB_RELEASE_CODE}" if release_code else ""
    return f"{_PROMOTE_PRODUCTION} {checked}{code} --record {_RELEASED_RECORD}"


# Targets whose deploy builds a container image, pushed to a registry the deploy jobs log in
# to; their smoke test and impact analysis call addresses, never a staging suffix.
_CONTAINER_BASED_TARGETS = ("container", *SERVICE_UPDATED_TARGETS, *BUILD_AND_PUSH_ONLY_TARGETS)


#: The branch the GitHub and Azure DevOps files Haute writes publish from, the one name
#: their triggers and conditions are written with: neither provider lets a trigger follow
#: the repository's default. GitLab's file names no branch (``$CI_DEFAULT_BRANCH``). A new
#: repository's first commit is made on it (``haute._git_setup``), and the editor's Push
#: refuses to bootstrap an empty remote with another default when the default's or the
#: working branch's commit, or the project's folder, holds one of those files
#: (``ci_default_branch``).
CI_PUBLISH_BRANCH = "main"
# An Azure DevOps condition that holds on a run of the publish branch alone.
_AZURE_ON_PUBLISH_BRANCH = f"eq(variables['Build.SourceBranch'], 'refs/heads/{CI_PUBLISH_BRANCH}')"


# What a release is built from: a push to main that changes none of these deploys
# nothing. The dependency files change what the deployed image or model installs.
#: The pipeline file a scaffolded project's ``haute.toml`` names.
PIPELINE_FILE = "rating/main.py"
#: The folders a scaffolded project's release is read from: the pipeline folder, which
#: holds its code, config and versioned files (``files/data``, ``files/models``), and the
#: test quotes. The root's ``files/`` is ignored and its ``models/`` is for a pipeline at
#: the root, which a scaffold never makes, so neither changes a release.
_RELEASE_INPUT_DIRS = (PurePosixPath(PIPELINE_FILE).parent.as_posix(), DEFAULT_TEST_QUOTES_DIR)
_RELEASE_INPUT_FILES = ("haute.toml", "pyproject.toml", "uv.lock")


#: The Python a generated CI job runs when the project names none (``haute init`` passes
#: the project's own, ``haute._project_python``). The templates below are written with
#: it, and ``_pin_ci_python`` swaps in the project's.
DEFAULT_CI_PYTHON = DEFAULT_PYTHON

# The base image a container target's template is written with; ``haute_toml`` swaps in
# one on the project's Python.
_TEMPLATE_BASE_IMAGE = 'base_image = "python:3.11.9-slim"'

# Every form a template pins the job's Python in: Azure's UsePythonVersion and GitLab's job
# image. GitHub's jobs name none: uv reads the project's .python-version.
_CI_PYTHON_PINS = ('versionSpec: "{}"', "image: python:{}\n")


def _pin_ci_python(text: str, python_version: str) -> str:
    """*text* with every job's Python pin moved from the default to *python_version*."""
    for pin in _CI_PYTHON_PINS:
        text = text.replace(pin.format(DEFAULT_CI_PYTHON), pin.format(python_version))
    return text


# The characters a Databricks serving endpoint name takes. A staging suffix is appended to
# the endpoint, model and experiment names, and is written into the generated YAML and
# shell, where these characters are inert.
_STAGING_SUFFIX_PATTERN = re.compile(r"[A-Za-z0-9_-]+")

# How the templates' staging deploy steps, and a Databricks project's smoke and impact
# steps, name the staging suffix; ``_pin_staging_suffix`` swaps in the project's.
_STAGING_SUFFIX_FLAG = '--endpoint-suffix "{}"'


def staging_suffix_problem(suffix: object) -> str | None:
    """Why *suffix* cannot name a staging deploy, or ``None`` when it can."""
    if not isinstance(suffix, str):
        return f"is {suffix!r}: a staging suffix must be a string"
    if not suffix:
        return (
            "is empty, so the staging deploy would deploy staging over production; "
            f'set a staging suffix such as "{DEFAULT_STAGING_ENDPOINT_SUFFIX}"'
        )
    if _STAGING_SUFFIX_PATTERN.fullmatch(suffix) is None:
        return (
            f"is {suffix!r}: a staging suffix may hold only ASCII letters, digits, '-' and '_', "
            "the characters a Databricks endpoint name takes"
        )
    return None


def _pin_staging_suffix(text: str, staging_suffix: str) -> str:
    """*text* with the staging steps' suffix moved from the default to *staging_suffix*."""
    problem = staging_suffix_problem(staging_suffix)
    if problem is not None:
        raise ValueError(f"The staging suffix {problem}")
    return text.replace(
        _STAGING_SUFFIX_FLAG.format(DEFAULT_STAGING_ENDPOINT_SUFFIX),
        _STAGING_SUFFIX_FLAG.format(staging_suffix),
    )


# A name every provider reads as one environment, inert in the generated YAML, where it is
# quoted so that a name such as "true" or "001" stays a string. No dot: Azure DevOps reads
# "a.b" as resource "b" of environment "a".
_PRODUCTION_ENVIRONMENT_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,254}")

# The environment Azure DevOps' production deployment runs under when none is named: a
# deployment job always needs one there.
_AZURE_PRODUCTION_ENVIRONMENT = "production"


def production_environment_problem(name: object) -> str | None:
    """Why *name* cannot name the production deploy's environment, or ``None`` when it can.

    Empty names none: the GitHub and GitLab production jobs then run for whoever may start
    them, which works on every plan.
    """
    if not isinstance(name, str):
        return f"is {name!r}: an environment name must be a string"
    if name and _PRODUCTION_ENVIRONMENT_PATTERN.fullmatch(name) is None:
        return (
            f"is {name!r}: an environment name may hold only ASCII letters, digits, '-' and "
            "'_', starting with a letter or digit, in at most 255 characters"
        )
    return None


def _production_environment(name: str) -> str:
    """*name*, checked to stand as the production job's ``environment``."""
    problem = production_environment_problem(name)
    if problem is not None:
        raise ValueError(f"The production environment {problem}")
    return name


# A runner's or a service connection's name: one every provider takes, inert in the generated
# YAML, where it is written double-quoted. No quote, backslash or control character, and no
# space at either end.
_CI_NAME_PATTERN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9 ._()-]{0,98}[A-Za-z0-9._()-])?")


def _ci_name_problem(name: object, what: str) -> str | None:
    """Why *name* cannot stand as *what* in a generated file, or ``None`` when it can; an
    empty one names none."""
    if not isinstance(name, str):
        return f"is {name!r}: {what} must be a string"
    if name and _CI_NAME_PATTERN.fullmatch(name) is None:
        return (
            f"is {name!r}: {what} may hold only ASCII letters, digits, spaces, '.', '-', '_', "
            "'(' and ')', starting with a letter or digit and ending in no space, in at most "
            "100 characters"
        )
    return None


def runner_problem(name: object) -> str | None:
    """Why *name* cannot name where the generated jobs run, or ``None`` when it can.

    Empty names none: the jobs run on the provider's hosted Ubuntu.
    """
    return _ci_name_problem(name, "a runner's name")


def service_connection_problem(name: object) -> str | None:
    """Why *name* cannot name the service connection an Azure DevOps pipeline signs in to
    Azure through (:func:`uses_service_connection`), or ``None`` when it can. An empty one
    names none, which such a pipeline cannot run with."""
    if name == "":
        return (
            "is empty: on Azure DevOps this project signs in to Azure through a service "
            "connection, so name the one your IT team made for it"
        )
    return _ci_name_problem(name, "a service connection's name")


# How each provider's templates name the hosted Ubuntu their jobs run on, and what names a
# runner of the project's in its place. GitLab's name none, its instance runners taking the
# jobs: there the default job, which every job inherits, gains the runner's tag.
_HOSTED_RUNNERS: Mapping[str, tuple[str, str]] = {
    "github": ("runs-on: ubuntu-latest", 'runs-on: "{}"'),
    "azure-devops": ("vmImage: ubuntu-latest", 'name: "{}"'),
}
_GITLAB_DEFAULT_JOB = "\ndefault:\n"


def _pin_ci_runner(text: str, ci: str, runner: str) -> str:
    """*text*, one of *ci*'s generated files, with every job moved from the provider's hosted
    Ubuntu to *runner*: a self-hosted runner's label on GitHub, an agent pool on Azure DevOps,
    a runner's tag on GitLab. Empty, the jobs stay where the templates put them."""
    problem = runner_problem(runner)
    if problem is not None:
        raise ValueError(f"The runner {problem}")
    if not runner:
        return text
    if ci == "gitlab":
        tagged = f'{_GITLAB_DEFAULT_JOB}  tags:\n    - "{runner}"\n'
        return text.replace(_GITLAB_DEFAULT_JOB, tagged)
    hosted, named = _HOSTED_RUNNERS[ci]
    return text.replace(hosted, named.format(runner))


#: The service connection ``haute init`` names for an Azure DevOps project that signs in to
#: Azure: the project's IT team makes one under this name, or names theirs in ``haute.toml``.
DEFAULT_SERVICE_CONNECTION = "haute-azure"
#: The service connection ``haute init`` names for an Azure DevOps workbench project's dev
#: stage (``[ci.dev] service_connection``): one of its own, since a branch's run can change
#: what the stage does with it (specs/workbench, The dev app).
DEFAULT_DEV_SERVICE_CONNECTION = "haute-azure-dev"
#: What names the dev stage's own secret for each of the host's: ``DEV_AZURE_CLIENT_ID`` holds
#: the ``AZURE_CLIENT_ID`` the dev stage's commands read.
DEV_SECRET_PREFIX = "DEV_"


def dev_secret_name(name: str) -> str:
    """The secret the dev stage reads the host's secret *name* from."""
    return f"{DEV_SECRET_PREFIX}{name}"


def uses_service_connection(target: str, ci: str) -> bool:
    """Whether *ci*'s generated jobs sign in to Azure through a service connection for
    *target*'s credentials (a deploy target's, or a workbench's app host's): Azure DevOps',
    for Azure Container Apps. Such a pipeline holds no secret and reads no variable group."""
    return ci == "azure-devops" and target == "azure-container-apps"


def _service_connection(name: str) -> str:
    """*name*, checked to stand as an ``AzureCLI@2`` step's ``azureSubscription``."""
    problem = service_connection_problem(name)
    if problem is not None:
        raise ValueError(f"The service connection {problem}")
    return name


def _ci_table(target: str, ci: str, *, requirements_lock: bool = False) -> str:
    """``haute.toml``'s ``[ci]`` table as ``haute init`` writes it: the provider, the service
    connection of one that signs in to Azure through one for *target*, and
    ``requirements_lock`` for a project started on a computer with no uv, whose lock CI makes
    (:func:`_with_ci_lock`)."""
    connection = (
        f'service_connection = "{DEFAULT_SERVICE_CONNECTION}"\n'
        if uses_service_connection(target, ci)
        else ""
    )
    lock = "requirements_lock = true\n" if requirements_lock else ""
    return f'[ci]\nprovider = "{ci}"\n{connection}{lock}'


def _workbench_ci_table(host: str, ci: str, *, requirements_lock: bool = False) -> str:
    """A workbench project's ``[ci]`` table: :func:`_ci_table`, and where the pipeline signs in
    to Azure through a service connection, ``[ci.dev]`` naming the dev stage's own."""
    table = _ci_table(host, ci, requirements_lock=requirements_lock)
    if not uses_service_connection(host, ci):
        return table
    return f'{table}\n[ci.dev]\nservice_connection = "{DEFAULT_DEV_SERVICE_CONNECTION}"\n'


def _github_trigger_paths() -> str:
    """The deploy workflow's ``on.push.paths`` entries, one per release input."""
    dirs = [f'      - "{name}/**"' for name in _RELEASE_INPUT_DIRS]
    files = [f'      - "{name}"' for name in _RELEASE_INPUT_FILES]
    return "\n".join([*dirs, *files])


def _azure_devops_trigger_paths() -> str:
    """The pipeline's ``trigger.paths.include`` entries, one per release input."""
    dirs = [f"      - {name}/" for name in _RELEASE_INPUT_DIRS]
    files = [f"      - {name}" for name in _RELEASE_INPUT_FILES]
    return "\n".join([*dirs, *files])


#: The prefix of the git tag the generated production job pushes for each release it
#: ships. ``haute impact`` reads origin's tags under it as the record that production has
#: been released.
RELEASE_TAG_PREFIX = "deploy/"

#: The generated staging job's name and the name of its step that publishes the checked
#: release as the artifact ``CHECKED_RELEASE_ARTIFACT``: the generated files carry these
#: names so ``haute ci check-run`` (:mod:`haute._ci_run`) finds them in the run's history.
STAGING_JOB_NAME = "Staging"
PUBLISH_STEP_NAME = "Publish the checked release"
CHECKED_RELEASE_ARTIFACT = "checked-release"


def _release_tag_script(target: str, indent: str) -> str:
    """Shell lines, indented, that tag the production release in git.

    ``haute ci release-tag`` prints the tag as its last line: from the production step's
    record for a target in :data:`PROMOTING_TARGETS`, from the commit checked out for one that
    builds in production; a failure of it fails the step under ``pipefail``. The commit the tag
    names on origin is read first, the peeled ``^{}`` line before the tag's own, so an annotated
    tag is read by its commit, and a read that fails fails the step rather than reading as no
    tag. A tag origin lacks is tagged and pushed; one naming the commit checked out is left, as
    a production step run again finds it; one naming another commit fails the step, naming both.
    The script reads no registry, so the step is given no secret.
    """
    record = f" {_RELEASED_RECORD}" if target in PROMOTING_TARGETS else ""
    lines = [
        f'TAG="$(uv run haute ci release-tag{record} | tail -n 1)"',
        'REMOTE="$(git ls-remote --tags origin "refs/tags/$TAG" "refs/tags/$TAG^{}")"',
        'TAGGED="$(printf \'%s\\n\' "$REMOTE" | awk -v ref="refs/tags/$TAG" '
        '\'$2 == (ref "^{}") { peeled = $1 } $2 == ref { named = $1 } '
        'END { print (peeled != "" ? peeled : named) }\')"',
        'COMMIT="$(git rev-parse HEAD)"',
        'if [ -z "$TAGGED" ]; then',
        '  git tag "$TAG"',
        '  git push origin "$TAG"',
        'elif [ "$TAGGED" = "$COMMIT" ]; then',
        '  echo "Release tag $TAG already names $COMMIT, the commit released."',
        "else",
        '  echo "Release tag $TAG names $TAGGED, not $COMMIT, the commit released." >&2',
        "  exit 1",
        "fi",
    ]
    return "\n".join(indent + line for line in lines)


def _registry_login_script(target: str, indent: str) -> str:
    """Shell lines, indented, that log in to *target*'s registry before its deploy pushes.

    ``haute deploy`` pushes with a plain ``docker push``. ``haute ci registry-host`` prints
    the host of ``[deploy.container] registry`` as its last line, after any log line, and
    an empty one when the registry is empty: a ``container`` image then stays local, and a
    platform target's deploy refuses it. The target's ``registry_login`` pipes its
    credential to ``docker login``. No ``-u``: on GitLab the lines share one shell with the
    job's later entries and the runner's own.
    """
    return "\n".join(indent + line for line in _registry_login_lines(target))


#: The login an Azure DevOps step under a service connection runs for a registry on Azure:
#: the Azure CLI's, as the connection's identity. It is given the registry's whole login
#: server, which the Azure CLI reads the registry's name from: a name is not always the
#: host's first label (``pricing-a1b2c3.azurecr.io`` is the registry ``pricing``).
_AZURE_CLI_REGISTRY_LOGIN = 'az acr login --name "$registry"'


def _registry_login_lines(target: str, ci: str | None = None) -> list[str]:
    """The lines of :func:`_registry_login_script`, logging in with *target*'s
    ``registry_login``, or, where *ci* signs in through a service connection
    (:func:`uses_service_connection`), with the Azure CLI."""
    login = _get_target(target)["registry_login"]
    assert isinstance(login, str)
    if ci is not None and uses_service_connection(target, ci):
        login = _AZURE_CLI_REGISTRY_LOGIN
    return [
        "set -eo pipefail",
        'registry="$(uv run haute ci registry-host | tail -n 1)"',
        'if [ -n "$registry" ]; then',
        f"  {login}",
        "fi",
    ]


def _deploy_timeout_minutes(target: str) -> int:
    """Minutes a generated deploy job may run.

    A Databricks deploy waits until its endpoint serves the new version
    (``haute.deploy._databricks_serving.SERVING_READY_TIMEOUT_SECONDS``, 45 minutes), and
    a first deploy's build can take most of that; a container deploy builds and pushes
    an image, and one that updates its service waits until the new revision serves.
    """
    if target == "databricks":
        return 60
    # An update waits on Azure's new revision, checks it, and puts the one before back.
    return 45 if target in SERVICE_UPDATED_TARGETS else 15


#: The minutes a staging job with checks may run beyond its deploy's
#: (:func:`_deploy_timeout_minutes`): the smoke test's 10 and the impact analysis's 10.
_CHECK_MINUTES = 20
#: The Azure DevOps job variable a staging job sets once the impact analysis wrote its report.
_REPORT_WRITTEN = "hauteImpactReport"
#: The script that sets it: the report is there, else nothing.
_LOOK_FOR_REPORT = (
    f"if [ -f {_IMPACT_REPORT} ]; then "
    f'echo "##vso[task.setvariable variable={_REPORT_WRITTEN}]yes"; fi'
)


def _staging_timeout_minutes(target: str) -> int:
    """Minutes a generated staging job may run: its deploy's, and its checks' where it has
    them (:func:`_check_commands`)."""
    checks = 0 if _check_commands(target) is None else _CHECK_MINUTES
    return _deploy_timeout_minutes(target) + checks


def _get_target(target: str) -> _TargetConfig:
    """Look up *target* in :data:`TARGETS`, raising on unknown names."""
    try:
        return TARGETS[target]
    except KeyError:
        msg = f"Unknown target: {target}"
        raise ValueError(msg) from None


def _build_only_notice(target: str) -> str:
    """The comment that labels a build-and-push-only target in its generated files.

    Empty for a target that deploys end to end.
    """
    if target not in BUILD_AND_PUSH_ONLY_TARGETS:
        return ""
    return (
        f"# Build and push only: for {_get_target(target)['label']}, `haute deploy` builds the\n"
        "# scoring image, pushes it to the registry [deploy.container] names (required),\n"
        "# and finishes without updating the service, which is not implemented yet.\n"
        "# Point the service at the image yourself; the deploy output names the image tag.\n"
        "# The generated CI stops after the push: a smoke test or impact analysis would\n"
        "# test the service before it runs the new image, so run `haute smoke` and\n"
        "# `haute impact` once it does.\n"
    )


# ── haute.toml ────────────────────────────────────────────────────────


def haute_toml(
    name: str,
    target: str,
    ci: str,
    python_version: str = DEFAULT_PYTHON,
    *,
    requirements_lock: bool = False,
) -> str:
    """Generate an automated project's ``haute.toml`` with only the relevant target section.

    A container target's base image runs *python_version*, the project's Python. With
    *requirements_lock*, CI makes the project's lock (:func:`_ci_table`). A workbench
    project's is :func:`workbench_haute_toml`.
    """
    min_approvers = 2

    sections = [
        f"""\
[project]
name = "{name}"
pipeline = "{PIPELINE_FILE}"

[deploy]
target = "{target}"
model_name = "{name}"
endpoint_name = "{name}"
""",
        _target_section(name, target).replace(
            _TEMPLATE_BASE_IMAGE, f'base_image = "{container_base_image(python_version)}"'
        ),
        f"""\
[safety]
# `haute impact` compares staging with production on these quotes. Without a
# sample it compares the test quotes; commit a Parquet sample of your book (not
# under files/, which is gitignored) and name it here to compare that instead:
# impact_dataset = "tests/impact/portfolio_sample.parquet"

[safety.approval]
min_approvers = {min_approvers}

{_ci_table(target, ci, requirements_lock=requirements_lock)}
[ci.staging]
endpoint_suffix = "{DEFAULT_STAGING_ENDPOINT_SUFFIX}"
{_service_addresses(name, target)}""",
    ]
    return "\n".join(sections)


def workbench_haute_toml(
    name: str,
    ci: str,
    *,
    host: str,
    store: str,
    python_version: str = DEFAULT_PYTHON,
    requirements_lock: bool = False,
) -> str:
    """A workbench project's ``haute.toml``: it hosts no scoring API, so ``[deploy]`` holds the
    underwriter app's image alone, ``[deploy.container]`` with its base image on
    *python_version*, and no endpoint settings, beside the ``[workbench]`` table for the app's
    *host* and the quote store on *store* (specs/workbench)."""
    return f"""\
[project]
name = "{name}"
pipeline = "{PIPELINE_FILE}"

# The underwriter app's image: what it is built on and the registry the workbench's CI
# pushes it to (required there). It serves on port 8080 unless `port` says otherwise.
[deploy.container]
registry = ""
base_image = "{container_base_image(python_version)}"

{_workbench_ci_table(host, ci, requirements_lock=requirements_lock)}
{workbench_table(host, store)}"""


# ── The workbench's table and its connections ─────────────────────────

#: The quote store's environments a new workbench declares, ``dev`` for ``haute app serve`` and
#: the dev app, ``staging`` and ``prod`` for the hosted app, each with a Container App IT names.
WORKBENCH_ENVIRONMENTS = ("dev", "staging", "prod")
#: The environments whose app the default branch's jobs roll out; dev's is rolled out by the
#: dev stage alone, run by hand (specs/workbench, The dev app).
HOSTED_ENVIRONMENTS = ("staging", "prod")
#: The databases a new workbench's quote store can be on, the servers of
#: ``haute._workbench_config.STORE_PROVIDERS``: all three environments are on one.
WORKBENCH_STORES = ("sqlserver", "postgresql")
#: The prefix of the variables a hosted environment's sign-in names (``HAUTE_STORE_USERNAME``,
#: the role PostgreSQL maps the app's managed identity to), beside the host's
#: ``HAUTE_STORE_*`` location.
_STORE_VARIABLE_PREFIX = "HAUTE_STORE"


def _sign_in_variables(prefix: str, keys: Sequence[str]) -> str:
    """Each of a sign-in's *keys* as a TOML line naming its variable, ``username_env`` as
    ``<prefix>_USERNAME``."""
    return "".join(f'{key} = "{prefix}_{key.removesuffix("_env").upper()}"\n' for key in keys)


def workbench_table(host: str, store: str) -> str:
    """``haute.toml``'s ``[workbench]`` table as a workbench ``haute init`` writes it: the
    workbench enabled, the underwriter app run on *host*, each environment's Container App
    left for IT to name (dev's, left empty, gives the project no dev app), and the quote
    store's environments declared, each on *store* and signed in to by the hosted app's
    managed identity (specs/workbench)."""
    from haute._workbench_config import APP_HOSTS, store_sign_in_keys

    if host not in APP_HOSTS:
        raise ValueError(f"Unknown app host: {host}")
    if store not in WORKBENCH_STORES:
        raise ValueError(f"Unknown quote store: {store}")
    sign_in = _sign_in_variables(
        _STORE_VARIABLE_PREFIX, store_sign_in_keys(store, "managed-identity")
    )
    environments = "\n".join(
        f'[workbench.store.{name}]\nprovider = "{store}"\nauth = "managed-identity"\n{sign_in}'
        for name in WORKBENCH_ENVIRONMENTS
    )
    apps = "\n".join(
        f'[workbench.app.{name}]\nresource_group = ""\ncontainer_app = ""\n'
        for name in WORKBENCH_ENVIRONMENTS
    )
    return f"""\
[workbench]
enabled = true

[workbench.app]
host = "{host}"

# The Container App each hosted environment's app runs as, which haute app rollout rolls out:
# your IT team fills them in. Dev's is optional: once it is filled in, the workflows' dev
# stage, run by hand, deploys a branch to it.
{apps}
# The quote store's environments. A hosted app finds its database through the host's
# HAUTE_STORE_* variables; the editor and haute app serve through connections.toml.
{environments}"""


def connections_toml(store: str, sign_in: str) -> str:
    """``connections.toml`` as a workbench ``haute init`` writes it: a connection for each of
    the quote store's environments, on *store*, its server and database left for the analyst
    to fill in, signed in with *sign_in*, one of ``CONNECTION_SIGN_INS``, whose variables,
    ``HAUTE_<ENVIRONMENT>_<KEY>``, ``.env`` holds."""
    from haute._connections import CONNECTION_SIGN_INS, connection_sign_in_keys

    if store not in WORKBENCH_STORES:
        raise ValueError(f"Unknown quote store: {store}")
    if sign_in not in CONNECTION_SIGN_INS:
        raise ValueError(f"Unknown sign-in: {sign_in}")
    keys = connection_sign_in_keys(store, sign_in)
    connections = "\n".join(
        f'[{name}]\nprovider = "{store}"\nserver = ""\ndatabase = ""\nauth = "{sign_in}"\n'
        + _sign_in_variables(f"HAUTE_{name.upper()}", keys)
        for name in WORKBENCH_ENVIRONMENTS
    )
    return f"""\
# Where each of the quote store's databases is, for the editor and haute app serve.
# The values of the variables a sign-in names are read from .env, never from this file.

{connections}"""


def connection_variables(project_root: Path) -> list[str]:
    """The variables the connections of *project_root*'s ``connections.toml`` read their
    sign-ins from, in the file's order; none without the file."""
    from haute._connections import read_connections

    named = (
        variable
        for connection in read_connections(project_root).values()
        for variable in connection.variables.values()
    )
    return list(dict.fromkeys(named))


def _service_addresses(name: str, target: str) -> str:
    """A container-based target's staging and production addresses, commented out.

    Its ``haute smoke`` and ``haute impact`` call the running services at ``[ci.staging]``
    and ``[ci.production]`` ``endpoint_url``, which only IT can supply; until they are
    uncommented both commands stop naming the missing address. Databricks reaches its
    endpoints by name and has none, and a target whose service the deploy updates reads each
    address from its platform.
    """
    if target not in _CONTAINER_BASED_TARGETS or target in SERVICE_UPDATED_TARGETS:
        return ""
    return f"""\
# The services the smoke test and impact analysis call: uncomment both addresses
# once IT runs them.
# endpoint_url = "https://{name}-staging.example.com"

[ci.production]
# endpoint_url = "https://{name}.example.com"
"""


def _target_section(name: str, target: str) -> str:
    cfg = _get_target(target)
    fn = cfg["toml_section"]
    assert callable(fn)
    return _build_only_notice(target) + fn(name)


# ── .env.example ──────────────────────────────────────────────────────

_ENV_EXAMPLE_HEADER = """\
# Haute - {label} credentials
# Copy this file to .env and fill in your values.
# .env is gitignored and will never be committed.
#
#   cp .env.example .env
"""


def env_example(
    target: str, connection_variables: Sequence[str] = (), *, ci: str | None = None
) -> str:
    """Generate an automated project's ``.env.example`` with only the credentials for the
    chosen target, and the variables ``connections.toml``'s sign-ins read,
    *connection_variables*, when it names any. The credentials are left out for *ci*, a
    provider whose jobs read none (:func:`ci_secret_names`)."""
    return _env_example_text(target, _build_only_notice(target), connection_variables, ci)


def app_env_example(
    host: str, connection_variables: Sequence[str] = (), *, ci: str | None = None
) -> str:
    """A workbench project's ``.env.example``: the credentials its CI publishes the underwriter
    app's image to *host*'s registry with, and the dev stage's own beside them, which its
    workflows always hold, left out for *ci*, a provider whose jobs read none
    (:func:`ci_secret_names`), and the variables ``connections.toml``'s sign-ins read,
    *connection_variables*."""
    return _env_example_text(host, "", connection_variables, ci, dev=True)


# What stands in the credentials' place where a provider's jobs sign in to Azure through a
# service connection.
_NO_CREDENTIALS = """#
# Azure DevOps signs in to Azure through the service connection that
# [ci] service_connection in haute.toml names: CI has no credentials to keep here.
"""


#: What heads the dev stage's own credentials in a workbench's ``.env.example``.
_DEV_CREDENTIALS = """
# With a dev app, the dev stage's own sign-in, which IT gives rights on the dev
# app and the registry alone: each of the above with DEV_ before it
"""


def _env_example_text(
    key: str,
    notice: str,
    connection_variables: Sequence[str],
    ci: str | None,
    *,
    dev: bool = False,
) -> str:
    """``.env.example`` with *key*'s credentials, :data:`TARGETS`' entry, under *notice*, and
    with *dev* the dev stage's own after them; with :data:`_NO_CREDENTIALS` in their place
    where *ci*'s jobs read none."""
    cfg = _get_target(key)
    label = cfg["label"]
    assert isinstance(label, str)
    env_body = cfg["env_body"]
    assert isinstance(env_body, str)
    secrets = cfg["secrets"]
    assert isinstance(secrets, list)
    if dev:
        env_body += _DEV_CREDENTIALS + "".join(f"{dev_secret_name(name)}=\n" for name in secrets)
    if ci is not None and uses_service_connection(key, ci):
        env_body = _NO_CREDENTIALS
    text = _ENV_EXAMPLE_HEADER.format(label=label) + (f"#\n{notice}" if notice else "") + env_body
    if connection_variables:
        named = "".join(f"{variable}=\n" for variable in connection_variables)
        text += (
            f"\n# The sign-ins connections.toml names, for the editor and haute app serve\n{named}"
        )
    return text


# What marks a value in ``.env.example`` as a stand-in for the real one: the token
# placeholders and the example workspace's number. Other values there are usable
# defaults (``AWS_DEFAULT_REGION=eu-west-1``).
_PLACEHOLDER_MARKERS = ("your_", "1234567890123456")


def env_example_placeholders(target: str) -> dict[str, str]:
    """The stand-in values ``.env.example`` gives *target*'s variables, by name.

    ``haute ci secrets`` refuses a value still equal to its placeholder, so an unedited
    copy of the template is never uploaded as a CI secret. A usable default, such as an
    AWS region, is no placeholder.
    """
    env_body = _get_target(target)["env_body"]
    assert isinstance(env_body, str)
    placeholders: dict[str, str] = {}
    for line in env_body.splitlines():
        if line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        if any(marker in value for marker in _PLACEHOLDER_MARKERS):
            placeholders[key.strip()] = value.strip()
    return placeholders


# ── CI secrets helpers ────────────────────────────────────────────────


def ci_secret_names(target: str, ci: str, *, dev: bool = False) -> list[str]:
    """The CI secrets *target*'s generated deploy, registry login, smoke, impact and tag
    steps read on *ci*, or, for an app host, its publish and rollout jobs, and with *dev* its
    dev stage's own after them (:func:`dev_secret_name`): none where the jobs sign in through
    a service connection (:func:`uses_service_connection`)."""
    if uses_service_connection(target, ci):
        return []
    secrets = _get_target(target)["secrets"]
    assert isinstance(secrets, list)
    return [*secrets, *(dev_secret_name(name) for name in secrets if dev)]


def ci_credentials(project_root: Path, target: str) -> str:
    """The :data:`TARGETS` key whose credentials *project_root*'s generated CI reads: a
    workbench project's ``[workbench.app] host``, since it publishes the underwriter app and
    deploys no endpoint, else *target*, its ``[deploy] target``.

    Raises :class:`~haute._workbench_config.WorkbenchConfigError` for a ``[workbench]`` table
    that cannot be read, and for a workbench project naming no host.
    """
    from haute._workbench_config import APP_HOSTS, WorkbenchConfigError, read_workbench_config

    config = read_workbench_config(project_root)
    if not config.enabled:
        return target
    if config.app_host is None:
        raise WorkbenchConfigError(
            "haute.toml's [workbench.app] names no host: the workbench's CI publishes the "
            f"app with its host's credentials, so set host ({', '.join(sorted(APP_HOSTS))})."
        )
    return config.app_host


def project_ci_secrets(project_root: Path, target: str, ci: str) -> tuple[str, list[str]]:
    """The :data:`TARGETS` key whose credentials *project_root*'s generated CI reads on *ci*
    (:func:`ci_credentials`, *target* its ``[deploy] target``) and the secrets its jobs read
    (:func:`ci_secret_names`), the dev stage's among them while a workbench project has a dev
    app (``haute._workbench_config.dev_app``), and after them the credentials its pipeline is
    resolved with while a node reads MLflow on Databricks (:func:`pipeline_read_secrets`).

    Raises :class:`~haute._workbench_config.WorkbenchConfigError` as :func:`ci_credentials`
    does, and for a ``[workbench.app.dev]`` filled in by half.
    """
    from haute._workbench_config import dev_app, read_workbench_config

    credentials = ci_credentials(project_root, target)
    config = read_workbench_config(project_root)
    dev = config.enabled and dev_app(config) is not None
    names = ci_secret_names(credentials, ci, dev=dev)
    read = [name for name in pipeline_read_secrets(project_root) if name not in names]
    return credentials, [*names, *read]


def pipeline_read_secrets(project_root: Path) -> list[str]:
    """:data:`PIPELINE_READ_SECRETS` when a node of *project_root*'s pipeline reads a model
    or an optimiser result from MLflow on Databricks, which resolving it then takes: the
    generated steps are given them either way, and this says whether the project has to set
    them. None when no node does, and none for a pipeline that cannot be found or read, which
    a deploy refuses in its own words. The pipeline is the one a deploy run in the project's
    folder resolves (:func:`~haute._project.resolve_pipeline_file`): ``[project] pipeline``,
    else ``main.py``, else the folder's one pipeline file."""
    from haute._project import resolve_pipeline_file
    from haute._project_context import ProjectContext, project_scope
    from haute.errors import HauteError
    from haute.parser import parse_pipeline_file

    try:
        pipeline = resolve_pipeline_file(project_root)
        with project_scope(ProjectContext.at(project_root)):
            graph = parse_pipeline_file(pipeline, flatten=True)
    except (OSError, SyntaxError, ValueError, HauteError):
        return []
    reads = any(
        node.data.config.get("mlflow_destination") == "databricks"
        and node.data.config.get("source_type") in _MLFLOW_SOURCE_TYPES
        for node in graph.nodes
    )
    return list(PIPELINE_READ_SECRETS) if reads else []


def _format_secrets(target: str, indent: str, fmt: str, *, dev: bool = False) -> str:
    """Build an indented env-var block for any CI provider.

    *fmt* is a format string with a ``{key}`` placeholder, the name the commands read, and a
    ``{secret}`` one, the secret it is read from, e.g. ``"{key}: ${{{{ secrets.{secret} }}}}"``
    for GitHub Actions: the same name, or with *dev* the dev stage's own
    (:func:`dev_secret_name`).
    """
    cfg = _get_target(target)
    secrets = cfg["secrets"]
    assert isinstance(secrets, list)
    lines = [
        f"{indent}{fmt.format(key=s, secret=dev_secret_name(s) if dev else s)}" for s in secrets
    ]
    return "\n".join(lines)


def _github_secrets_env(target: str) -> str:
    """The ``env:`` of a GitHub job that reads *target*'s secrets, which all its steps have."""
    return _github_env(target, dev=False)


def _github_dev_secrets_env(target: str) -> str:
    """The ``env:`` of the dev job: each of *target*'s secrets under the name the commands
    read, its value the dev stage's own secret (:func:`dev_secret_name`)."""
    return _github_env(target, dev=True)


def _github_env(target: str, *, dev: bool) -> str:
    secrets = _format_secrets(
        target,
        indent="      ",
        fmt="{key}: ${{{{ secrets.{secret} }}}}",
        dev=dev,
    )
    return f"    env:\n{secrets}"


def _gitlab_secrets_env(target: str) -> str:
    """Return the variables: block for GitLab CI, indented for YAML."""
    return _format_secrets(target, indent="    ", fmt="{key}: ${secret}")


def _gitlab_dev_sign_in_lines(target: str) -> list[str]:
    """Shell lines giving the dev job's commands each of *target*'s secrets under the name they
    read, its value the dev stage's own variable (:func:`dev_secret_name`), one unset or empty
    ending the job naming it, as a project with no dev app set up has none. Exported in the
    script, not given as the job's ``variables:``, which lose to a project variable of the
    same name: a pipeline on a protected branch is given staging's and production's, so the
    dev job would sign in as them."""
    lines: list[str] = []
    for name in _target_secrets(target):
        dev = dev_secret_name(name)
        lines += [_unset_stops(dev, f"the CI/CD variable {dev}"), f'export {name}="${dev}"']
    return lines


def _github_dev_sign_in_lines(target: str) -> list[str]:
    """Shell lines ending the dev workflow, naming the secret, when the job's ``env:`` gives one
    of *target*'s secrets empty, as GitHub does for a ``DEV_`` secret the repository lacks: a
    project with no dev app set up stops here, before anything is built."""
    return [
        _unset_stops(name, f"the repository secret {dev_secret_name(name)}")
        for name in _target_secrets(target)
    ]


def _unset_stops(variable: str, what: str) -> str:
    """A shell line ending the shell, naming *what* to set, while *variable* is unset or empty,
    whatever the shell's options."""
    return f': "${{{variable}:?Set {what}: the dev stage signs in with it}}"'


def _target_secrets(target: str) -> list[str]:
    secrets = _get_target(target)["secrets"]
    assert isinstance(secrets, list)
    return list(secrets)


def _azure_devops_secrets_env(target: str, indent: str) -> str:
    """Return the env: block for Azure DevOps pipeline secrets, indented for YAML.

    The caller supplies the *indent* of the keys, deeper than their parent ``env:``: a
    deployment job's steps nest ``env:`` at 18 spaces, so its keys sit at 20. Keys indented
    no deeper than ``env:`` leave YAML whose secrets are unparseable.
    """
    return _format_secrets(
        target,
        indent=indent,
        fmt="{key}: $({secret})",
    )


#: The credentials a pipeline is resolved with when one of its nodes reads a model or an
#: optimiser result from MLflow on Databricks (``haute._mlflow_utils``). Every generated step
#: that resolves the pipeline, ``haute deploy`` (a dry run included) and ``haute app build``,
#: is given them beside its job's own secrets (specs/pipeline-config, CI/CD generation), the
#: validation job's among them. A project that reads no MLflow there sets neither and the
#: step runs without them: GitHub gives a secret the repository lacks as empty, and Azure
#: DevOps leaves the macro of a variable it lacks as written, which haute reads as unset
#: (``haute._ci_environment``). GitLab gives a project's variables to every job, so its file
#: names none.
PIPELINE_READ_SECRETS: tuple[str, ...] = ("DATABRICKS_MLFLOW_HOST", "DATABRICKS_MLFLOW_TOKEN")
#: The sources a node's ``source_type`` names that are read from MLflow.
_MLFLOW_SOURCE_TYPES = ("run", "registered")


def _read_secrets(held: Sequence[str]) -> list[str]:
    """:data:`PIPELINE_READ_SECRETS` but those a step is given already, *held*."""
    return [name for name in PIPELINE_READ_SECRETS if name not in held]


def _github_read_env(held: Sequence[str], indent: str = " " * 8) -> str:
    """The ``env:`` of a GitHub step that resolves the pipeline, *indent* deep: each of
    :func:`_read_secrets` its job's own ``env:`` (*held*) lacks, from the repository's secret
    of its name. Empty when the job holds them all."""
    names = _read_secrets(held)
    if not names:
        return ""
    entries = "".join(f"{indent}  {name}: ${{{{ secrets.{name} }}}}\n" for name in names)
    return f"{indent}env:\n{entries}"


#: What ``ci.yml`` may be called with, and what a workflow that calls it passes: a called
#: workflow holds no secret its caller does not give it.
_GITHUB_CALLED_SECRETS = "    secrets:\n" + "".join(
    f"      {name}:\n        required: false\n" for name in PIPELINE_READ_SECRETS
)
_GITHUB_PASSED_SECRETS = "    secrets:\n" + "\n".join(
    f"      {name}: ${{{{ secrets.{name} }}}}" for name in PIPELINE_READ_SECRETS
)


def _azure_devops_env(names: Sequence[str], indent: str) -> str:
    """The ``env:`` of an Azure DevOps step, *indent* deep, giving it each of *names* from the
    pipeline's variable of that name; empty for none."""
    if not names:
        return ""
    entries = "".join(f"{indent}  {name}: $({name})\n" for name in names)
    return f"{indent}env:\n{entries}"


def _github_login_step(target: str) -> str:
    """A container-based target's registry login step, before its deploy step.

    Empty for Databricks, which pushes no image.
    """
    if target not in _CONTAINER_BASED_TARGETS:
        return ""
    return f"""\
      - name: Log in to the registry
        run: |
{_registry_login_script(target, " " * 10)}
"""


# ── GitHub Actions: ci.yml ────────────────────────────────────────────


# The step that ends each validate job: an automated project's dry-run deploy, which scores
# the test quotes, or a workbench project's release build, which scores them as a deploy does
# and holds the form to the pipeline. Each is a display name and the command it runs.
#: The actions the generated GitHub workflows run, each pinned to a commit with its tag in a
#: comment, so a tag moved to other code never runs in a job holding the deploy's secrets.
#: They are the commits Haute's own CI runs (.github/workflows).
_CHECKOUT = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1"
_SETUP_UV = "astral-sh/setup-uv@07a047e608db84b3d8c06cd9a7c7dcc9c355c18e # v10.3.2"
_UPLOAD_ARTIFACT = "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2"
#: The folder of the composite action every job but the production rollout sets up with.
_GITHUB_SETUP_ACTION_DIR = ".github/actions/setup"
#: What a job opens with: the project checked out, then that action.
_GITHUB_SETUP_STEPS = f"      - uses: {_CHECKOUT}\n      - uses: ./{_GITHUB_SETUP_ACTION_DIR}"

#: The lint job's ruff checks, one POSIX snippet every provider's lint job runs: both reports
#: are printed whatever the other found, the fixes ruff wants as well as the formatting, since
#: on a computer without uv CI is the first place ruff sees the code, and either failing fails
#: the job. It ends in a test, not ``exit``: GitLab runs a job's script entries as one shell,
#: where an ``exit 0`` would end the job as passed before its later checks, and Azure DevOps
#: takes a step's result from its script's last command.
_RUFF_LINES = (
    "uv run ruff check --output-format=concise . || status=1",
    "uv run ruff format --diff . || status=1",
)
_RUFF_CHECKS = ("status=0", *_RUFF_LINES, '[ "$status" -eq 0 ]')


def _script_lines(lines: Sequence[str], indent: str) -> str:
    """*lines*, each *indent* deep on a line of its own: a YAML block scalar's body."""
    return "".join(f"{indent}{line}\n" for line in lines)


#: The name of the lint job's ruff step, and of the step it becomes with the lock check in it.
_RUFF_STEP_NAME = "Ruff check and format"
_LOCK_AND_RUFF_STEP_NAME = "Lock file and ruff checks"


def _lint_block(ci: str, lines: Sequence[str], name: str) -> str:
    """*lines* as one block of *ci*'s lint job: GitHub's step, GitLab's script entry or Azure
    DevOps' step (*name* the step's; GitLab's entries have none)."""
    if ci == "github":
        return f"      - name: {name}\n        run: |\n" + _script_lines(lines, " " * 10)
    if ci == "gitlab":
        return "    - |\n" + _script_lines(lines, " " * 6)
    if ci == "azure-devops":
        return (
            "          - script: |\n"
            + _script_lines(lines, " " * 14)
            + f"            displayName: {name}\n"
        )
    raise ValueError(f"Unknown CI provider: {ci}")


#: Each provider's lint job's ruff checks, :data:`_RUFF_CHECKS` as one block.
_GITHUB_RUFF_STEP = _lint_block("github", _RUFF_CHECKS, _RUFF_STEP_NAME)
_GITLAB_RUFF_ENTRY = _lint_block("gitlab", _RUFF_CHECKS, _RUFF_STEP_NAME)
_AZURE_RUFF_STEP = _lint_block("azure-devops", _RUFF_CHECKS, _RUFF_STEP_NAME)

#: The one command that exports :data:`REQUIREMENTS_LOCK_FILE`, run where uv is: CI's
#: check, its message, ``haute ci update`` and the docs give this. ``--locked`` refuses a
#: ``uv.lock`` that no longer matches ``pyproject.toml``; ``--no-dev`` leaves out the dev
#: group, whose ruff is ``ruff.exe``; ``--no-header`` leaves out the comment recording the
#: command line, so the bytes compared depend on the lock alone.
REQUIREMENTS_LOCK_EXPORT = (
    "uv export --locked --no-dev --no-emit-project --no-header --format requirements-txt "
    f"-o {REQUIREMENTS_LOCK_FILE}"
)
#: The lock check of a project whose computers bar uv (``[ci] requirements_lock``), run in the
#: lint job's ruff block: ``haute ci lock`` locks the packages, exports
#: :data:`REQUIREMENTS_LOCK_FILE`, and when the commit does not hold both as they come out,
#: writes them for the run to keep, for the editor's Push to bring in, and fails
#: (``haute._package_lock``). It sets ``status`` as the ruff checks do, so their reports
#: follow it.
_LOCK_CHECK_COMMAND = "uv run haute ci lock"
_LOCK_CHECK = (f"{_LOCK_CHECK_COMMAND} || status=1",)
#: The lint job's one block with the lock check in it: ``status=0`` once, before every check,
#: so a lock-only failure is not wiped; the lock check; the ruff checks; the final test, the
#: step's result on every provider.
_LOCK_AND_RUFF_CHECKS = (
    "status=0",
    *_LOCK_CHECK,
    *_RUFF_LINES,
    '[ "$status" -eq 0 ]',
)
_GITHUB_CHECKS = ".github/workflows/ci.yml"
#: The Package lock workflow of a project whose computers bar uv (:func:`_with_ci_lock`),
#: whose push runs keep the lock the editor's Push reads (``haute._ci_lock_run``).
_GITHUB_LOCK_WORKFLOW = ".github/workflows/lock.yml"
#: The editor's save branches (``_git_core.LEDGER_SUFFIX``), whose pushes the Package lock
#: workflow skips: Push reads the working branch's runs alone, and Haute refuses a working
#: branch whose name ends so.
_GITHUB_SAVE_BRANCHES = "**-save"
_GITHUB_SETUP = "      - uses: ./.github/actions/setup\n"
#: The setup action as a step that locks the packages first: the checks' and Package lock's.
_GITHUB_SETUP_LOCKING = f"{_GITHUB_SETUP}        with:\n          lock: true\n"
#: What a job given the workflow's token to read a run with holds, and no more: GitHub's
#: staging job of a promoting target, whose first step reads the run's history
#: (``haute ci check-run``), and the production workflow's ``verify`` job.
_GITHUB_READS_RUNS = "    permissions:\n      actions: read\n      contents: read\n"

#: The providers whose runs keep the package lock CI makes where the editor's Push can read
#: it (specs/pipeline-config, ``[ci] requirements_lock``): GitHub and Azure DevOps. The
#: sign-in Git Credential Manager holds for GitLab may not read a pipeline's artifacts, so it
#: has no CI lock. On Azure DevOps nothing proves which pipeline's job kept an artifact, which
#: is accepted there (Ralph, 2026-12-17).
CI_LOCK_PROVIDERS = frozenset({"github", "azure-devops"})
#: The run parameter of an Azure DevOps pipeline whose box, ticked when the pipeline is run by
#: hand or set by the editor's Push, makes the run a Package lock run: the one stage
#: :data:`AZURE_DEVOPS_LOCK_STAGE` and no other (:func:`_azure_devops_with_lock_run`).
AZURE_DEVOPS_LOCK_PARAMETER = "packageLock"
AZURE_DEVOPS_LOCK_STAGE = "PackageLock"
#: How every generated Azure DevOps and GitLab job installs the project, and how a check of a
#: project whose computers bar uv does: the packages locked first.
_PIP_UV_SYNC = 'pip install "uv>=0.5,<1" && uv sync --frozen'
_PIP_UV_LOCK_AND_SYNC = 'pip install "uv>=0.5,<1" && uv lock && uv sync --frozen'

_CI_PROVIDER_NAMES = {"github": "GitHub", "gitlab": "GitLab", "azure-devops": "Azure DevOps"}


def ci_provider_name(provider: str) -> str:
    """*provider*, a ``[ci] provider``, as a sentence names it."""
    return _CI_PROVIDER_NAMES.get(provider, f"the CI provider {provider!r}")


def ci_lock_refused(provider: str) -> str | None:
    """Why ``[ci] requirements_lock`` cannot be on with *provider*, a CI provider whose runs
    keep no lock Push reads, in words; ``None`` for GitHub, for no CI, which has no files to
    lock in, and for a provider Haute does not know, which is refused as such."""
    if provider in CI_LOCK_PROVIDERS or provider not in _CI_PROVIDER_NAMES:
        return None
    return (
        "[ci] requirements_lock is for GitHub and Azure DevOps: CI cannot make the package lock "
        f"on {_CI_PROVIDER_NAMES[provider]}, since the editor's Push cannot read a lock its runs "
        "keep. Make uv.lock and requirements.lock.txt where uv is installed and commit them, "
        "and take requirements_lock out of haute.toml."
    )


def _with_ci_lock(files: dict[str, str], ci: str, *, python_version: str) -> dict[str, str]:
    """*files*, GitHub's or Azure DevOps' generated set, for a project whose computers bar
    uv, where CI makes ``uv.lock`` and :data:`REQUIREMENTS_LOCK_FILE` (specs/pipeline-config,
    ``[ci] requirements_lock``): every check locks before it installs, the lint job's ruff
    block is :data:`_LOCK_AND_RUFF_CHECKS`, and a run keeps the lock it makes: on GitHub a
    push's run of the Package lock workflow (:func:`github_lock_yml`), on Azure DevOps a run
    of the pipeline started with :data:`AZURE_DEVOPS_LOCK_PARAMETER` on, whose job runs
    *python_version* (:func:`_azure_devops_with_lock_run`). No other job locks: a deploy
    installs the lock its commit holds, and no job may push. ``"none"`` has no files; a
    provider whose runs keep no lock Push reads (:data:`CI_LOCK_PROVIDERS`) raises
    ``ValueError``."""
    if not files:
        return files
    if ci not in CI_LOCK_PROVIDERS:
        raise ValueError(f"CI cannot make the package lock on {ci_provider_name(ci)}")
    ruff = _lint_block(ci, _RUFF_CHECKS, _RUFF_STEP_NAME)
    if sum(text.count(ruff) for text in files.values()) != 1:
        raise RuntimeError(f"{ci}'s generated files do not hold one lint job's ruff checks")
    checks = _lint_block(ci, _LOCK_AND_RUFF_CHECKS, _LOCK_AND_RUFF_STEP_NAME)
    files = {path: text.replace(ruff, checks) for path, text in files.items()}
    if ci == "azure-devops":
        return {
            path: _azure_devops_with_lock_run(text, python_version) for path, text in files.items()
        }
    files[f"{_GITHUB_SETUP_ACTION_DIR}/action.yml"] = github_setup_action_yml(lock=True)
    files[_GITHUB_CHECKS] = files[_GITHUB_CHECKS].replace(_GITHUB_SETUP, _GITHUB_SETUP_LOCKING)
    files[_GITHUB_LOCK_WORKFLOW] = github_lock_yml()
    return files


#: The sibling that ends the Validate stage of an Azure DevOps pipeline: the next stage, its
#: comment, or a template expression that inserts one, each at the stages' own depth.
_AZURE_NEXT_STAGE = re.compile(r"^  (?:# ──|- )", re.MULTILINE)


def _azure_devops_lock_stage(python_version: str) -> str:
    """The Package lock stage of an Azure DevOps pipeline, in a run only when it is started
    with :data:`AZURE_DEVOPS_LOCK_PARAMETER` on. Its job checks the commit out clean, since a
    kept agent's folder holds what the last run left and the lock is made from the commit's
    files alone; locks and installs, on *python_version*; and runs ``haute ci lock``. When
    that wrote a lock (the commit's is stale), the folder is kept as the run's artifact,
    named for the attempt so a run again never collides with an earlier one, and the job
    fails; a failure that wrote none keeps nothing."""
    from haute._package_lock import CI_LOCK_FOLDER

    return f"""\
  # ── Package lock (a run with the box ticked, by hand or by the editor's Push) ──
  # Such a run holds this stage alone, and every other run the stages after it: template
  # expressions put a run's stages in it as it is queued, so this one names no environment
  # or service connection and deploys nothing, on any branch. It keeps the lock it makes
  # with the run, for the editor's Push to bring in.
  - ${{{{ if eq(parameters.{AZURE_DEVOPS_LOCK_PARAMETER}, true) }}}}:
    - stage: {AZURE_DEVOPS_LOCK_STAGE}
      displayName: Package lock
      jobs:
        - job: lock
          displayName: Package lock
          timeoutInMinutes: 10
          pool:
            vmImage: ubuntu-latest
          steps:
            - checkout: self
              clean: true
            - task: UsePythonVersion@0
              inputs:
                versionSpec: "{python_version}"
            - script: {_PIP_UV_LOCK_AND_SYNC}
              displayName: Install dependencies
            - script: |
                {_LOCK_CHECK_COMMAND} && exit 0
                [ -d {CI_LOCK_FOLDER} ] && echo "##vso[task.setvariable variable=lockMade]true"
                exit 1
              displayName: Lock file check
            - publish: {CI_LOCK_FOLDER}
              artifact: {CI_LOCK_FOLDER}-$(System.JobAttempt)
              displayName: Keep the lock CI made
              condition: and(failed(), eq(variables['lockMade'], 'true'))
  - ${{{{ if ne(parameters.{AZURE_DEVOPS_LOCK_PARAMETER}, true) }}}}:
"""


_AZURE_DEVOPS_LOCK_PARAMETER_ENTRY = f"""\
  # Ticked, the run makes the package lock (uv.lock and requirements.lock.txt) and does
  # nothing else. Haute's Push starts such a run itself.
  - name: {AZURE_DEVOPS_LOCK_PARAMETER}
    displayName: Make the package lock
    type: boolean
    default: false
"""


def _azure_devops_with_lock_run(text: str, python_version: str) -> str:
    """*text*, an Azure DevOps pipeline whose lint job already holds the lock check, for a
    project whose computers bar uv: the Validate stage's jobs lock before they install, the
    pipeline takes :data:`AZURE_DEVOPS_LOCK_PARAMETER`, and a run holds the Package lock
    stage (:func:`_azure_devops_lock_stage`) when it is on and the stages *text* held when it
    is off, each nested under its template expression. A text that is not the generated
    pipeline's shape raises ``RuntimeError``."""

    def unexpected(what: str) -> RuntimeError:
        return RuntimeError(f"Azure DevOps' generated pipeline {what}")

    validate = text.find("  - stage: Validate\n")
    if validate < 0:
        raise unexpected("has no Validate stage")
    after = _AZURE_NEXT_STAGE.search(text, validate + 1)
    end = len(text) if after is None else after.start()
    stage = text[validate:end]
    if _PIP_UV_SYNC not in stage:
        raise unexpected("installs nothing in its Validate stage")
    text = text[:validate] + stage.replace(_PIP_UV_SYNC, _PIP_UV_LOCK_AND_SYNC) + text[end:]

    head, marker, stages = text.partition("\nstages:\n")
    if not marker or any(line and not line.startswith(" ") for line in stages.splitlines()):
        raise unexpected("does not end with its stages")
    declared = head.find("parameters:\n")
    if declared < 0:
        trigger = head.find("trigger:\n")
        if trigger < 0:
            raise unexpected("has no trigger")
        entry = f"parameters:\n{_AZURE_DEVOPS_LOCK_PARAMETER_ENTRY}\n"
        head = head[:trigger] + entry + head[trigger:]
    else:
        # After the parameters the pipeline has already: the block ends at its blank line.
        block_end = head.index("\n\n", declared) + 1
        head = head[:block_end] + _AZURE_DEVOPS_LOCK_PARAMETER_ENTRY + head[block_end:]
    return head + marker + _azure_devops_lock_stage(python_version) + textwrap.indent(stages, "  ")


def github_lock_yml() -> str:
    """The Package lock workflow (:data:`_GITHUB_LOCK_WORKFLOW`) of a project whose computers
    bar uv: on each push to a branch other than :data:`CI_PUBLISH_BRANCH` and the editor's
    save branches (:data:`_GITHUB_SAVE_BRANCHES`) that changes the project's packages,
    ``haute ci lock`` locks them, and a lock it finds stale is kept with the run as
    ``haute-lock-<attempt>``, named for the attempt so a run again never collides with an
    earlier one. The workflow and the setup action it runs are among the paths, so
    the push that brings them in starts its first run whatever else it changes. A push's run
    executes the pushed commit's own workflow file, with no merge, so the run that made a
    lock ran that commit's code: the editor's Push reads it from such a run alone
    (specs/pipeline-config, ``[ci] requirements_lock``). It reads the repository and pushes
    nothing."""
    from haute._package_lock import CI_LOCK_FOLDER

    watched = (
        "pyproject.toml",
        "uv.lock",
        REQUIREMENTS_LOCK_FILE,
        _GITHUB_LOCK_WORKFLOW,
        f"{_GITHUB_SETUP_ACTION_DIR}/action.yml",
    )
    paths = "".join(f"      - {name}\n" for name in watched)
    return f"""\
name: Package lock

on:
  push:
    branches-ignore: [{CI_PUBLISH_BRANCH}, "{_GITHUB_SAVE_BRANCHES}"]
    paths:
{paths}
permissions:
  contents: read

jobs:
  lock:
    name: Package lock
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - uses: {_CHECKOUT}
{_GITHUB_SETUP_LOCKING}      - name: Lock file check
        run: {_LOCK_CHECK_COMMAND}
      - name: Keep the lock CI made
        if: failure()
        uses: {_UPLOAD_ARTIFACT}
        with:
          name: {CI_LOCK_FOLDER}-${{{{ github.run_attempt }}}}
          path: {CI_LOCK_FOLDER}/
          if-no-files-found: ignore
"""


#: The job of a merge-to-main workflow that runs ci.yml's checks. It passes the credentials a
#: pipeline is resolved with (:data:`PIPELINE_READ_SECRETS`) and no other secret.
_GITHUB_VALIDATE_JOB = f"""\
  validate:
    name: Validate
    uses: ./.github/workflows/ci.yml
{_GITHUB_PASSED_SECRETS}"""
_DRY_RUN_CHECK = ("Dry-run deploy (score test quotes)", "uv run haute deploy --dry-run")
_APP_BUILD_CHECK = ("Build the app's release (score test quotes)", "uv run haute app build")
#: What tests the release built on a SQLite store made for the run (Control flow 39).
_APP_TEST = "uv run haute app test"


@dataclass(frozen=True)
class _ServerEngine:
    """A quote store's server engine as a workbench project's CI runs it for ``haute app
    test``: a throwaway service container, its port, the URL of the database its login makes
    the run's database from, that login and the container's own password, the check that it
    answers, and the system libraries its driver loads on the runner."""

    title: str
    image: str
    port: int
    url: str
    user: str
    #: The container's environment, its login's password among it.
    container_env: tuple[tuple[str, str], ...]
    health: str
    libraries: tuple[str, ...] = ()


#: The password of each engine's throwaway container, which nothing outside the job reaches.
_APP_TEST_PASSWORD = "Haute-app-test-1!"
_SERVER_ENGINES: Mapping[str, _ServerEngine] = {
    "sqlserver": _ServerEngine(
        "SQL Server",
        "mcr.microsoft.com/mssql/server:2022-latest",
        1433,
        "mssql+mssqlpython://{host}:1433/master?TrustServerCertificate=yes",
        "sa",
        (("ACCEPT_EULA", "Y"), ("MSSQL_SA_PASSWORD", _APP_TEST_PASSWORD)),
        "/opt/mssql-tools18/bin/sqlcmd -C -S localhost -U sa "
        f"-P '{_APP_TEST_PASSWORD}' -Q 'SELECT 1'",
        ("libltdl7", "libkrb5-3", "libgssapi-krb5-2"),
    ),
    "postgresql": _ServerEngine(
        "PostgreSQL",
        "postgres:16",
        5432,
        "postgresql+psycopg://{host}:5432/postgres",
        "postgres",
        (("POSTGRES_PASSWORD", _APP_TEST_PASSWORD),),
        "pg_isready -U postgres",
    ),
}


def _server_engine(store: str) -> _ServerEngine:
    engine = _SERVER_ENGINES.get(store)
    if engine is None:
        raise ValueError(f"Unknown quote store: {store}")
    return engine


def _libraries_script(engine: _ServerEngine, *, sudo: bool = True) -> str | None:
    """What installs the system libraries *engine*'s driver loads on an Ubuntu or Debian
    runner, with sudo unless it runs as root."""
    if not engine.libraries:
        return None
    run = "sudo " if sudo else ""
    return f"{run}apt-get update && {run}apt-get install -y --no-install-recommends " + " ".join(
        engine.libraries
    )


def _app_test_env(engine: _ServerEngine, host: str, indent: str) -> str:
    """The variables ``haute app test`` makes the run's store on *engine* from, at *host*."""
    return (
        f"{indent}HAUTE_APP_TEST_URL: {engine.url.format(host=host)}\n"
        f"{indent}HAUTE_APP_TEST_USER: {engine.user}\n"
        f'{indent}HAUTE_APP_TEST_PASSWORD: "{_APP_TEST_PASSWORD}"\n'
    )


def _container_env(engine: _ServerEngine, indent: str) -> str:
    return "".join(f'{indent}{name}: "{value}"\n' for name, value in engine.container_env)


#: The report a workbench project's ``haute app build`` writes of its test quotes
#: (``haute._workbench_test_quotes.REPORT_FILE``), which its validate jobs keep.
_TEST_QUOTES_REPORT = "test_quotes_report.md"
_GITHUB_TEST_QUOTES_UPLOAD = f"""\
      - name: Upload test quotes report
        if: always()
        uses: {_UPLOAD_ARTIFACT}
        with:
          name: test-quotes-report
          path: {_TEST_QUOTES_REPORT}
"""
#: What a workbench project's publish job runs once logged in to the registry.
_APP_PUBLISH = "uv run haute app build --push"
#: What rolls a hosted environment out (specs/workbench, Control flow 35).
_APP_ROLLOUT = "uv run haute app rollout"
#: What a workbench project's production job runs: the release staging runs, promoted.
_APP_PROMOTE = "uv run haute app rollout prod --from staging"
#: What compares staging's release with production's on production's saved quotes once staging
#: is rolled out (specs/workbench, Control flow 36), writing ``impact_report.md``.
_APP_IMPACT = "uv run haute app impact"
# Minutes a workbench project's publish job may run: it builds and pushes one image, rolls
# staging out, a recovery included, and prices the impact's sample; and the production job, a
# rollout and a recovery.
_PUBLISH_TIMEOUT_MINUTES = 60
_PRODUCTION_TIMEOUT_MINUTES = 45
# Minutes the dev stage may run: it builds and pushes one image and rolls dev out, a recovery
# included.
_DEV_TIMEOUT_MINUTES = 60
# The groups each environment's rollouts are serialised in, one at a time.
_STAGING_GROUP = "haute-app-staging"
_PRODUCTION_GROUP = "haute-app-prod"
_DEV_GROUP = "haute-app-dev"


def github_setup_action_yml(*, lock: bool = False) -> str:
    """The composite action that sets a project up on GitHub: uv with its cache, on the Python
    ``.python-version`` names, then the locked environment. With *lock*, for a project whose
    computers bar uv (:func:`_with_ci_lock`), it takes a ``lock`` input under which it locks
    the packages first, which the checks pass and no deploy does."""
    if not lock:
        return f"""\
name: Set up the project
description: Install uv and the locked dependencies, on the Python .python-version names.
runs:
  using: composite
  steps:
    - uses: {_SETUP_UV}
      with:
        enable-cache: true
    - run: uv sync --frozen
      shell: bash
"""
    return f"""\
name: Set up the project
description: Install uv and the locked dependencies, on the Python .python-version names.
inputs:
  lock:
    description: Lock the packages first, as the checks do where CI makes the lock.
    required: false
    default: "false"
runs:
  using: composite
  steps:
    - uses: {_SETUP_UV}
      with:
        enable-cache: true
    - if: inputs.lock == 'true'
      run: uv lock
      shell: bash
    - run: uv sync --frozen
      shell: bash
"""


def github_ci_yml() -> str:
    """An automated project's checks: :func:`_github_ci_yml` ending in the dry-run deploy."""
    return _github_ci_yml(_DRY_RUN_CHECK)


def github_app_ci_yml(store: str | None) -> str:
    """A workbench project's checks: :func:`_github_ci_yml` ending in the app's release build
    and the packaged app tested on SQLite, then tested again on *store*'s server engine in a
    service container (``haute app test``), but for a project whose hosted stores are files
    (*store* None)."""
    after = f"""\
      - name: Test the packaged app on SQLite
        run: {_APP_TEST}
"""
    checks = _github_ci_yml(_APP_BUILD_CHECK, report=True, after=after)
    if store is None:
        return checks
    engine = _server_engine(store)
    libraries = _libraries_script(engine)
    install = (
        f"      - name: Libraries for {engine.title}'s driver\n        run: {libraries}\n"
        if libraries
        else ""
    )
    server = f"""
  app-test-{store}:
    name: App test on {engine.title}
    runs-on: ubuntu-latest
    timeout-minutes: 20
    services:
      store:
        image: {engine.image}
        env:
{_container_env(engine, " " * 10)}        ports:
          - {engine.port}:{engine.port}
        options: >-
          --health-cmd "{engine.health}"
          --health-interval 10s --health-timeout 5s --health-retries 30
    steps:
{_GITHUB_SETUP_STEPS}
{install}      - name: Build the app's release
        run: uv run haute app build
{_github_read_env(())}      - name: Test the packaged app on {engine.title}
        env:
{_app_test_env(engine, "localhost", " " * 10)}        run: {_APP_TEST}
"""
    return checks + server


def _github_ci_yml(check: tuple[str, str], *, report: bool = False, after: str = "") -> str:
    """The checks for GitHub Actions, run on a pull request and called by the merge-to-main
    workflow, the pipeline validation ending in *check* and the steps *after* it, and with
    *report* keeping the test quotes' report whether it passes or fails. A called workflow
    holds no more than its caller gives it, so this asks for read access alone and names
    the secrets it may be given, which its one step that resolves the pipeline reads."""
    check_name, check_run = check
    upload = _GITHUB_TEST_QUOTES_UPLOAD if report else ""
    return f"""\
name: CI

on:
  pull_request:
    branches: [{CI_PUBLISH_BRANCH}]
  workflow_call:
{_GITHUB_CALLED_SECRETS}
permissions:
  contents: read

jobs:
  lint:
    name: Lint & Format
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
{_GITHUB_SETUP_STEPS}
{_GITHUB_RUFF_STEP}
  typecheck:
    name: Type Check
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
{_GITHUB_SETUP_STEPS}
      - run: uv run mypy .

  test:
    name: Test
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
{_GITHUB_SETUP_STEPS}
      - run: uv run pytest -v

  pipeline-validate:
    name: Pipeline Validation
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
{_GITHUB_SETUP_STEPS}
      - name: Lint pipeline
        run: uv run haute lint
      - name: {check_name}
        run: {check_run}
{_github_read_env(())}{after}{upload}"""


def github_deploy_yml(
    target: str,
    *,
    staging_suffix: str = DEFAULT_STAGING_ENDPOINT_SUFFIX,
) -> str:
    """:func:`_github_deploy_yml` with its staging steps on *staging_suffix*."""
    return _pin_staging_suffix(_github_deploy_yml(target), staging_suffix)


def _github_deploy_yml(target: str) -> str:
    """Merge-to-main deploy workflow for GitHub Actions.

    Runs automatically: validate (``ci.yml``'s checks), then one ``staging`` job, named
    :data:`STAGING_JOB_NAME`, that deploys staging, smoke-tests it and compares it with
    production (specs/deploy, One checked release per run). Production is a separate manual
    workflow (``deploy-production.yml``) so it works on GitHub Free without environment
    protection rules.

    For a target in :data:`PROMOTING_TARGETS` the job first refuses a run that has published
    its checked release already (``haute ci check-run``, given the workflow's token with
    ``actions: read``), hands the release record from step to step, and once it has passed
    publishes the impact analysis's record with its report as :data:`CHECKED_RELEASE_ARTIFACT`
    in the step :data:`PUBLISH_STEP_NAME`, which the production workflow takes; a failed job
    keeps its report under the attempt's name. Another target's job keeps its report whether
    it passes or fails, and a build-and-push-only target's stops after staging's image push:
    there is no updated service to smoke-test or compare.
    """
    promoting = target in PROMOTING_TARGETS
    checks = _check_commands(target)
    permissions = _GITHUB_READS_RUNS if promoting else ""
    check_run = (
        f"""\
      - name: {_CHECK_RUN_STEP_NAME}
        run: {_CHECK_RUN}
        env:
          GITHUB_TOKEN: ${{{{ github.token }}}}
"""
        if promoting
        else ""
    )
    verification = ""
    if checks is not None:
        smoke, impact = checks
        # What the production workflow is started with: a promoting target's takes this run,
        # another target's the commit it deployed.
        summary = (
            "      - name: Say which run production takes\n"
            "        run: >-\n"
            '          echo "To release what this run checked, start Deploy → Production with run '
            '$GITHUB_RUN_ID." >> "$GITHUB_STEP_SUMMARY"\n'
            if promoting
            else "      - name: Record deployed SHA\n"
            "        run: >-\n"
            '          echo "Staged commit: $GITHUB_SHA" >> "$GITHUB_STEP_SUMMARY"\n'
        )
        verification = f"""\
      - name: Score test quotes against staging endpoint
        run: {smoke}
      - name: Compare staging vs production predictions
        run: {impact}
{summary}"""
        if promoting:
            verification += f"""\
      - name: {PUBLISH_STEP_NAME}
        uses: {_UPLOAD_ARTIFACT}
        with:
          name: {CHECKED_RELEASE_ARTIFACT}
          path: |
            {_CHECKED_RECORD}
            {_IMPACT_REPORT}
          overwrite: false
          if-no-files-found: error
      - name: Upload impact report
        if: failure()
        uses: {_UPLOAD_ARTIFACT}
        with:
          name: impact-report-${{{{ github.run_attempt }}}}
          path: {_IMPACT_REPORT}
"""
        else:
            verification += f"""\
      - name: Upload impact report
        if: always()
        uses: {_UPLOAD_ARTIFACT}
        with:
          name: impact-report-${{{{ github.run_attempt }}}}
          path: {_IMPACT_REPORT}
"""

    return (
        _build_only_notice(target)
        + f"""\
name: Deploy

on:
  push:
    branches: [{CI_PUBLISH_BRANCH}]
    paths:
{_github_trigger_paths()}
  workflow_dispatch:

concurrency:
  group: deploy
  cancel-in-progress: false

jobs:
{_GITHUB_VALIDATE_JOB}

  staging:
    name: {STAGING_JOB_NAME}
    needs: validate
    runs-on: ubuntu-latest
    timeout-minutes: {_staging_timeout_minutes(target)}
{permissions}{_github_secrets_env(target)}
    steps:
{_GITHUB_SETUP_STEPS}
{check_run}{_github_login_step(target)}      - name: Deploy to staging
        run: {_staging_deploy_command(target)}
{_github_read_env(_target_secrets(target))}{verification}"""
    )


def github_deploy_prod_yml(
    target: str,
    *,
    production_environment: str = "",
) -> str:
    """:func:`_github_deploy_prod_yml` under *production_environment*."""
    return _github_deploy_prod_yml(target, _production_environment(production_environment))


def _github_deploy_prod_yml(target: str, environment: str) -> str:
    """Manual production deploy workflow for GitHub Actions.

    Triggered via the GitHub Actions UI (workflow_dispatch) after
    reviewing the impact report from the deploy workflow. Without an
    *environment* it works on GitHub Free, which offers a private repository
    no environments; with one, the job runs under it, so the reviewers
    configured on it gate the deploy.

    Accepts a ``sha`` input so the deployer can pin the exact commit
    that was staged and impact-analysed.  The workflow verifies that the
    checked-out HEAD matches, preventing accidental deployment of
    untested code. A target in :data:`PROMOTING_TARGETS` has
    :func:`_github_promote_prod_yml` instead, which builds nothing.
    """
    if target in PROMOTING_TARGETS:
        return _github_promote_prod_yml(target, environment)
    job_env = _github_secrets_env(target)
    release_tag = _release_tag_script(target, " " * 10)
    environment_line = f'    environment: "{environment}"\n' if environment else ""

    return (
        _build_only_notice(target)
        + f"""\
name: Deploy → Production

on:
  workflow_dispatch:
    inputs:
      sha:
        description: >
          Git SHA that was staged & impact-analysed.
          Leave blank to deploy current HEAD of main (less safe).
        required: false
        type: string

concurrency:
  group: deploy
  cancel-in-progress: false

permissions:
  contents: write

jobs:
  deploy-production:
    name: Deploy → Production
    runs-on: ubuntu-latest
{environment_line}    timeout-minutes: {_deploy_timeout_minutes(target)}
{job_env}
    steps:
      - uses: {_CHECKOUT}
      - name: Verify commit matches staged SHA
        if: inputs.sha != ''
        # The input reaches the script as a value, never as its text.
        env:
          STAGED_SHA: ${{{{ inputs.sha }}}}
        run: |
          if [ "$GITHUB_SHA" != "$STAGED_SHA" ]; then
            echo "::error::HEAD ($GITHUB_SHA) does not match" \\
              "staged SHA ($STAGED_SHA). Merge may have occurred since staging."
            exit 1
          fi
      - uses: ./{_GITHUB_SETUP_ACTION_DIR}
{_github_login_step(target)}      - name: Deploy to production
        run: {_DEPLOY_PRODUCTION}
{_github_read_env(_target_secrets(target))}      - name: Tag release
        run: |
          set -euo pipefail
{release_tag}
"""
    )


#: The file, under ``.github/workflows/``, of the workflow whose run production releases
#: (``github_deploy_yml``), which the production workflow's ``verify`` holds the run to.
_GITHUB_STAGING_WORKFLOW = "deploy-staging.yml"

#: The script of the production workflow's ``verify`` step (specs/pipeline-config, GitHub's
#: production workflow): Python's standard library alone, run as ``shell: python3 {0}`` and
#: given the workflow's token, the repository and the run to release (``RUN``) as environment
#: values, so the input is never written into the script. It checks the run through GitHub's
#: API and downloads its checked release, then writes the run's commit and the impact
#: analysis's record as the step's outputs, only once every check has passed. Any other
#: answer, an HTTP error, a timeout or an answer that is not JSON ends it with exit 1 and a
#: message naming the check. The token goes to GitHub's API alone: the archive's redirect to
#: its storage is followed without it. Its constants come first, then
#: :data:`_GITHUB_API_HELPERS`, then the body.
#:
#: The helpers a verify step reads GitHub's API with, which the workbench's production
#: workflow's verify step shares (:data:`_GITHUB_ROLLOUT_VERIFY_SCRIPT`): ``REFUSED`` and
#: ``BRANCH`` come from the script's constants.
_GITHUB_API_HELPERS = r'''
TIMEOUT = 30
REDIRECTS = (301, 302, 303, 307, 308)
SHA = re.compile(r"[0-9a-f]{40}")


def refuse(message):
    """End the step with exit 1, saying why: REFUSED, then *message*."""
    sys.exit(f"{REFUSED}: {message}")


def variable(name):
    value = os.environ.get(name, "")
    if not value:
        refuse(f"{name} is not set: the workflow gives it to this step.")
    return value


API = variable("GITHUB_API_URL").rstrip("/")
REPOSITORY = variable("GITHUB_REPOSITORY")
TOKEN = variable("GITHUB_TOKEN")
OUTPUT = variable("GITHUB_OUTPUT")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is an answer to read, never followed with the token."""

    def redirect_request(self, *args, **kwargs):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def shown(value):
    """A value of GitHub's answer as a message shows it."""
    return json.dumps(value)[:80]


def get(url, what, token):
    """The status, headers and body of one GET of *url*, with the token when *token*."""
    headers = {}
    if token:
        headers = {
            "Authorization": f"Bearer {TOKEN}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
    try:
        request = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with OPENER.open(request, timeout=TIMEOUT) as response:
                return response.status, response.headers, response.read()
        except urllib.error.HTTPError as error:
            try:
                return error.code, error.headers, error.read()
            finally:
                error.close()
    except (OSError, ValueError, http.client.HTTPException) as error:
        reason = str(error) or type(error).__name__
        refuse(f"GitHub gave no answer to the request for {what}: {reason}")


def refused(status, body, what):
    """Refuse an answer of HTTP *status*, in GitHub's own message where it gave one."""
    try:
        message = json.loads(body.decode("utf-8")).get("message")
    except (ValueError, AttributeError):
        message = None
    said = f": {message.strip()[:300]}" if isinstance(message, str) and message.strip() else "."
    refuse(f"GitHub answered HTTP {status} to the request for {what}{said}")


def unknown(what, detail):
    refuse(f"GitHub's answer to the request for {what} is not one this check knows: {detail}.")


def read(path, what):
    """The JSON object GitHub's API answers the GET of *path* with."""
    status, _, body = get(f"{API}/{path}", what, token=True)
    if status != 200:
        refused(status, body, what)
    try:
        document = json.loads(body.decode("utf-8"))
    except ValueError:
        refuse(f"GitHub's answer to the request for {what} is not JSON.")
    if not isinstance(document, dict):
        refuse(f"GitHub's answer to the request for {what} is not a JSON object.")
    return document


def objects(value):
    return isinstance(value, list) and all(isinstance(entry, dict) for entry in value)


def count(value):
    return type(value) is int and value >= 0


def on_branch(repository, sha, subject, advice):
    """Refuse unless BRANCH holds *sha*, which *subject* names: GitHub compares it with
    BRANCH as identical, or BRANCH ahead of it, naming it as the compare's base."""
    what = f"the compare of {subject} with {BRANCH}"
    compare = read(f"{repository}/compare/{sha}...{BRANCH}", what)
    status = compare.get("status")
    if status not in ("identical", "ahead"):
        refuse(
            f"{subject} {sha} is not on {BRANCH} (GitHub compares it with {BRANCH} as "
            f"{shown(status)}): {advice}"
        )
    base = compare.get("base_commit")
    commit = base.get("sha") if isinstance(base, dict) else None
    if commit != sha:
        unknown(what, f"its base_commit is {shown(commit)}, not {sha}")


'''
_GITHUB_VERIFY_BODY = r'''
ADDRESS = re.compile(r"https://\S+/actions/runs/([0-9]+)(?:[/?#]\S*)?")


def run_id(given):
    """The run ID in *given*: the digits alone, or those after /actions/runs/ in an address."""
    if re.fullmatch(r"[0-9]+", given):
        return given
    address = ADDRESS.fullmatch(given)
    if address is None:
        refuse(
            f"it is given as {given!r}: give the {WORKFLOW} run to release as its address, or "
            "its run ID (the number after /runs/ in the address)."
        )
    return address.group(1)


def checked_run(repository, run):
    """The commit of *run* once it is a run of this repository's staging workflow, on the
    main branch, from this repository, whose commit main still holds."""
    what = f"the workflow {WORKFLOW}"
    workflow = read(f"{repository}/actions/workflows/{WORKFLOW}", what)
    if not count(workflow.get("id")):
        unknown(what, f"its id is {shown(workflow.get('id'))}")
    details = read(f"{repository}/actions/runs/{run}", f"run {run}")
    if details.get("workflow_id") != workflow["id"]:
        refuse(f"run {run} is not a run of {WORKFLOW}: give a run of the {WORKFLOW} workflow.")
    if details.get("head_branch") != BRANCH:
        refuse(f"run {run} ran on {shown(details.get('head_branch'))}, not {BRANCH}.")
    head_repository = details.get("head_repository")
    origin = head_repository.get("full_name") if isinstance(head_repository, dict) else None
    if origin != REPOSITORY:
        refuse(f"run {run} ran from {shown(origin)}, not from {REPOSITORY}.")
    head_sha = details.get("head_sha")
    if not isinstance(head_sha, str) or not SHA.fullmatch(head_sha):
        unknown(f"run {run}", f"its head_sha is {shown(head_sha)}")
    on_branch(
        repository, head_sha, f"run {run}'s commit", f"release a run of a commit {BRANCH} holds."
    )
    return head_sha


def staging_passed(repository, run):
    """Refuse unless the staging job of *run*'s latest attempt succeeded, every page of the
    attempt's jobs read."""
    what = f"the jobs of run {run}'s latest attempt"
    jobs = []
    page = 1
    while True:
        answer = read(f"{repository}/actions/runs/{run}/jobs?per_page=100&page={page}", what)
        total, listed = answer.get("total_count"), answer.get("jobs")
        if not count(total) or not objects(listed):
            unknown(what, "total_count is not a count or jobs is not a list of objects")
        jobs.extend(listed)
        if len(jobs) >= total:
            break
        if not listed:
            refuse(f"GitHub's listing of {what} ended at {len(jobs)} of the {total} it counts.")
        page += 1
    staging = [job for job in jobs if job.get("name") == STAGING]
    if len(staging) != 1:
        refuse(f"the latest attempt of run {run} holds {len(staging)} {STAGING} jobs, not one.")
    conclusion = staging[0].get("conclusion")
    if conclusion != "success":
        refuse(
            f"the {STAGING} job of run {run}'s latest attempt concluded {shown(conclusion)}, "
            "not success: release a run whose staging job passed."
        )


def checked_release(repository, run):
    """The impact analysis's record in *run*'s one checked release, read from its archive."""
    what = f"run {run}'s {ARTIFACT} artifacts"
    listing = read(f"{repository}/actions/runs/{run}/artifacts?name={ARTIFACT}", what)
    total, artifacts = listing.get("total_count"), listing.get("artifacts")
    if not count(total) or not objects(artifacts):
        unknown(what, "total_count is not a count or artifacts is not a list of objects")
    named = [artifact for artifact in artifacts if artifact.get("name") == ARTIFACT]
    if total == 0 or not named:
        refuse(f"run {run} holds no {ARTIFACT} artifact: its {STAGING} job published none.")
    if total != 1 or len(named) != 1:
        refuse(f"run {run} holds {total} {ARTIFACT} artifacts, not one.")
    expired = named[0].get("expired")
    if expired is True:
        refuse(f"run {run}'s {ARTIFACT} artifact has expired: start a new run.")
    if expired is not False:
        unknown(what, f"expired is {shown(expired)}")
    url = named[0].get("archive_download_url")
    if not isinstance(url, str) or not url.startswith(f"{API}/"):
        unknown(what, f"the archive is at {shown(url)}, not on GitHub's API")
    what = f"the archive of run {run}'s {ARTIFACT} artifact"
    status, headers, body = get(url, what, token=True)
    location = headers.get("Location") if status in REDIRECTS else None
    if not location:
        if status >= 400:
            refused(status, body, what)
        unknown(what, f"HTTP {status} is not a redirect to the archive's storage")
    status, _, archive = get(urllib.parse.urljoin(url, location), what, token=False)
    if status != 200:
        refused(status, archive, what)
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as opened:
            if RECORD not in opened.namelist():
                refuse(f"run {run}'s {ARTIFACT} artifact holds no {RECORD}.")
            text = opened.read(RECORD).decode("utf-8")
    except (zipfile.BadZipFile, zlib.error, EOFError, ValueError) as error:
        refuse(f"{what} is not a zip archive holding {RECORD}: {error}")
    record = text.removesuffix("\n")
    if "\n" in record or "\r" in record:
        refuse(f"run {run}'s {RECORD} is not one line.")
    try:
        document = json.loads(record)
    except ValueError:
        refuse(f"run {run}'s {RECORD} is not JSON.")
    if not isinstance(document, dict):
        refuse(f"run {run}'s {RECORD} is not a JSON object.")
    return record


def main():
    run = run_id(os.environ.get("RUN", "").strip())
    repository = f"repos/{REPOSITORY}"
    commit = checked_run(repository, run)
    staging_passed(repository, run)
    record = checked_release(repository, run)
    with open(OUTPUT, "a", encoding="utf-8", newline="\n") as output:
        output.write(f"commit={commit}\nrecord={record}\n")
    print(f"Run {run} of {commit} passed its checks: production releases its {ARTIFACT}.")


main()
'''
_GITHUB_VERIFY_SCRIPT = (
    "# Checks the Deploy run production is started with, then hands on its commit and record.\n"
    "import http.client\nimport io\nimport json\nimport os\nimport re\nimport sys\n"
    "import urllib.error\nimport urllib.parse\nimport urllib.request\nimport zipfile\n"
    "import zlib\n\n"
    f'WORKFLOW = "{_GITHUB_STAGING_WORKFLOW}"\n'
    f'BRANCH = "{CI_PUBLISH_BRANCH}"\n'
    f'STAGING = "{STAGING_JOB_NAME}"\n'
    f'ARTIFACT = "{CHECKED_RELEASE_ARTIFACT}"\n'
    f'RECORD = "{_CHECKED_RECORD}"\n'
    'REFUSED = "The run is not released"\n' + _GITHUB_API_HELPERS + _GITHUB_VERIFY_BODY
)

#: The body of the workbench production workflow's verify step: the commit given
#: (``COMMIT``, by its id, whole or shortened), or main's head (``GITHUB_SHA``) when none is,
#: resolved to its whole id through GitHub's API and held to main, then written as the step's
#: ``commit`` output, only once it passes.
_GITHUB_ROLLOUT_VERIFY_BODY = r'''
GIVEN = re.compile(r"[0-9a-f]{7,40}")


def given_commit():
    """The commit given, or the head of BRANCH, which the workflow runs from, when none is."""
    given = os.environ.get("COMMIT", "").strip().lower()
    if not given:
        return variable("GITHUB_SHA")
    if not GIVEN.fullmatch(given):
        refuse(
            f"the commit is given as {given!r}: give a commit of {BRANCH} by its id, or "
            f"leave it blank for the head of {BRANCH}."
        )
    return given


def main():
    repository = f"repos/{REPOSITORY}"
    given = given_commit()
    what = f"the commit {given}"
    found = read(f"{repository}/commits/{given}", what)
    sha = found.get("sha")
    if not isinstance(sha, str) or not SHA.fullmatch(sha) or not sha.startswith(given):
        unknown(what, f"its sha is {shown(sha)}")
    on_branch(
        repository, sha, "the commit", f"roll production out to a commit {BRANCH} holds."
    )
    with open(OUTPUT, "a", encoding="utf-8", newline="\n") as output:
        output.write(f"commit={sha}\n")
    print(f"{sha} is on {BRANCH}: production is rolled out to the release staging runs for it.")


main()
'''
_GITHUB_ROLLOUT_VERIFY_SCRIPT = (
    "# Checks main holds the commit production is rolled out to, then hands it on.\n"
    "import http.client\nimport json\nimport os\nimport re\nimport sys\n"
    "import urllib.error\nimport urllib.request\n\n"
    f'BRANCH = "{CI_PUBLISH_BRANCH}"\n'
    'REFUSED = "Production is not rolled out"\n' + _GITHUB_API_HELPERS + _GITHUB_ROLLOUT_VERIFY_BODY
)


def _github_promote_prod_yml(target: str, environment: str) -> str:
    """The production workflow of a target in :data:`PROMOTING_TARGETS`: production released
    to what a Deploy run's staging job checked, the run given by its address or ID
    (specs/deploy, Starting production).

    Its ``verify`` job, given no environment, no secret and the workflow token's
    ``actions: read`` and ``contents: read`` alone, checks the run and takes its checked
    release (:data:`_GITHUB_VERIFY_SCRIPT`), handing the commit and the record on as its
    outputs. The production job checks that commit out, sets the project up itself (the commit
    may predate the shared setup action), releases the record and uploads its own before the
    release tag is pushed. Nothing is built, so it logs in to no registry; it holds its
    target's own secrets and none to read a pipeline with, downloads nothing and calls no API,
    so run again on its own it releases what ``verify`` handed it.
    """
    job_env = _github_secrets_env(target)
    release_tag = _release_tag_script(target, " " * 10)
    environment_line = f'    environment: "{environment}"\n' if environment else ""
    verify = textwrap.indent(_GITHUB_VERIFY_SCRIPT, " " * 10)
    return f"""\
# Run by hand from the Actions tab with the Deploy run to release: production releases what
# that run's staging job checked, once the run is checked here.
name: Deploy → Production

on:
  workflow_dispatch:
    inputs:
      run:
        description: >
          The Deploy run to release: its address, or its run ID
          (the number after /runs/ in the address).
        required: true
        type: string

concurrency:
  group: deploy
  cancel-in-progress: false

permissions:
  contents: write

jobs:
  verify:
    name: Check the run
    runs-on: ubuntu-latest
    timeout-minutes: 10
{_GITHUB_READS_RUNS}    outputs:
      commit: ${{{{ steps.run.outputs.commit }}}}
      record: ${{{{ steps.run.outputs.record }}}}
    steps:
      - name: Check the run and take its checked release
        id: run
        shell: python3 {{0}}
        env:
          GITHUB_TOKEN: ${{{{ github.token }}}}
          RUN: ${{{{ inputs.run }}}}
        run: |
{verify}
  deploy-production:
    name: Staging → Production
    needs: verify
    runs-on: ubuntu-latest
{environment_line}    timeout-minutes: {_deploy_timeout_minutes(target)}
{job_env}
    steps:
      - uses: {_CHECKOUT}
        with:
          ref: ${{{{ needs.verify.outputs.commit }}}}
          # The whole history: the release is held to the commit production runs.
          fetch-depth: 0
      # Set up here, not through the shared action: this commit may predate it.
      - uses: {_SETUP_UV}
        with:
          enable-cache: true
      - run: uv sync --frozen
      - name: Write the checked release
        env:
          RECORD: ${{{{ needs.verify.outputs.record }}}}
        run: printf '%s' "$RECORD" > {_CHECKED_RECORD}
      - name: Release to production what the run checked
        run: {_production_command(target)}
      - name: Upload release record
        uses: {_UPLOAD_ARTIFACT}
        with:
          name: production-release-${{{{ github.run_attempt }}}}
          path: {_RELEASED_RECORD}
          if-no-files-found: error
      - name: Tag release
        run: |
          set -euo pipefail
{release_tag}
"""


# ── GitLab CI ────────────────────────────────────────────────────────

# The folder, under the project, that the GitLab pipeline keeps between runs and where
# it tells uv to put its package cache. GitLab caches only paths inside the project.
_GITLAB_UV_CACHE = ".cache/uv"

# What every GitLab job runs before its script: uv, then the locked environment.
_GITLAB_UV_SYNC = 'pip install "uv>=0.5,<1" && uv sync --frozen'

# The Docker a GitLab container deploy runs: the Docker-in-Docker service's version, and
# the static Docker CLI's, which the job installs since its Python image has none.
_GITLAB_DOCKER_VERSION = "29.9.2"


def _gitlab_docker_job(target: str) -> str:
    """The hidden job a container-based target's GitLab deploy jobs extend.

    The job image has no Docker, so a Docker-in-Docker service, reached over TLS, builds
    and pushes the image. The runner must be privileged and share ``/certs/client`` with
    the service, as GitLab.com's instance runners do. A job's ``before_script`` replaces
    the default one, so this one installs the Docker CLI, then runs the default's. The
    static CLI has no buildx: ``docker build`` uses the classic builder, which the
    generated Dockerfile's plain instructions suffice for. Empty for Databricks.
    """
    if target not in _CONTAINER_BASED_TARGETS:
        return ""
    cli = (
        "https://download.docker.com/linux/static/stable/$(uname -m)/"
        f"docker-{_GITLAB_DOCKER_VERSION}.tgz"
    )
    return f"""\
# ── Docker for the container deploys ──────────────────────────
# The job image has no Docker: the deploys build and push through a Docker-in-Docker
# service, which needs a privileged runner sharing /certs/client (GitLab.com's are).
.docker:
  services:
    - docker:{_GITLAB_DOCKER_VERSION}-dind
  variables:
    DOCKER_HOST: tcp://docker:2376
    DOCKER_TLS_CERTDIR: "/certs"
    DOCKER_TLS_VERIFY: "1"
    DOCKER_CERT_PATH: "/certs/client"
  before_script:
    - curl -fsSL "{cli}" | tar -xz -C /usr/local/bin --strip-components=1 docker/docker
    - {_GITLAB_UV_SYNC}

"""


def _gitlab_head(
    stages: Sequence[str], check: str, *, report: bool = False, after: Sequence[str] = ()
) -> str:
    """The head every GitLab pipeline Haute generates opens with: its *stages*, uv's cache and
    the default job, then the validate job, run on a merge request and on the default branch,
    ending in *check*, and with *report* keeping the test quotes' report whether it passes or
    fails."""
    stage_lines = "".join(f"  - {stage}\n" for stage in stages)
    after_lines = "".join(f"    - {line}\n" for line in after)
    artifacts = (
        f"  artifacts:\n    when: always\n    paths:\n      - {_TEST_QUOTES_REPORT}\n"
        if report
        else ""
    )
    return f"""\
stages:
{stage_lines}
variables:
  # uv keeps its package cache in ~/.cache/uv unless told otherwise; this points it
  # at the folder the cache below keeps between runs.
  UV_CACHE_DIR: "$CI_PROJECT_DIR/{_GITLAB_UV_CACHE}"

default:
  image: python:3.11
  cache:
    key: uv-$CI_COMMIT_REF_SLUG
    paths:
      - {_GITLAB_UV_CACHE}
  before_script:
    - {_GITLAB_UV_SYNC}

# ── Validate ──────────────────────────────────────────────────
lint:
  stage: validate
  timeout: 10 minutes
  script:
{_GITLAB_RUFF_ENTRY}    - uv run mypy .
    - uv run pytest -v
    - uv run haute lint
    - {check}
{after_lines}{artifacts}  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH
"""


def gitlab_ci_yml(
    target: str,
    *,
    python_version: str = DEFAULT_CI_PYTHON,
    staging_suffix: str = DEFAULT_STAGING_ENDPOINT_SUFFIX,
    production_environment: str = "",
) -> str:
    """:func:`_gitlab_ci_yml` on *python_version* and *staging_suffix*, production under
    *production_environment*."""
    text = _gitlab_ci_yml(target, _production_environment(production_environment))
    return _pin_staging_suffix(_pin_ci_python(text, python_version), staging_suffix)


def _gitlab_ci_yml(target: str, environment: str) -> str:
    """Combined CI + deploy pipeline for GitLab CI/CD.

    Uses GitLab stages to enforce ordering.  The ``deploy-production``
    job uses ``when: manual``, so someone who may run it must click to
    deploy; with an *environment* the job runs under it, so a protected
    environment's approvers gate it.

    Credentials are only available in the staging and production jobs (protected-branch
    jobs), not in the MR validation job.

    One ``staging`` job deploys staging, smoke-tests it and compares it with production
    (specs/deploy, One checked release per run). For a target in :data:`PROMOTING_TARGETS`
    its steps hand the release record on and it keeps the impact analysis's with its report;
    the production job needs that job alone, so it is given that job's artifacts and no
    other's, releases the record held to the release code the job is run with
    (``HAUTE_RELEASE_CODE``), and keeps its own record. A build-and-push-only target's staging
    job holds the deploy alone.
    """
    secrets_env = _gitlab_secrets_env(target)
    # A failed `haute ci release-tag` fails the entry only under pipefail, which the entry sets
    # itself, as the registry login does; no -u, since the job's entries share one shell.
    release_tag = f"      set -eo pipefail\n{_release_tag_script(target, ' ' * 6)}"
    environment_line = f'  environment: "{environment}"\n' if environment else ""
    promoting = target in PROMOTING_TARGETS
    checks = _check_commands(target)
    logs_in = target in _CONTAINER_BASED_TARGETS
    extends_docker = "  extends: .docker\n" if logs_in else ""
    login_entry = f"    - |\n{_registry_login_script(target, ' ' * 6)}\n" if logs_in else ""
    # A production job that releases staging's image builds nothing: no Docker, no login.
    builds = target not in SERVICE_UPDATED_TARGETS
    production_docker = extends_docker if builds else ""
    production_login = login_entry if builds else ""
    check_entries = "" if checks is None else "".join(f"    - {line}\n" for line in checks)
    kept = [_CHECKED_RECORD, _IMPACT_REPORT] if promoting else [_IMPACT_REPORT]
    staging_artifacts = (
        ""
        if checks is None
        else "  artifacts:\n    when: always\n    paths:\n"
        + "".join(f"      - {path}\n" for path in kept)
    )
    production_needs = "  needs:\n    - job: staging\n      artifacts: true\n" if promoting else ""
    # The whole history: the release is held to the commit production runs.
    production_history = '    GIT_DEPTH: "0"\n' if promoting else ""
    production_artifacts = (
        f"  artifacts:\n    when: always\n    paths:\n      - {_RELEASED_RECORD}\n"
        if promoting
        else ""
    )

    return (
        _build_only_notice(target)
        + _gitlab_head(["validate", "staging", "deploy-production"], _DRY_RUN_CHECK[1])
        + f"""\
{_gitlab_docker_job(target)}# ── Staging ───────────────────────────────────────────────────
staging:
{extends_docker}  stage: staging
  timeout: {_staging_timeout_minutes(target)} minutes
  resource_group: deploy
  variables:
{secrets_env}
  script:
{login_entry}    - {_staging_deploy_command(target)}
{check_entries}{staging_artifacts}  rules:
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH

# ── Production (manual approval) ─────────────────────────────
deploy-production:
{production_docker}  stage: deploy-production
{environment_line}  timeout: {_deploy_timeout_minutes(target)} minutes
  resource_group: deploy
{production_needs}  variables:
{production_history}{secrets_env}
  script:
{production_login}    - {_production_command(target, release_code=True)}
    - |
{release_tag}
{production_artifacts}  when: manual
  allow_failure: false
  rules:
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH
"""
    )


# ── Azure DevOps ─────────────────────────────────────────────────────


# The step that ends Azure DevOps' Validate stage: its script and display name.
_AZURE_DRY_RUN_CHECK = ("uv run haute deploy --dry-run", "Dry-run deploy")
_AZURE_APP_BUILD_CHECK = ("uv run haute app build", "Build the app's release")


def _azure_devops_head(
    check: tuple[str, str],
    *,
    sequential: bool = False,
    report: bool = False,
    store: str | None = None,
    app: bool = False,
    group: bool = False,
) -> str:
    """The head every Azure DevOps pipeline Haute generates opens with: its triggers and the
    Validate stage, run on a pull request and on a push to main, its pipeline validation
    ending in *check*, with *report* keeping the test quotes' report whether it passes or
    fails; *sequential* runs one deployment of an environment at a time, under the exclusive
    lock IT sets on it; with *app*, a workbench project's, the packaged app tested on SQLite
    after the check, and with *store* again on that server engine in a service container.
    Each step that resolves the pipeline is given :data:`PIPELINE_READ_SECRETS`, which the
    stage reads from the ``haute-credentials`` variable group with *group*, where the
    project has one, and from the pipeline's own variables without."""
    check_script, check_name = check
    read_env = _azure_devops_env(PIPELINE_READ_SECRETS, " " * 12)
    variables = "    variables:\n      - group: haute-credentials\n" if group else ""
    publish = (
        f"          - publish: {_TEST_QUOTES_REPORT}\n"
        "            artifact: test-quotes-report\n"
        "            condition: succeededOrFailed()\n"
        if report
        else ""
    )
    lock = (
        "\n# One rollout of an environment at a time, with an exclusive lock on it.\n"
        "lockBehavior: sequential\n"
        if sequential
        else ""
    )
    resources = ""
    tested = ""
    server_job = ""
    if app:
        tested = f"""\
          - script: {_APP_TEST}
            displayName: Test the packaged app on SQLite
"""
    if store is not None:
        engine = _server_engine(store)
        resources = f"""
resources:
  containers:
    - container: store
      image: {engine.image}
      ports:
        - {engine.port}:{engine.port}
      env:
{_container_env(engine, " " * 8)}"""
        libraries = _libraries_script(engine)
        install = (
            f"          - script: {libraries}\n"
            f"            displayName: Libraries for {engine.title}'s driver\n"
            if libraries
            else ""
        )
        server_job = f"""
      - job: app_test_{store}
        displayName: App test on {engine.title}
        timeoutInMinutes: 20
        pool:
          vmImage: ubuntu-latest
        services:
          store: store
        steps:
          - checkout: self
          - task: UsePythonVersion@0
            inputs:
              versionSpec: "3.11"
          - script: pip install "uv>=0.5,<1" && uv sync --frozen
            displayName: Install dependencies
{install}          - script: uv run haute app build
            displayName: Build the app's release
{read_env}          - script: {_APP_TEST}
            displayName: Test the packaged app on {engine.title}
            env:
{_app_test_env(engine, "localhost", " " * 14)}"""
    return f"""\
trigger:
  branches:
    include: [{CI_PUBLISH_BRANCH}]
  paths:
    include:
{_azure_devops_trigger_paths()}
{resources}
pr:
  branches:
    include: [{CI_PUBLISH_BRANCH}]

variables:
  CI: "true"
{lock}
stages:
  # ── Validate (runs on PR and push to main) ───────────────────
  - stage: Validate
{variables}    jobs:
      - job: lint
        displayName: Lint & Format
        timeoutInMinutes: 10
        pool:
          vmImage: ubuntu-latest
        steps:
          - checkout: self
          - task: UsePythonVersion@0
            inputs:
              versionSpec: "3.11"
          - script: pip install "uv>=0.5,<1" && uv sync --frozen
            displayName: Install dependencies
{_AZURE_RUFF_STEP}
      - job: typecheck
        displayName: Type Check
        timeoutInMinutes: 10
        pool:
          vmImage: ubuntu-latest
        steps:
          - checkout: self
          - task: UsePythonVersion@0
            inputs:
              versionSpec: "3.11"
          - script: pip install "uv>=0.5,<1" && uv sync --frozen
            displayName: Install dependencies
          - script: uv run mypy .
            displayName: Mypy

      - job: test
        displayName: Test
        timeoutInMinutes: 10
        pool:
          vmImage: ubuntu-latest
        steps:
          - checkout: self
          - task: UsePythonVersion@0
            inputs:
              versionSpec: "3.11"
          - script: pip install "uv>=0.5,<1" && uv sync --frozen
            displayName: Install dependencies
          - script: uv run pytest -v
            displayName: Pytest

      - job: pipeline_validate
        displayName: Pipeline Validation
        timeoutInMinutes: 10
        pool:
          vmImage: ubuntu-latest
        steps:
          - checkout: self
          - task: UsePythonVersion@0
            inputs:
              versionSpec: "3.11"
          - script: pip install "uv>=0.5,<1" && uv sync --frozen
            displayName: Install dependencies
          - script: uv run haute lint
            displayName: Lint pipeline
          - script: {check_script}
            displayName: {check_name}
{read_env}{tested}{publish}{server_job}"""


def _azure_cli_step(
    display_name: str,
    connection: str,
    lines: Sequence[str],
    indent: str,
    *,
    env: Sequence[str] = (),
) -> str:
    """An ``AzureCLI@2`` step of an Azure DevOps job, its dash *indent* deep: *lines* run by
    bash, signed in to Azure through the service connection *connection* as the step starts.

    The sign-in is the connection's, whichever way it was made. One made with workload
    identity federation can ask for a token it does not hold yet only in its first minutes,
    so a step runs one command that reaches Azure, which asks for its tokens as it starts.
    *env* names the pipeline variables the step is given (:func:`_azure_devops_env`).
    """
    script = "\n".join(f"{indent}      {line}" for line in lines)
    return f"""\
{indent}- task: AzureCLI@2
{indent}  displayName: {display_name}
{indent}  inputs:
{indent}    azureSubscription: "{connection}"
{indent}    scriptType: bash
{indent}    scriptLocation: inlineScript
{indent}    inlineScript: |
{script}
{_azure_devops_env(env, indent + "  ")}"""


#: The lines of an ``AzureCLI@2`` step that give ``haute app rollout`` and ``haute app impact``
#: the subscription the step's connection signs in to. Assigned, then exported: an export of
#: a command's output passes when the command fails.
_AZURE_CLI_SUBSCRIPTION = (
    'AZURE_SUBSCRIPTION_ID="$(az account show --query id --output tsv)"',
    "export AZURE_SUBSCRIPTION_ID",
)


def azure_devops_yml(
    target: str,
    *,
    python_version: str = DEFAULT_CI_PYTHON,
    staging_suffix: str = DEFAULT_STAGING_ENDPOINT_SUFFIX,
    production_environment: str = "",
    service_connection: str = DEFAULT_SERVICE_CONNECTION,
) -> str:
    """:func:`_azure_devops_yml` on *python_version* and *staging_suffix*, production under
    *production_environment*, ``production`` when it is empty, signed in to Azure through
    *service_connection* where *target* signs in there."""
    environment = _production_environment(production_environment) or _AZURE_PRODUCTION_ENVIRONMENT
    text = _azure_devops_yml(target, environment=environment, connection=service_connection)
    return _pin_staging_suffix(_pin_ci_python(text, python_version), staging_suffix)


def _azure_devops_yml(target: str, *, environment: str, connection: str) -> str:
    """Combined CI + deploy pipeline for Azure DevOps.

    Uses stages to enforce ordering.  The ``DeployProduction`` stage
    runs under *environment*, whose approval checks, configured in the
    portal, make a reviewer approve before production deployment proceeds.

    Credentials are read from an Azure DevOps variable group named
    ``haute-credentials`` - the env var names are identical to other
    CI providers. A target that signs in to Azure (:func:`uses_service_connection`) reads
    none: its registry logins, its deploys, which update the container app, and its smoke
    test and impact analysis, which read each app's address from Azure, are ``AzureCLI@2``
    steps under *connection*, and its stages name no group and its steps no secret of
    Azure's.

    The ``Staging`` stage is one deployment job, :data:`STAGING_JOB_NAME`, under the
    ``staging`` environment, deploying staging, smoke-testing it and comparing it with
    production (specs/deploy, One checked release per run); with ``lockBehavior:
    sequential`` and the exclusive lock IT sets on each environment, one run at a time
    changes or checks each. For a target in :data:`PROMOTING_TARGETS` the job first refuses a
    run that has published its checked release already (``haute ci check-run``, given the
    pipeline's token), hands the release record from step to step, and once it has passed
    publishes the impact analysis's record with its report as
    :data:`CHECKED_RELEASE_ARTIFACT`, in the step :data:`PUBLISH_STEP_NAME`; the production
    job downloads that artifact alone, releases its record and publishes its own before the
    release tag is pushed.
    """
    connected = uses_service_connection(target, "azure-devops")
    group = "" if connected else "    variables:\n      - group: haute-credentials\n"
    promoting = target in PROMOTING_TARGETS
    checks = _check_commands(target)
    # Both stages run a deployment job, whose steps nest under ``strategy: runOnce: deploy:``:
    # a step's dash 16 spaces in, its ``env:`` at 18 and that block's keys at 20.
    step = " " * 16
    secrets_env = _azure_devops_secrets_env(target, indent=" " * 20)
    release_tag = _release_tag_script(target, " " * 20)
    # The deploy resolves the pipeline, so it is given the credentials that takes beside
    # the target's own, which a target signed in through a service connection has none of.
    own_secrets = [] if connected else _target_secrets(target)
    deploy_secrets = [*own_secrets, *_read_secrets(own_secrets)]
    checked = f"$(Pipeline.Workspace)/{CHECKED_RELEASE_ARTIFACT}/{_CHECKED_RECORD}"
    production_command = _production_command(target, checked)
    # A production job that releases staging's artefact builds nothing and resolves no
    # pipeline: no registry login, and no credentials to read a pipeline with where it signs
    # in through the connection.
    builds = target not in PROMOTING_TARGETS

    def script(display_name: str, command: str, env: str = "") -> str:
        return f"{step}- script: {command}\n{step}  displayName: {display_name}\n{env}"

    secrets = f"{step}  env:\n{secrets_env}\n"
    deploy_staging = script(
        "Deploy staging",
        _staging_deploy_command(target),
        _azure_devops_env(deploy_secrets, step + "  "),
    )
    deploy_production = script(
        "Deploy production", production_command, _azure_devops_env(deploy_secrets, step + "  ")
    )
    smoke_step = impact_step = ""
    if checks is not None:
        smoke_step = script("Smoke test", checks[0], secrets)
        impact_step = script("Impact analysis", checks[1], secrets)
    if connected:
        name = _service_connection(connection)
        login_lines = _registry_login_lines(target, "azure-devops")
        login = _azure_cli_step("Log in to the registry", name, login_lines, step)

        # The deploy updates the container app, and the smoke test and the impact analysis
        # read each app's address from Azure: each is a task signed in through the
        # connection, given the subscription it signs in to.
        def reaching(display_name: str, command: str, env: Sequence[str] = ()) -> str:
            lines = ["set -eo pipefail", *_AZURE_CLI_SUBSCRIPTION, command]
            return _azure_cli_step(display_name, name, lines, step, env=env)

        deploy_staging = reaching("Deploy staging", _staging_deploy_command(target), deploy_secrets)
        deploy_production = reaching(
            "Deploy production", production_command, deploy_secrets if builds else ()
        )
        if checks is not None:
            smoke_step = reaching("Smoke test", checks[0])
            impact_step = reaching("Impact analysis", checks[1])
    elif target in _CONTAINER_BASED_TARGETS:
        login = f"""\
{step}- script: |
{_registry_login_script(target, " " * 20)}
{step}  displayName: Log in to the registry
{secrets}"""
    else:
        login = ""
    login_production = login if builds else ""
    check_run = (
        f"""\
{step}- script: {_CHECK_RUN}
{step}  displayName: {_CHECK_RUN_STEP_NAME}
{step}  env:
{step}    SYSTEM_ACCESSTOKEN: $(System.AccessToken)
"""
        if promoting
        else ""
    )
    staging_checkout = (
        f"{step}# Impact reads origin's release tags, which needs the pipeline's token.\n"
        f"{step}- checkout: self\n{step}  persistCredentials: true\n"
    )
    published = ""
    if promoting:
        # The artifact is a folder holding the impact analysis's record and its report.
        folder = CHECKED_RELEASE_ARTIFACT
        gather = f"mkdir -p {folder} && cp {_CHECKED_RECORD} {_IMPACT_REPORT} {folder}/"
        published = f"""\
{step}- script: {gather}
{step}  displayName: Gather the checked release
{step}- publish: {CHECKED_RELEASE_ARTIFACT}
{step}  artifact: {CHECKED_RELEASE_ARTIFACT}
{step}  displayName: {PUBLISH_STEP_NAME}
{step}  condition: succeeded()
"""
    if checks is not None:
        kept = "failed()" if promoting else "succeededOrFailed()"
        # A job stopped before the impact analysis wrote no report, and a publish of a missing
        # file fails, so the report is published only once a step has seen it there (on the
        # rehearsal rig, 13 December 2026, a staging stage check-run refused failed here too).
        published += f"""\
{step}- script: {_LOOK_FOR_REPORT}
{step}  displayName: Look for the impact report
{step}  condition: {kept}
{step}- publish: {_IMPACT_REPORT}
{step}  artifact: impact-report-$(System.JobAttempt)
{step}  displayName: Publish the impact report
{step}  condition: and({kept}, eq(variables.{_REPORT_WRITTEN}, 'yes'))
"""
    download = (
        f"{step}- download: current\n{step}  artifact: {CHECKED_RELEASE_ARTIFACT}\n"
        if promoting
        else ""
    )
    # The whole history: the release is held to the commit production runs.
    production_history = f"{step}  fetchDepth: 0\n" if promoting else ""
    receipt = (
        f"""\
{step}- publish: {_RELEASED_RECORD}
{step}  artifact: production-release-$(System.JobAttempt)
{step}  displayName: Publish the release record
"""
        if promoting
        else ""
    )
    install = f"""\
{step}- task: UsePythonVersion@0
{step}  inputs:
{step}    versionSpec: "3.11"
{step}- script: pip install "uv>=0.5,<1" && uv sync --frozen
{step}  displayName: Install dependencies
"""

    return (
        _build_only_notice(target)
        + _azure_devops_head(_AZURE_DRY_RUN_CHECK, sequential=True, group=not connected)
        + f"""\
  # ── Staging: deploy and check (only on push to main) ─────────
  - stage: Staging
    displayName: Deploy → Staging
    dependsOn: Validate
    condition: and(succeeded(), {_AZURE_ON_PUBLISH_BRANCH})
{group}    jobs:
      - deployment: staging
        displayName: {STAGING_JOB_NAME}
        timeoutInMinutes: {_staging_timeout_minutes(target)}
        pool:
          vmImage: ubuntu-latest
        environment: "staging"
        strategy:
          runOnce:
            deploy:
              steps:
{step}- download: none
{staging_checkout}{install}{check_run}{login}{deploy_staging}{smoke_step}{impact_step}{published}
  # ── Deploy to production (manual approval) ───────────────────
  - stage: DeployProduction
    displayName: Deploy → Production
    dependsOn: Staging
{group}    jobs:
      - deployment: deploy_production
        displayName: Deploy to production
        timeoutInMinutes: {_deploy_timeout_minutes(target)}
        pool:
          vmImage: ubuntu-latest
        environment: "{environment}"
        strategy:
          runOnce:
            deploy:
              steps:
{download}                # The release tag is pushed with the pipeline's token.
{step}- checkout: self
{step}  persistCredentials: true
{production_history}{install}{login_production}{deploy_production}{receipt}{step}- script: |
{step}    set -euo pipefail
{release_tag}
{step}  displayName: Tag release
"""
    )


# ── Every CI file of a provider ───────────────────────────────────────


#: The first line of every CI file Haute generates, its record in the project that the file
#: is Haute's: ``haute ci update`` and a re-run of ``haute init`` remove a file at one of
#: Haute's paths only when it holds this line, so a team's own workflow there is left (CLI-06).
CI_FILE_MARK = "# Generated by Haute: haute ci update writes this file again."


def _marked(files: dict[str, str]) -> dict[str, str]:
    """*files*, each headed by :data:`CI_FILE_MARK`."""
    return {path: f"{CI_FILE_MARK}\n{text}" for path, text in files.items()}


def is_haute_ci_file(text: str) -> bool:
    """Whether a CI file's *text* is one Haute generated: it holds :data:`CI_FILE_MARK`."""
    return CI_FILE_MARK in text


#: Every path Haute writes a CI file at, relative to the project root: both kinds of
#: project's, for every provider. A re-run of ``haute init`` and ``haute ci update`` remove
#: each one the set they write does not hold when Haute wrote it, so a switch of provider
#: (github -> gitlab, say) or of the kind of project leaves no orphaned workflow behind.
GENERATED_CI_FILES: tuple[str, ...] = (
    ".github/workflows/ci.yml",
    ".github/workflows/lock.yml",
    ".github/workflows/deploy-staging.yml",
    ".github/workflows/deploy-production.yml",
    ".github/workflows/release.yml",
    ".github/workflows/release-production.yml",
    ".github/workflows/release-dev.yml",
    ".github/actions/setup/action.yml",
    ".gitlab-ci.yml",
    "azure-pipelines.yml",
)


# The generated files whose triggers and conditions name CI_PUBLISH_BRANCH: GitHub's
# workflows and Azure DevOps's pipeline. GitLab's follows the project's default branch,
# whatever it is called, and the setup action runs only where a workflow calls it.
_PUBLISH_BRANCH_CI_FILES = tuple(
    rel
    for rel in GENERATED_CI_FILES
    if rel.startswith(".github/workflows/") or rel == "azure-pipelines.yml"
)


def ci_default_branch(read: Callable[[str], str | None]) -> str | None:
    """The default branch the CI files *read* finds need their repository to have:
    :data:`CI_PUBLISH_BRANCH` when one Haute wrote names it, ``None`` when none does (no CI
    of Haute's, the team's own files at those paths, or GitLab's, which runs from any
    default).

    *read* answers a path relative to the project root with the file's text, or ``None``
    where there is none: the files of a commit about to be published or of the project's
    folder, for the editor's Push (``haute._git_remote.DefaultNeeded``)."""
    for rel in _PUBLISH_BRANCH_CI_FILES:
        text = read(rel)
        if text is not None and is_haute_ci_file(text):
            return CI_PUBLISH_BRANCH
    return None


def ci_files(
    target: str,
    ci: str,
    *,
    python_version: str = DEFAULT_CI_PYTHON,
    staging_suffix: str = DEFAULT_STAGING_ENDPOINT_SUFFIX,
    production_environment: str = "",
    runner: str = "",
    service_connection: str = DEFAULT_SERVICE_CONNECTION,
    requirements_lock: bool = False,
) -> dict[str, str]:
    """The CI files ``haute init`` and ``haute ci update`` write for *ci*: path -> content.

    Paths are relative to the project root, in the order they are reported; ``"none"``
    has no files. GitLab's and Azure DevOps' jobs run *python_version*, the project's
    Python, and GitHub's the one its ``.python-version`` names; the staging deploy steps
    pass *staging_suffix*, its ``[ci.staging] endpoint_suffix``; and the production job runs under
    *production_environment*, its ``[ci.production] environment``, when it names one. Every
    job runs on *runner*, its ``[ci] runner``, when it names one (:func:`_pin_ci_runner`),
    and an Azure DevOps pipeline that signs in to Azure does so through
    *service_connection*, its ``[ci] service_connection``, which ``haute init`` writes as
    the default here. With *requirements_lock*, its ``[ci] requirements_lock``, CI makes the
    project's lock (:func:`_with_ci_lock`). Each file is headed by :data:`CI_FILE_MARK`.
    """
    files = _automated_ci_files(
        target,
        ci,
        python_version=python_version,
        staging_suffix=staging_suffix,
        production_environment=production_environment,
        service_connection=service_connection,
    )
    if requirements_lock:
        files = _with_ci_lock(files, ci, python_version=python_version)
    return _marked(_on_runner(files, ci, runner))


def _on_runner(files: dict[str, str], ci: str, runner: str) -> dict[str, str]:
    """*files*, *ci*'s generated set, each with its jobs on *runner*."""
    return {path: _pin_ci_runner(text, ci, runner) for path, text in files.items()}


def _automated_ci_files(
    target: str,
    ci: str,
    *,
    python_version: str,
    staging_suffix: str,
    production_environment: str,
    service_connection: str,
) -> dict[str, str]:
    if ci == "github":
        return {
            ".github/workflows/ci.yml": github_ci_yml(),
            f".github/workflows/{_GITHUB_STAGING_WORKFLOW}": github_deploy_yml(
                target,
                staging_suffix=staging_suffix,
            ),
            ".github/workflows/deploy-production.yml": github_deploy_prod_yml(
                target,
                production_environment=production_environment,
            ),
            f"{_GITHUB_SETUP_ACTION_DIR}/action.yml": github_setup_action_yml(),
        }
    if ci == "gitlab":
        return {
            ".gitlab-ci.yml": gitlab_ci_yml(
                target,
                python_version=python_version,
                staging_suffix=staging_suffix,
                production_environment=production_environment,
            )
        }
    if ci == "azure-devops":
        return {
            "azure-pipelines.yml": azure_devops_yml(
                target,
                python_version=python_version,
                staging_suffix=staging_suffix,
                production_environment=production_environment,
                service_connection=service_connection,
            )
        }
    if ci == "none":
        return {}
    raise ValueError(f"Unknown CI provider: {ci}")


# ── A workbench project's CI/CD ───────────────────────────────────────


def _app_publish_notice(host: str) -> str:
    """The comment that heads a workbench project's release workflow: it publishes the app's
    image, rolls staging out to it, compares staging with production on saved quotes, and
    production follows by hand."""
    return (
        "# On a push to main this builds the underwriter app's image once, pushes it to the\n"
        "# registry [deploy.container] names and rolls the staging app on\n"
        f"# {_get_target(host)['label']} out to it (haute app rollout), then prices a sample\n"
        "# of production's saved quotes on both apps (haute app impact, its report kept as\n"
        "# impact_report.md). Production is rolled out by hand to the release staging runs.\n"
        "# [workbench.app.staging] and [workbench.app.prod] in haute.toml name the Container\n"
        "# Apps.\n"
    )


#: The publish, its output shown as it runs and kept in ``publish.log``, whose last line is
#: the image by digest; and the staging rollout to that image. One script on GitHub and
#: GitLab, a step each on Azure DevOps (:func:`_azure_devops_app_yml`): defined once, so no
#: provider's release reads the digest or names the rollout another way.
_PUBLISH_LINE = f"{_APP_PUBLISH} | tee publish.log"


def _rollout_lines(environment: str) -> tuple[str, str]:
    """Shell lines rolling *environment*'s app out to the image by digest ``publish.log``'s
    last line names, what the publish printed last."""
    return ('image="$(tail -n 1 publish.log)"', f'{_APP_ROLLOUT} {environment} --image "$image"')


_STAGE_LINES = _rollout_lines("staging")
#: The dev stage's rollout: the dev app rolled out to the branch's image (specs/workbench, The
#: dev app).
_DEV_LINES = _rollout_lines("dev")


def _publish_and_stage_script(indent: str) -> str:
    """Shell lines, indented, that publish the app's image and roll staging out to the image by
    digest the publish prints last, its output shown as it runs and kept in ``publish.log``."""
    return _publish_and_roll_script(_STAGE_LINES, indent)


def _publish_and_dev_script(indent: str) -> str:
    """:func:`_publish_and_stage_script` for the dev app."""
    return _publish_and_roll_script(_DEV_LINES, indent)


def _publish_and_roll_script(rollout: Sequence[str], indent: str) -> str:
    lines = ["set -eo pipefail", _PUBLISH_LINE, *rollout]
    return "\n".join(indent + line for line in lines)


def github_release_yml(host: str) -> str:
    """A workbench project's merge-to-main workflow for GitHub Actions: ``ci.yml``'s checks,
    then publish the underwriter app's image once and roll staging out to it, logged in with
    *host*'s credentials, one staging rollout at a time."""
    job_env = _github_secrets_env(host)
    publish_env = _github_read_env(_target_secrets(host))
    return (
        _app_publish_notice(host)
        + f"""\
name: Release

on:
  push:
    branches: [{CI_PUBLISH_BRANCH}]
    paths:
{_github_trigger_paths()}
  workflow_dispatch:

concurrency:
  group: release
  cancel-in-progress: false

jobs:
{_GITHUB_VALIDATE_JOB}

  publish:
    name: Publish → Staging
    needs: validate
    # A manual run may pick any branch: only main's commits are published.
    if: github.ref == 'refs/heads/{CI_PUBLISH_BRANCH}'
    runs-on: ubuntu-latest
    timeout-minutes: {_PUBLISH_TIMEOUT_MINUTES}
    # One staging rollout at a time.
    concurrency:
      group: {_STAGING_GROUP}
      cancel-in-progress: false
{job_env}
    steps:
{_GITHUB_SETUP_STEPS}
{_github_login_step(host)}      - name: Publish the app's image and roll staging out
        run: |
{_publish_and_stage_script(" " * 10)}
{publish_env}      - name: Compare staging with production on saved quotes
        run: {_APP_IMPACT}
      - name: Upload impact report
        if: always()
        uses: {_UPLOAD_ARTIFACT}
        with:
          name: impact-report
          path: impact_report.md
"""
    )


def github_release_production_yml(host: str) -> str:
    """A workbench project's production rollout for GitHub Actions, run by hand from the
    Actions tab: production rolled out to the release staging runs for the commit chosen,
    main's head unless another is given, one production rollout at a time.

    Its ``verify`` job, given no secret and the workflow token's ``contents: read`` alone,
    holds the commit to main (:data:`_GITHUB_ROLLOUT_VERIFY_SCRIPT`) and hands its whole id
    on, so production's secrets never meet code main does not hold: the production job
    checks out that commit alone. It sets the project up itself, since that commit may
    predate the shared setup action."""
    job_env = _github_secrets_env(host)
    verify = textwrap.indent(_GITHUB_ROLLOUT_VERIFY_SCRIPT, " " * 10)
    return f"""\
# Run by hand from the Actions tab: rolls production out to the release staging runs,
# refusing when staging runs another commit than the one given (main's head when blank).
name: Release → Production

on:
  workflow_dispatch:
    inputs:
      commit:
        description: >
          The commit staging runs, which production is rolled out to.
          Leave blank for the head of main.
        required: false
        type: string

concurrency:
  group: {_PRODUCTION_GROUP}
  cancel-in-progress: false

jobs:
  verify:
    name: Check the commit
    if: github.ref == 'refs/heads/{CI_PUBLISH_BRANCH}'
    runs-on: ubuntu-latest
    timeout-minutes: 10
    permissions:
      contents: read
    outputs:
      commit: ${{{{ steps.commit.outputs.commit }}}}
    steps:
      - name: Check main holds the commit
        id: commit
        shell: python3 {{0}}
        env:
          GITHUB_TOKEN: ${{{{ github.token }}}}
          COMMIT: ${{{{ inputs.commit }}}}
        run: |
{verify}
  production:
    name: Staging → Production
    needs: verify
    if: github.ref == 'refs/heads/{CI_PUBLISH_BRANCH}'
    runs-on: ubuntu-latest
    timeout-minutes: {_PRODUCTION_TIMEOUT_MINUTES}
{job_env}
    steps:
      - uses: {_CHECKOUT}
        with:
          ref: ${{{{ needs.verify.outputs.commit }}}}
      # Set up here, not through the shared action: this commit may predate it.
      - uses: {_SETUP_UV}
        with:
          enable-cache: true
      - run: uv sync --frozen
      - name: Roll production out to the release staging runs
        run: {_APP_PROMOTE}
"""


def github_release_dev_yml(host: str) -> str:
    """A workbench project's dev stage for GitHub Actions, run by hand from the Actions tab on
    the branch chosen there: that commit's image published and the dev app rolled out to it,
    signed in with the dev stage's own secrets (:func:`_github_dev_secrets_env`), one dev
    rollout at a time, a secret the repository lacks ending it before the registry login
    (:func:`_github_dev_sign_in_lines`). It waits on no check: the branch's pull request runs
    them, and the publish runs the release's own."""
    login = "\n".join(
        " " * 10 + line for line in (*_github_dev_sign_in_lines(host), *_registry_login_lines(host))
    )
    return f"""\
# Run by hand from the Actions tab on the branch to try: builds that commit's underwriter
# app image, pushes it to the registry [deploy.container] names and rolls the dev app
# [workbench.app.dev] names out to it (haute app rollout dev), signed in with the DEV_
# secrets.
name: Release → Dev

on:
  workflow_dispatch:

concurrency:
  group: {_DEV_GROUP}
  cancel-in-progress: false

jobs:
  dev:
    name: Publish → Dev
    runs-on: ubuntu-latest
    timeout-minutes: {_DEV_TIMEOUT_MINUTES}
{_github_dev_secrets_env(host)}
    steps:
{_GITHUB_SETUP_STEPS}
      - name: Log in to the registry
        run: |
{login}
      - name: Publish the app's image and roll dev out
        run: |
{_publish_and_dev_script(" " * 10)}
{_github_read_env(_target_secrets(host))}"""


def gitlab_app_ci_yml(
    host: str, store: str | None, *, python_version: str = DEFAULT_CI_PYTHON
) -> str:
    """:func:`_gitlab_app_ci_yml` on *python_version*."""
    return _pin_ci_python(_gitlab_app_ci_yml(host, store), python_version)


def _gitlab_dev_job(host: str) -> str:
    """The dev stage on GitLab: ``deploy-dev``, run by hand in a merge request's pipeline, on
    the default branch, or in a pipeline run by hand on any branch (Run pipeline, the source
    ``web``, which no other job's rules name: on a branch other than the default it is the only
    job), waiting on no job and allowed to fail so no pipeline waits on it, signed in with the
    dev stage's own variables
    (:func:`_gitlab_dev_sign_in_lines`), which its script's first entry exports before the
    registry login; GitLab runs a job's entries in one shell, so the later ones have them."""
    manual = "      when: manual\n      allow_failure: true\n"
    # An unset variable's `${NAME:?...}` ends the shell whatever its options.
    login = [*_gitlab_dev_sign_in_lines(host), *_registry_login_lines(host)]
    login_script = "\n".join(" " * 6 + line for line in login)
    return f"""\
# ── Publish → Dev (by hand) ───────────────────────────────────
deploy-dev:
  extends: .docker
  stage: dev
  needs: []
  timeout: {_DEV_TIMEOUT_MINUTES} minutes
  resource_group: {_DEV_GROUP}
  script:
    - |
{login_script}
    - |
{_publish_and_dev_script(" " * 6)}
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
{manual}    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH
{manual}    - if: $CI_PIPELINE_SOURCE == "web"
{manual}
"""


def _gitlab_app_test_job(store: str | None) -> str:
    """The validate job testing the packaged app on *store*'s server engine, a throwaway
    service reached as ``store``; none for a project whose hosted stores are files."""
    if store is None:
        return ""
    engine = _server_engine(store)
    libraries = _libraries_script(engine, sudo=False)
    install = f"    - {libraries}\n" if libraries else ""
    return f"""\
app-test-{store}:
  stage: validate
  timeout: 20 minutes
  services:
    - name: {engine.image}
      alias: store
      variables:
{_container_env(engine, " " * 8)}  variables:
{_app_test_env(engine, "store", " " * 4)}  script:
{install}    - uv run haute app build
    - {_APP_TEST}
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH

"""


def _gitlab_app_ci_yml(host: str, store: str | None) -> str:
    """A workbench project's pipeline for GitLab CI/CD: validate on a merge request and on the
    default branch; on the default branch publish the underwriter app's image once and roll
    staging out to it, and roll production out by hand, logged in with *host*'s credentials,
    each environment's rollouts one at a time; and the dev stage, run by hand
    (:func:`_gitlab_dev_job`)."""
    secrets_env = _gitlab_secrets_env(host)
    dev_job = _gitlab_dev_job(host)
    return (
        _app_publish_notice(host)
        + _gitlab_head(
            ["validate", "dev", "publish", "production"],
            _APP_BUILD_CHECK[1],
            report=True,
            after=[_APP_TEST],
        )
        + _gitlab_app_test_job(store)
        + f"""\
{_gitlab_docker_job(host)}{dev_job}# ── Publish → Staging ─────────────────────────────────────────
publish:
  extends: .docker
  stage: publish
  timeout: {_PUBLISH_TIMEOUT_MINUTES} minutes
  resource_group: {_STAGING_GROUP}
  variables:
{secrets_env}
  script:
    - |
{_registry_login_script(host, " " * 6)}
    - |
{_publish_and_stage_script(" " * 6)}
    - {_APP_IMPACT}
  artifacts:
    when: always
    paths:
      - impact_report.md
  rules:
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH

# ── Staging → Production (by hand) ────────────────────────────
deploy-production:
  stage: production
  timeout: {_PRODUCTION_TIMEOUT_MINUTES} minutes
  resource_group: {_PRODUCTION_GROUP}
  variables:
{secrets_env}
  script:
    - {_APP_PROMOTE}
  when: manual
  allow_failure: false
  rules:
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH
"""
    )


def azure_devops_app_yml(
    host: str,
    store: str | None,
    *,
    python_version: str = DEFAULT_CI_PYTHON,
    service_connection: str = DEFAULT_SERVICE_CONNECTION,
    dev_service_connection: str = DEFAULT_DEV_SERVICE_CONNECTION,
) -> str:
    """:func:`_azure_devops_app_yml` on *python_version*, signed in to Azure through
    *service_connection*, and its dev stage through *dev_service_connection*."""
    return _pin_ci_python(
        _azure_devops_app_yml(
            host,
            store,
            _service_connection(service_connection),
            _service_connection(dev_service_connection),
        ),
        python_version,
    )


#: The run parameter whose box, ticked when the pipeline is run by hand, puts the dev stage
#: in that run (specs/workbench, The dev app).
AZURE_DEVOPS_DEV_PARAMETER = "deployToDev"
_AZURE_DEVOPS_DEV_PARAMETERS = f"""\
# Run the pipeline by hand on a branch with this ticked to deploy it to the dev app.
parameters:
  - name: {AZURE_DEVOPS_DEV_PARAMETER}
    displayName: Deploy this branch to the dev app
    type: boolean
    default: false

"""


def _azure_devops_dev_stage(host: str, connection: str) -> str:
    """The dev stage on Azure DevOps: ``DeployDev``, in a run only when the pipeline is run by
    hand with :data:`AZURE_DEVOPS_DEV_PARAMETER` ticked, inserted by a template expression,
    since Azure DevOps checks every environment and service connection a run names as it is
    queued: a stage always there, started by hand, would fail every run of a project without
    the ``dev`` environment and the dev connection (rehearsed: ``Job dev: Environment dev
    could not be found`` refused such a pipeline before any stage ran). ``dependsOn: []``, so
    it waits on no check, and a deployment under the ``dev`` environment whose exclusive lock
    keeps its rollouts one at a time. Its two ``AzureCLI@2`` steps, the publish and the
    rollout, sign in through *connection*, the dev stage's own."""
    # The steps sit two deeper than the publish stage's, the stage being nested under the
    # template expression.
    step = " " * 18
    publish = _azure_cli_step(
        "Publish the branch's image",
        connection,
        [*_registry_login_lines(host, "azure-devops"), _PUBLISH_LINE],
        step,
        env=PIPELINE_READ_SECRETS,
    )
    roll = _azure_cli_step(
        "Roll dev out",
        connection,
        ["set -eo pipefail", *_AZURE_CLI_SUBSCRIPTION, *_DEV_LINES],
        step,
    )
    stage = f"""\
- stage: DeployDev
  displayName: Publish → Dev
  dependsOn: []
  jobs:
    - deployment: dev
      displayName: Publish the app's image and roll dev out
      timeoutInMinutes: {_DEV_TIMEOUT_MINUTES}
      pool:
        vmImage: ubuntu-latest
      environment: "dev"
      strategy:
        runOnce:
          deploy:
            steps:
              - checkout: self
              - task: UsePythonVersion@0
                inputs:
                  versionSpec: "3.11"
              - script: pip install "uv>=0.5,<1" && uv sync --frozen
                displayName: Install dependencies
"""
    # Nested under the template expression, four spaces in, the steps at the publish
    # stage's depth.
    inserted = textwrap.indent(stage, " " * 4) + publish + roll
    return f"""
  # ── Publish → Dev (a run by hand with the box ticked, on any branch) ──
  # In the run only when the box is ticked: Azure DevOps checks every environment and
  # service connection a run names as it is queued, so a stage always there would fail
  # every run while the dev environment or connection does not exist. It waits on no check.
  - ${{{{ if eq(parameters.{AZURE_DEVOPS_DEV_PARAMETER}, true) }}}}:
{inserted}"""


def _azure_devops_app_yml(
    host: str, store: str | None, connection: str, dev_connection: str
) -> str:
    """A workbench project's pipeline for Azure DevOps: validate on a pull request and on a push
    to main; on main publish the underwriter app's image once and roll staging out to it, and
    roll production out by hand (``trigger: manual``), each a deployment under its
    environment, whose exclusive lock keeps its rollouts one at a time. The production stage
    names no ``dependsOn``, which Azure DevOps refuses on a stage started by hand: its
    ``condition`` holds it to main, and ``haute app rollout prod --from staging`` to the
    commit staging runs.

    The pipeline holds no secret: each step that reaches Azure is an ``AzureCLI@2`` task under
    the service connection *connection* (:func:`_azure_cli_step`), the publish, the rollout
    and the impact each a step of its own, so each command asks for its tokens within
    seconds of its step's sign-in. The dev stage follows (:func:`_azure_devops_dev_stage`), in
    a run by hand with its box ticked, its steps under *dev_connection* alone.
    """
    if not uses_service_connection(host, "azure-devops"):
        raise ValueError(f"Azure DevOps has no sign-in for the app host {host}")
    head = _azure_devops_head(
        _AZURE_APP_BUILD_CHECK, sequential=True, report=True, app=True, store=store
    )
    step = " " * 16
    publish = _azure_cli_step(
        "Publish the app's image",
        connection,
        [*_registry_login_lines(host, "azure-devops"), _PUBLISH_LINE],
        step,
        env=PIPELINE_READ_SECRETS,
    )
    stage = _azure_cli_step(
        "Roll staging out",
        connection,
        [
            "set -eo pipefail",
            *_AZURE_CLI_SUBSCRIPTION,
            *_STAGE_LINES,
        ],
        step,
    )
    impact = _azure_cli_step(
        "Compare staging with production on saved quotes",
        connection,
        ["set -eo pipefail", *_AZURE_CLI_SUBSCRIPTION, _APP_IMPACT],
        step,
    )
    promote = _azure_cli_step(
        "Roll production out",
        connection,
        ["set -eo pipefail", *_AZURE_CLI_SUBSCRIPTION, _APP_PROMOTE],
        step,
    )
    dev_stage = _azure_devops_dev_stage(host, dev_connection)
    return (
        _app_publish_notice(host)
        + _AZURE_DEVOPS_DEV_PARAMETERS
        + head
        + f"""\
  # ── Publish → Staging (only on push to main) ─────────────────
  - stage: Publish
    displayName: Publish → Staging
    dependsOn: Validate
    condition: and(succeeded(), {_AZURE_ON_PUBLISH_BRANCH})
    jobs:
      - deployment: publish
        displayName: Publish the app's image and roll staging out
        timeoutInMinutes: {_PUBLISH_TIMEOUT_MINUTES}
        pool:
          vmImage: ubuntu-latest
        environment: "staging"
        strategy:
          runOnce:
            deploy:
              steps:
                - checkout: self
                - task: UsePythonVersion@0
                  inputs:
                    versionSpec: "3.11"
                - script: pip install "uv>=0.5,<1" && uv sync --frozen
                  displayName: Install dependencies
{publish}{stage}{impact}                - publish: impact_report.md
                  artifact: impact-report
                  condition: succeededOrFailed()

  # ── Staging → Production (by hand) ───────────────────────────
  # A stage started by hand takes no dependsOn, which Azure DevOps refuses beside
  # `trigger: manual`: it runs when someone starts it, on main alone, and the rollout
  # itself refuses a commit staging does not run.
  - stage: DeployProduction
    displayName: Staging → Production
    trigger: manual
    condition: {_AZURE_ON_PUBLISH_BRANCH}
    jobs:
      - deployment: production
        displayName: Roll production out to the release staging runs
        timeoutInMinutes: {_PRODUCTION_TIMEOUT_MINUTES}
        pool:
          vmImage: ubuntu-latest
        environment: "{_AZURE_PRODUCTION_ENVIRONMENT}"
        strategy:
          runOnce:
            deploy:
              steps:
                - checkout: self
                - task: UsePythonVersion@0
                  inputs:
                    versionSpec: "3.11"
                - script: pip install "uv>=0.5,<1" && uv sync --frozen
                  displayName: Install dependencies
{promote}{dev_stage}"""
    )


def ci_server_engine(environments: Sequence[StoreEnvironment]) -> str | None:
    """The server engine a workbench project's CI tests its packaged app on: the provider of
    production's quote store, else of staging's, while it is a server's; None for hosted
    stores that are files."""
    from haute._workbench_config import FILE_PROVIDERS

    for name in reversed(HOSTED_ENVIRONMENTS):
        held = next((each for each in environments if each.name == name), None)
        if held is not None and held.provider not in FILE_PROVIDERS:
            return held.provider
    return None


def workbench_ci_files(
    host: str,
    ci: str,
    *,
    store: str | None,
    python_version: str = DEFAULT_CI_PYTHON,
    runner: str = "",
    service_connection: str = DEFAULT_SERVICE_CONNECTION,
    requirements_lock: bool = False,
    dev_service_connection: str = DEFAULT_DEV_SERVICE_CONNECTION,
) -> dict[str, str]:
    """The CI files a workbench ``haute init`` and ``haute ci update`` write for *ci*: path ->
    content, in the order they are reported; ``"none"`` has none. They validate the project and
    the app's release on every change; on the default branch they publish the underwriter
    app's image, roll staging out to it and compare it with production on saved quotes, and
    roll production out by hand, logged in with *host*'s credentials; none deploys an
    endpoint. They also hold the dev stage, the same with a dev app or without one, run by
    hand on any branch, rolling the dev app out to that branch's image signed in with its own
    credentials (the ``DEV_`` secrets, or on Azure DevOps *dev_service_connection*), and
    failing where the project has no dev app set up (specs/workbench, The dev app). Each
    tests the packaged app before any host sees it, on SQLite and on *store*'s
    server engine, none when *store* is None (``haute app test``, :func:`ci_server_engine`).
    GitLab's and Azure DevOps' jobs run *python_version*, the project's Python, and GitHub's
    the one its ``.python-version`` names. Every job runs on *runner*, the project's ``[ci]
    runner``, when it names one (:func:`_pin_ci_runner`), and Azure DevOps' signs in to Azure
    through *service_connection*, its ``[ci] service_connection``, which ``haute init``
    writes as the default here. With *requirements_lock*, its ``[ci] requirements_lock``, CI
    makes the project's lock (:func:`_with_ci_lock`). Each file is headed by
    :data:`CI_FILE_MARK`."""
    from haute._workbench_config import APP_HOSTS

    if host not in APP_HOSTS:
        raise ValueError(f"Unknown app host: {host}")
    files = _workbench_ci_files(
        host,
        ci,
        store=store,
        python_version=python_version,
        service_connection=service_connection,
        dev_service_connection=dev_service_connection,
    )
    if requirements_lock:
        files = _with_ci_lock(files, ci, python_version=python_version)
    return _marked(_on_runner(files, ci, runner))


def _workbench_ci_files(
    host: str,
    ci: str,
    *,
    store: str | None,
    python_version: str,
    service_connection: str,
    dev_service_connection: str,
) -> dict[str, str]:
    if ci == "github":
        return {
            ".github/workflows/ci.yml": github_app_ci_yml(store),
            ".github/workflows/release.yml": github_release_yml(host),
            ".github/workflows/release-production.yml": github_release_production_yml(host),
            ".github/workflows/release-dev.yml": github_release_dev_yml(host),
            f"{_GITHUB_SETUP_ACTION_DIR}/action.yml": github_setup_action_yml(),
        }
    if ci == "gitlab":
        return {".gitlab-ci.yml": gitlab_app_ci_yml(host, store, python_version=python_version)}
    if ci == "azure-devops":
        return {
            "azure-pipelines.yml": azure_devops_app_yml(
                host,
                store,
                python_version=python_version,
                service_connection=service_connection,
                dev_service_connection=dev_service_connection,
            )
        }
    if ci == "none":
        return {}
    raise ValueError(f"Unknown CI provider: {ci}")


# ── Pre-commit hook ───────────────────────────────────────────────────


#: The comment that marks a git pre-commit hook as Haute's, which ``haute init`` replaces; a
#: hook without it is the team's own, which it leaves as it is.
PRE_COMMIT_HOOK_MARK = "# Haute pre-commit hook"

#: The line the pre-commit hook prints, as a line of its own, when it finds no uv on its
#: PATH and so leaves the staged Python unchecked; a milestone's Commit says so in the editor
#: when Haute's hook printed it (``haute._git_transactions``). It promises no CI: a project
#: made with ``--ci none`` has none.
CHECKS_LEFT_TO_CI_NOTE = (
    "pre-commit: uv wasn't found on this hook's PATH, so ruff didn't check this commit; "
    "check it where uv is installed, such as CI, before merging"
)

#: What the hook adds, once, after ruff failed to fix or format a file: a uv that is on PATH
#: but cannot run (barred by a computer's policy, say) is told apart from none only by
#: being taken off PATH.
_UV_CANNOT_RUN_HINT = (
    "pre-commit: if uv can't run on this computer, take it off PATH; ruff's checks are "
    "then left to wherever uv is installed, such as CI"
)


def is_haute_hook(path: Path) -> bool:
    """Whether the git hook at *path* is Haute's, of any version: it holds the comment that
    marks Haute's hook. Another is the team's own, which ``haute init`` leaves as it is."""
    from haute._io import read_user_text

    return PRE_COMMIT_HOOK_MARK in read_user_text(path)


def pre_commit_hook() -> str:
    """Generate a Git pre-commit hook that fixes, formats and checks the staged Python.

    Each staged file's staged content goes through ruff's standard input: the fixes ruff
    makes safely, then its formatting, are written back to the index, so an unstaged hunk
    of a partially staged file stays out of the commit, and a file with nothing unstaged
    takes the result in the working tree too. The result is then checked, and each problem
    left, printed as ``<file>:<line>:<column>: <code> <message>`` of the content written, stops
    the commit, as does ruff failing to run.

    Ruff runs through uv. With Python staged and no uv on its PATH, as on a computer whose
    policy bars uv, the hook checks nothing: it prints :data:`CHECKS_LEFT_TO_CI_NOTE` and
    lets the commit through, the index and files untouched. A uv it finds but cannot run is
    ruff failing to run.
    """
    return f"""\
#!/bin/sh
{PRE_COMMIT_HOOK_MARK} - fix, format and check the staged Python with ruff.
# Installed by `haute init`. To reinstall: cp .githooks/pre-commit .git/hooks/
#
# Only what is staged is changed: a file's unstaged changes stay out of the commit. A
# problem ruff cannot fix safely stops the commit; fix it, or end its line with
# `# noqa: <code>` to keep it as it is.

# core.quotePath=false lists a non-ASCII name as it is; git still quotes a name holding a
# quote, a backslash or a control character, which this hook refuses rather than misread.
files=$(git -c core.quotePath=false diff --cached --name-only --diff-filter=ACMR -- '*.py')
[ -z "$files" ] && exit 0

# ruff runs through uv. With none on PATH, as where a computer's policy bars uv, nothing is
# checked here and the commit goes through, saying so; a uv found but unable to run stops it.
if ! command -v uv >/dev/null 2>&1; then
    echo "{CHECKS_LEFT_TO_CI_NOTE}" >&2
    exit 0
fi

work=$(mktemp -d) || exit 1
trap 'rm -rf "$work"' EXIT
status=0
unrun=no
while IFS= read -r file; do
    case $file in
        '"'*)
            echo "pre-commit: rename $file: its name holds a character git quotes" >&2
            status=1
            continue
            ;;
    esac
    git show ":$file" > "$work/staged" || {{ status=1; continue; }}
    # The fix pass's report of what is left is the check's below, said once: it is kept
    # and printed only when this pass fails. The formatter's warnings print as they come.
    fixed=yes
    if ! uv run ruff check --fix --exit-zero --quiet --stdin-filename "$file" \\
            < "$work/staged" > "$work/checked" 2> "$work/fix-errors"
    then
        cat "$work/fix-errors" >&2
        fixed=no
    elif ! uv run ruff format --stdin-filename "$file" < "$work/checked" > "$work/fixed"
    then
        fixed=no
    fi
    if [ "$fixed" = no ]; then
        echo "pre-commit: ruff could not fix and format $file" >&2
        status=1
        unrun=yes
        continue
    fi
    if ! cmp -s "$work/staged" "$work/fixed"; then
        # Nothing unstaged: the working tree takes the result as the index does.
        git diff --quiet -- "$file" && whole=yes || whole=no
        mode=$(git ls-files --stage -- "$file" | cut -d ' ' -f 1)
        blob=$(git hash-object -w --stdin < "$work/fixed") &&
            git update-index --cacheinfo "$mode,$blob,$file" || {{ status=1; continue; }}
        [ "$whole" = yes ] && git checkout-index --force -- "$file"
    fi
    # What is left, at the lines of the content just written.
    uv run ruff check --quiet --output-format=concise --stdin-filename "$file" \\
        < "$work/fixed" >&2 || status=1
done <<EOF
$files
EOF
[ "$unrun" = yes ] && echo "{_UV_CANNOT_RUN_HINT}" >&2
exit $status
"""


# ── Starter files ─────────────────────────────────────────────────────


def starter_pipeline(name: str) -> str:
    """Generate a valid, discoverable pipeline with an empty canvas.

    It opens with the docstring codegen writes, so the first save keeps it as it is.
    """
    return f'''\
"""Pipeline: {name}"""

import haute

pipeline = haute.Pipeline("{name}")
'''


def starter_utility_init() -> str:
    """Generate ``utility/__init__.py``."""
    return '"""Project-level utilities \u2014 reusable functions for pipeline nodes."""\n'


def starter_utility_features() -> str:
    """Generate ``utility/features.py`` with common Polars utilities."""
    return '''\
"""Feature engineering utilities for pipeline nodes.

Add project-specific utility functions, constants, and column mappings here.
These are imported into main.py so your pipeline nodes stay clean and readable.
"""

from __future__ import annotations

from collections.abc import Callable

import polars as pl

# ── Date helpers ──────────────────────────────────────────────────────


def to_date(col_name: str, fmt: str = "%Y-%m-%d") -> pl.Expr:
    """Parse a string column to a date.

    Example::

        to_date("proposer.date_of_birth")
    """
    return pl.col(col_name).str.to_date(fmt)


def years_between(earlier: pl.Expr, later: pl.Expr) -> pl.Expr:
    """Whole years between two date expressions (floor).

    Example::

        years_between(to_date("date_of_birth"), to_date("cover_start_date")).alias("age")
    """
    return ((later - earlier).dt.total_days() / 365.25).floor().cast(pl.Int64)


def months_between(earlier: pl.Expr, later: pl.Expr) -> pl.Expr:
    """Calendar months between two date expressions.

    Uses year/month subtraction so Jan 1 to Jul 1 = 6, not 5.

    Example::

        months_between(to_date("start_date"), to_date("end_date")).alias("tenure_months")
    """
    years = later.dt.year() - earlier.dt.year()
    return years * 12 + (later.dt.month() - earlier.dt.month())


def days_between(earlier: pl.Expr, later: pl.Expr) -> pl.Expr:
    """Days between two date expressions.

    Example::

        days_between(to_date("order_date"), to_date("ship_date")).alias("fulfillment_days")
    """
    return (later - earlier).dt.total_days()


# ── String helpers ────────────────────────────────────────────────────


def postcode_area(col_name: str) -> pl.Expr:
    """Extract the outward code (first part) from a UK postcode.

    ``"SW1A 2AA"`` → ``"SW1A"``, ``"B1 1BB"`` → ``"B1"``

    Example::

        postcode_area("postcode").alias("postcode_area")
    """
    return pl.col(col_name).str.split(" ").list.first()


# ── Column cleaning ──────────────────────────────────────────────────


def clean_columns(df: pl.LazyFrame) -> pl.LazyFrame:
    """Replace every ``.`` with ``_`` in column names.

    Example::

        df = clean_columns(quotes)
    """
    rename = {c: c.replace(".", "_") for c in df.collect_schema().names() if "." in c}
    return df.rename(rename) if rename else df


# ── Column matching ──────────────────────────────────────────────────


def cols_matching(all_cols: list[str], pattern_fn: Callable[[str], bool]) -> list[str]:
    """Return columns from *all_cols* where pattern_fn(col) is True.

    Example::

        age_cols = cols_matching(df.collect_schema().names(),
                                 lambda c: c.endswith("_age"))
    """
    return [c for c in all_cols if pattern_fn(c)]
'''


def starter_test(name: str) -> str:
    """Generate a starter test that validates the pipeline file."""
    return f'''\
"""Starter tests for {name}.

Extend these tests with execution assertions as your pipeline grows.
"""

from __future__ import annotations

from pathlib import Path

from haute.parser import parse_pipeline_file

PIPELINE_FILE = Path(__file__).resolve().parent.parent / "rating" / "main.py"


def test_pipeline_parses() -> None:
    """The pipeline remains valid Haute source."""
    graph = parse_pipeline_file(PIPELINE_FILE)
    assert graph.pipeline_name == "{name}"
'''


def starter_test_quote() -> str:
    """Generate the starter ``tests/quotes/example.json``, a row in the test-quote shape."""
    return """\
[
  {
    "_description": "Example quote - replace the input and add the outputs you expect",
    "input": {
      "id": 1,
      "field_a": "value",
      "field_b": 42
    }
  }
]
"""


def starter_form(name: str, folder: Path) -> dict[str, str]:
    """The workbench's blank form folder for ``haute init --workbench`` at *folder*: each
    file's text by its path from the folder."""
    return {
        path: data.decode("utf-8") for path, data in folder_files(blank_form(name), folder).items()
    }


def starter_files(name: str, *, workbench: bool) -> dict[str, str]:
    """The starter files a first ``haute init`` writes where the project has none: each
    one's text by its path from the project's root.

    A workbench's test quotes are saved from Preview, the folder made with the first; an
    automated project starts with an example in deploy's shape.
    """
    files = {
        "rating/__init__.py": "",
        "rating/utility/__init__.py": starter_utility_init(),
        "rating/utility/features.py": starter_utility_features(),
        "rating/main.py": starter_pipeline(name),
        "tests/test_pipeline.py": starter_test(name),
    }
    if not workbench:
        files["tests/quotes/example.json"] = starter_test_quote()
    return files


# ── The project's own files ───────────────────────────────────────────

#: The project's own files, from its root: every file ``haute init`` writes by a fixed
#: name, the starter files of both kinds of project among them, and uv's lock beside its
#: ``pyproject.toml``. Version history takes each of them that is new with the next save
#: (``haute._git_transactions._new_project_files``), and a new repository's root commit
#: holds them (``haute._git_setup``): the one list of both, read from the starter files
#: ``haute init`` writes, so a file it writes cannot be left out of version history. A test
#: runs a real init of each kind of project against it.
PROJECT_FILES: tuple[str, ...] = tuple(
    dict.fromkeys(
        (
            "haute.toml",
            "pyproject.toml",
            "uv.lock",
            REQUIREMENTS_LOCK_FILE,
            ".python-version",
            ".gitignore",
            ".gitattributes",
            ".env.example",
            "connections.toml",
            PRE_COMMIT_HOOK,
            *starter_files("", workbench=False),
            *starter_files("", workbench=True),
        )
    )
)
#: The project's own folders, taken whole: the workbench's form folder, which
#: ``haute init --workbench`` writes blank and the form's saves write after it.
PROJECT_FOLDERS: tuple[str, ...] = ("rating/workbench",)
