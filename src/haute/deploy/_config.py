"""Deploy configuration - user input, TOML loading, and resolution."""

from __future__ import annotations

import copy
import functools
import os
import re
from collections.abc import Callable, Collection, Sequence
from contextlib import ExitStack
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar, cast

from haute._artifact_paths import PATH_PROBLEMS, ordinary_path_problem
from haute._global_constants import node_code_sources
from haute._graph_shape import validate_singleton_groups
from haute._logging import get_logger
from haute._node_specs import NO_REQUEST_INPUT
from haute._sandbox import is_contained
from haute._workbench_config import read_workbench_config
from haute._workbench_form import FormDocument
from haute._workbench_nodes import (
    connection_errors,
    form_owner,
    read_project_form,
    unread_previous_version,
    with_tables,
)
from haute._workbench_tables import workbench_tables
from haute.deploy._project_modules import ProjectModules, resolve_project_modules
from haute.deploy._pruner import (
    find_deploy_input_nodes,
    find_output_node,
    prune_for_deploy,
)
from haute.errors import DeployError
from haute.graph_utils import PipelineGraph

if TYPE_CHECKING:
    from haute._project_settings import ProjectSettings
    from haute.deploy._request_rows import RequestRows

logger = get_logger(component="deploy.config")


# ---------------------------------------------------------------------------
# Base image pinning — reject floating tags
# ---------------------------------------------------------------------------
#
# Targets that build a Docker image and push it to a registry. Every one
# of these consumes ``container.base_image`` via build_and_push_image, so
# all of them must gate on a pinned image.
_CONTAINER_BASED_TARGETS: frozenset[str] = frozenset(
    {"container", "azure-container-apps", "aws-ecs", "gcp-run"}
)
_SUPPORTED_TARGETS: frozenset[str] = frozenset({"databricks", "container"})
_CONTAINER_PLATFORM_TARGETS: frozenset[str] = _CONTAINER_BASED_TARGETS - {"container"}
#: The container platforms whose service a deploy updates itself once the image is pushed
#: (``haute.deploy._azure_container_apps``). The others are build and push only.
SERVICE_UPDATED_TARGETS: frozenset[str] = frozenset({"azure-container-apps"})
#: The targets whose production step releases what staging runs in place of building it
#: again (``haute deploy --from-staging``): the same set as ``haute._scaffold``'s.
PROMOTING_TARGETS: frozenset[str] = frozenset({"databricks", *SERVICE_UPDATED_TARGETS})
_PLANNED_TARGETS: frozenset[str] = frozenset({"sagemaker", "azure-ml"})
#: The compute sizes a Databricks serving endpoint takes.
DATABRICKS_WORKLOAD_SIZES: tuple[str, ...] = ("Small", "Medium", "Large")


def runtime_pins(target: str) -> frozenset[str]:
    """The distributions *target*'s scoring runtime pins itself, whatever the pipeline
    imports, which the rule for the packages the served code imports leaves to it: a
    container image's whole runtime (``runtime_distribution_names``), or what a Databricks
    model's lock pins (``served_runtime_names``). Each target's own, so a package one
    runtime pins and the other does not is pinned by the import rule where it is not."""
    if target in _CONTAINER_BASED_TARGETS:
        from haute.deploy._container import runtime_distribution_names

        return runtime_distribution_names()
    from haute.deploy._mlflow import served_runtime_names

    return served_runtime_names()


# Deployed containers must start from a deterministic base image.  Floating
# tags (``python:3.11-slim``, ``python:3.11``, ``python:latest``, or no tag at
# all) silently drift to whatever "latest" means at build time, which means
# the image bytes you test against today are not the image bytes your users
# hit tomorrow.  The two acceptable forms are:
#
# * **Explicit patch version** — the full ``MAJOR.MINOR.PATCH`` triple
#   appears somewhere in the tag (e.g. ``python:3.11.9-slim``,
#   ``docker.io/library/python:3.11.9-slim``).
# * **Digest pin** — the image is pinned by content hash
#   (``python@sha256:<64-hex>``), the strongest form of pinning.

_PATCH_PINNED_RE = re.compile(r"^[^:]+:[^@]*\d+\.\d+\.\d+[^@]*$")
_DIGEST_PINNED_RE = re.compile(r"@sha256:[0-9a-f]{64}$")


def _validate_base_image_pinning(base_image: str) -> None:
    """Ensure ``base_image`` is pinned to a concrete, reproducible release.

    Accepts either a patch-version pin (``<image>:...M.m.p...``) or a digest
    pin (``<image>@sha256:<64-hex>``).  Raises :class:`DeployError` for every
    other form — including the empty string, floating tags, missing tags, and
    major- or minor-only tags.  The error message names the offending
    ``base_image`` value so users can diff it against their config.
    """
    if _PATCH_PINNED_RE.match(base_image) or _DIGEST_PINNED_RE.search(base_image):
        return
    raise DeployError(
        "container.base_image is not pinned to a concrete release. "
        "Use either a patch-version pin (e.g. 'python:3.11.9-slim') or a "
        "digest pin (e.g. 'python@sha256:<64-hex>'). "
        "Floating tags like 'python:3.11-slim' drift across rebuilds and are "
        "rejected to guarantee reproducible deployments.",
        base_image=base_image,
    )


#: The Unity Catalog catalog and schema a model registers under when haute.toml
#: names none; deploy and status read the same defaults.
DEFAULT_CATALOG = "main"
DEFAULT_SCHEMA = "pricing"


@dataclass
class DatabricksConfig:
    """Typed Databricks-specific settings from [deploy.databricks] in haute.toml."""

    experiment_name: str = "/Shared/haute/default"
    catalog: str = DEFAULT_CATALOG
    schema: str = DEFAULT_SCHEMA
    serving_workload_size: str = "Small"
    serving_scale_to_zero: bool = True


@dataclass
class ContainerConfig:
    """Container-specific settings from [deploy.container] in haute.toml.

    ``base_image`` has no usable default: users must explicitly set it to a
    patch- or digest-pinned image (see :func:`_validate_base_image_pinning`).
    The empty-string default here keeps ``ContainerConfig`` constructible
    without arguments; :meth:`DeployConfig.__post_init__` refuses to deploy
    when ``target == "container"`` and the image is unpinned.
    """

    registry: str = ""
    port: int = 8080
    base_image: str = ""


@dataclass
class AzureContainerAppsConfig:
    """Azure Container Apps settings from [deploy.azure-container-apps]."""

    resource_group: str = ""
    container_app_name: str = ""
    environment_name: str = ""


@dataclass
class AwsEcsConfig:
    """AWS ECS settings from [deploy.aws-ecs]."""

    region: str = "eu-west-1"
    cluster: str = ""
    service: str = ""


@dataclass
class GcpRunConfig:
    """GCP Cloud Run settings from [deploy.gcp-run]."""

    project: str = ""
    region: str = "europe-west1"
    service: str = ""


@dataclass
class SafetyConfig:
    """Safety settings from [safety] in haute.toml."""

    impact_dataset: str = ""
    min_approvers: int = 2


#: The suffix a staging deploy appends to the endpoint, model and experiment names when
#: ``[ci.staging]`` records none, as ``haute init`` writes it. The generated workflows pass
#: the recorded suffix to the staging deploy, smoke and impact steps.
DEFAULT_STAGING_ENDPOINT_SUFFIX = "-staging"


@dataclass
class CIConfig:
    """CI/CD settings from [ci] in haute.toml."""

    provider: str = "github"
    staging_endpoint_suffix: str = DEFAULT_STAGING_ENDPOINT_SUFFIX
    staging_endpoint_url: str = ""
    production_endpoint_url: str = ""
    # The environment the generated production job runs under, whose reviewers gate it;
    # empty names none, which works on every plan (``haute._scaffold.ci_files``).
    production_environment: str = ""
    # Where the generated jobs run: a self-hosted runner's label, a runner's tag or an
    # agent pool; empty is the provider's hosted Ubuntu.
    runner: str = ""
    # The service connection an Azure DevOps pipeline signs in to Azure through, which
    # ``haute ci update`` refuses empty where the pipeline needs one.
    service_connection: str = ""
    # The one a workbench's dev stage signs in through (``[ci.dev]``), kept apart from it
    # since a branch's run can change what the stage does with it; ``haute ci update``
    # refuses it empty while the project has a dev app.
    dev_service_connection: str = ""
    # The project's computers bar uv: CI makes uv.lock and requirements.lock.txt, the copy
    # of it they install from with pip, and the editor's Push brings them in
    # (``haute._package_lock``, ``haute._git_package_lock``).
    requirements_lock: bool = False

    @classmethod
    def from_settings(cls, settings: ProjectSettings) -> CIConfig:
        """``[ci]`` of the parsed ``haute.toml`` alone, each value read as the type its key
        takes, a value of another type a ``ValueError`` naming the key. It reads nothing else
        of the project, loads no ``.env`` and checks no deploy setting, so a reader that needs
        only these (the editor's offer to have CI make the lock) is never refused for a
        deploy setting :meth:`DeployConfig.from_settings` refuses."""
        return cls.from_table(_TomlTable(settings.document(), "").table("ci"))

    @classmethod
    def from_table(cls, ci_raw: _TomlTable) -> CIConfig:
        """The settings of the ``[ci]`` table *ci_raw*."""
        ci_staging = ci_raw.table("staging")
        ci_production = ci_raw.table("production")
        ci_dev = ci_raw.table("dev")
        return cls(
            provider=ci_raw.get("provider", str, "github"),
            staging_endpoint_suffix=ci_staging.get(
                "endpoint_suffix", str, DEFAULT_STAGING_ENDPOINT_SUFFIX
            ),
            staging_endpoint_url=ci_staging.get("endpoint_url", str, ""),
            production_endpoint_url=ci_production.get("endpoint_url", str, ""),
            production_environment=ci_production.get("environment", str, ""),
            runner=ci_raw.get("runner", str, ""),
            service_connection=ci_raw.get("service_connection", str, ""),
            dev_service_connection=ci_dev.get("service_connection", str, ""),
            requirements_lock=ci_raw.get("requirements_lock", bool, False),
        )


_T = TypeVar("_T", str, int, bool)

_TOML_TYPE_NAMES: dict[type, str] = {str: "a string", int: "an integer", bool: "true or false"}


class _TomlTable:
    """One ``haute.toml`` table, each value read as the type its key takes.

    A value of another type is refused naming the key, never loaded as given or
    replaced by the default: ``port = "x"`` or ``serving_scale_to_zero = "yes"``
    would otherwise reach a build or a serving endpoint.
    """

    def __init__(self, data: object, section: str) -> None:
        if not isinstance(data, dict):
            raise ValueError(f"[{section}] must be a table; got {data!r}.")
        self._data: dict[str, Any] = data
        self._section = section

    def table(self, key: str) -> _TomlTable:
        """The sub-table *key*, empty when the file has none."""
        section = f"{self._section}.{key}" if self._section else key
        return _TomlTable(self._data.get(key, {}), section)

    def get(self, key: str, kind: type[_T], default: _T) -> _T:
        """*key*'s value, *default* when the table does not set it."""
        value = self.optional(key, kind)
        return default if value is None else value

    def optional(self, key: str, kind: type[_T]) -> _T | None:
        """*key*'s value, ``None`` when the table does not set it."""
        if key not in self._data:
            return None
        value = self._data[key]
        # A TOML boolean is a Python int: an integer key never takes true or false.
        if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
            raise ValueError(
                f"[{self._section}] {key} must be {_TOML_TYPE_NAMES[kind]}; got {value!r}."
            )
        return value

    def array(self, key: str) -> list[Any] | None:
        """*key*'s array, ``None`` when the table does not set it."""
        value = self._data.get(key)
        if value is not None and not isinstance(value, list):
            raise ValueError(f"[{self._section}] {key} must be an array; got {value!r}.")
        return value


@dataclass
class DeployConfig:
    """User-provided deployment configuration (from haute.toml + CLI)."""

    pipeline_file: Path
    model_name: str
    project_dir: Path | None = None
    target: str = "databricks"
    endpoint_name: str | None = None
    endpoint_suffix: str | None = None
    output_fields: list[str] | None = None
    test_quotes_dir: Path | None = None
    databricks: DatabricksConfig = field(default_factory=DatabricksConfig)
    container: ContainerConfig = field(default_factory=ContainerConfig)
    azure_container_apps: AzureContainerAppsConfig = field(
        default_factory=AzureContainerAppsConfig,
    )
    aws_ecs: AwsEcsConfig = field(default_factory=AwsEcsConfig)
    gcp_run: GcpRunConfig = field(default_factory=GcpRunConfig)
    safety: SafetyConfig = field(default_factory=SafetyConfig)
    ci: CIConfig = field(default_factory=CIConfig)

    def __post_init__(self) -> None:
        """Validate fields that must be correct at construction time.

        Container-based deploys (``container``, ``azure-container-apps``,
        ``aws-ecs``, ``gcp-run``) all funnel through ``build_and_push_image``
        and pin ``container.base_image`` into the generated Dockerfile, so
        all of them require a reproducibly pinned image. Non-container
        targets (Databricks, etc.) never consume ``container.base_image``.
        """
        if self.target in _CONTAINER_BASED_TARGETS:
            _validate_base_image_pinning(self.container.base_image)

    @property
    def effective_endpoint_name(self) -> str | None:
        """Endpoint name with optional suffix applied (e.g. for staging).

        Returns None when endpoint_name is unset and no suffix is given,
        which signals that no serving endpoint should be created.
        """
        if self.endpoint_name is None and self.endpoint_suffix is None:
            return None
        base = self.endpoint_name or self.model_name
        if self.endpoint_suffix:
            return base + self.endpoint_suffix
        return base

    @classmethod
    def from_project(cls, project_dir: Path) -> DeployConfig:
        """Load from *project_dir*'s ``haute.toml``, which must exist (:meth:`from_settings`)."""
        from haute._project_settings import (
            ProjectSettingsError,
            read_project_settings,
            settings_path,
        )

        settings = read_project_settings(project_dir)
        if settings is None:
            raise ProjectSettingsError(
                f"No haute.toml in {project_dir}: it holds no settings.",
                path=settings_path(project_dir),
            )
        return cls.from_settings(settings)

    @classmethod
    def from_settings(cls, settings: ProjectSettings) -> DeployConfig:
        """Load from the parsed ``haute.toml``, merging [project], [deploy], [safety], [ci].

        The settings parse has checked every table and key; each value here is read as the
        type its key takes, a value of another type raising ``ValueError`` naming the key.
        """
        path = settings.path
        _load_env(settings.folder.resolve())

        data = settings.document()
        root = _TomlTable(data, "")
        project = root.table("project")
        deploy = root.table("deploy")
        db_raw = deploy.table("databricks")
        ct_raw = deploy.table("container")
        aca_raw = deploy.table("azure-container-apps")
        ecs_raw = deploy.table("aws-ecs")
        gcr_raw = deploy.table("gcp-run")
        safety_raw = root.table("safety")

        pipeline_file = Path(settings.path_setting("project", "pipeline") or "main.py")
        model_name = deploy.get("model_name", str, project.get("name", str, pipeline_file.stem))
        output_fields_raw = deploy.array("output_fields")
        # Preserve an explicit empty array so resolution can reject it with the
        # output-schema context an operator needs to correct it.
        output_fields = list(output_fields_raw) if output_fields_raw is not None else None

        tq_dir = _test_quotes_dir(path.parent, settings.path_setting("test_quotes", "dir"))

        db_config = DatabricksConfig(
            experiment_name=db_raw.get("experiment_name", str, "/Shared/haute/default"),
            catalog=db_raw.get("catalog", str, DEFAULT_CATALOG),
            schema=db_raw.get("schema", str, DEFAULT_SCHEMA),
            serving_workload_size=db_raw.get("serving_workload_size", str, "Small"),
            serving_scale_to_zero=db_raw.get("serving_scale_to_zero", bool, True),
        )

        # ``base_image`` has no implicit default — the empty string flows
        # through to the post-init validator, which refuses to deploy an
        # unpinned image for container targets.  Users must explicitly set a
        # patch- or digest-pinned image in [deploy.container].
        ct_config = ContainerConfig(
            registry=ct_raw.get("registry", str, ""),
            port=ct_raw.get("port", int, 8080),
            base_image=ct_raw.get("base_image", str, ""),
        )

        aca_config = AzureContainerAppsConfig(
            resource_group=aca_raw.get("resource_group", str, ""),
            container_app_name=aca_raw.get("container_app_name", str, ""),
            environment_name=aca_raw.get("environment_name", str, ""),
        )

        ecs_config = AwsEcsConfig(
            region=ecs_raw.get("region", str, "eu-west-1"),
            cluster=ecs_raw.get("cluster", str, ""),
            service=ecs_raw.get("service", str, ""),
        )

        gcr_config = GcpRunConfig(
            project=gcr_raw.get("project", str, ""),
            region=gcr_raw.get("region", str, "europe-west1"),
            service=gcr_raw.get("service", str, ""),
        )

        safety_config = SafetyConfig(
            impact_dataset=safety_raw.get("impact_dataset", str, ""),
            min_approvers=safety_raw.table("approval").get("min_approvers", int, 2),
        )

        ci_config = CIConfig.from_table(root.table("ci"))

        config = cls(
            pipeline_file=pipeline_file,
            model_name=model_name,
            project_dir=path.parent,
            target=deploy.get("target", str, "databricks"),
            endpoint_name=deploy.optional("endpoint_name", str),
            output_fields=output_fields,
            test_quotes_dir=tq_dir,
            databricks=db_config,
            container=ct_config,
            azure_container_apps=aca_config,
            aws_ecs=ecs_config,
            gcp_run=gcr_config,
            safety=safety_config,
            ci=ci_config,
        )

        written = config.target
        config = _apply_env_overrides(config)
        # Every command that reads the project's deploy refuses a target no deploy could use,
        # in the words resolution refuses it in, naming where it was set.
        setting = "[deploy] target" if config.target == written else "HAUTE_TARGET"
        check_deploy_target(config.target, setting=setting)
        return config

    @classmethod
    def from_cli_args(cls, **kwargs: Any) -> DeployConfig:
        """Build a :class:`DeployConfig` from CLI input — no TOML involved.

        Used when the user runs a deploy command outside a Haute project
        (no ``haute.toml``) and supplies every required field directly.
        Required fields are ``pipeline_file`` and ``model_name``; omitting
        either raises a clear ``ValueError`` naming the missing key.

        Parameters
        ----------
        **kwargs:
            Field values to populate.  ``pipeline_file`` and ``model_name``
            are required; any other documented field on :class:`DeployConfig`
            is optional.

        Returns
        -------
        DeployConfig
            A fully validated config ready to be passed to
            :func:`resolve_config` or :func:`~haute.deploy.deploy`.

        Raises
        ------
        ValueError
            When ``model_name`` or ``pipeline_file`` is missing or empty.
        TypeError
            When ``kwargs`` contains a key that is not a documented field
            on :class:`DeployConfig`.
        """
        missing: list[str] = []
        pipeline_file = kwargs.get("pipeline_file")
        model_name = kwargs.get("model_name")
        if not pipeline_file:
            missing.append("pipeline_file")
        if not model_name:
            missing.append("model_name")
        if missing:
            raise ValueError(
                "DeployConfig.from_cli_args() is missing required field(s): "
                + ", ".join(missing)
                + ". Pass them via --pipeline-file / --model-name on the "
                "command line, or run inside a Haute project with haute.toml."
            )

        return cls(**kwargs)

    def override(self, **cli_kwargs: Any) -> DeployConfig:
        """Return a copy with non-None CLI flags applied over TOML values.

        Raises:
            TypeError: A key that is not a ``DeployConfig`` field, which would otherwise
                be dropped without a word.
        """
        unknown = sorted(set(cli_kwargs) - {f.name for f in fields(self)})
        if unknown:
            raise TypeError(f"DeployConfig.override() got unknown key(s): {', '.join(unknown)}")
        c = copy.deepcopy(self)
        for key, val in cli_kwargs.items():
            if val is not None:
                setattr(c, key, val)
        return c


#: The test quotes' folder when ``haute.toml`` names none, as ``haute init`` writes it.
DEFAULT_TEST_QUOTES_DIR = "tests/quotes"


def test_quote_files(directory: Path) -> list[Path]:
    """The test-quote files in *directory*: its JSON files, by name."""
    return sorted(directory.glob("*.json"))


def _test_quotes_dir(project_dir: Path, configured: str | None) -> Path | None:
    """The test quotes' folder: ``[test_quotes] dir``, or ``tests/quotes`` when it names
    none, which is checked only while it holds test quotes, so a project with neither
    has no gate to fail. A ``dir`` that names no folder (an empty string) is refused rather
    than read as none, which would disable the gate. The folder is the project's own, as
    the Files panels take a path: one outside the project, or reached through a link or
    junction, is refused naming why."""
    if configured == "":
        raise ValueError(
            "[test_quotes] dir must name the project's test quotes folder; got an empty string."
        )
    relative = DEFAULT_TEST_QUOTES_DIR if configured is None else configured
    directory, problem = ordinary_path_problem(project_dir, relative)
    if problem is not None:
        shown = (
            Path(relative).as_posix()
            if problem == "not_ordinary"
            else directory.relative_to(project_dir.resolve()).as_posix()
        )
        raise ValueError(
            f"{shown} {PATH_PROBLEMS[problem]}: [test_quotes] dir must be a folder of the "
            "project's own."
        )
    return directory if configured is not None or test_quote_files(directory) else None


_ENV_BOOLEANS: dict[str, bool] = {
    "true": True,
    "1": True,
    "yes": True,
    "false": False,
    "0": False,
    "no": False,
}

#: Each ``HAUTE_`` override: the config attribute it sets (``section.field`` for a
#: nested one) and the type it is read as.
_ENV_OVERRIDES: dict[str, tuple[str, type[str] | type[bool]]] = {
    "HAUTE_MODEL_NAME": ("model_name", str),
    "HAUTE_ENDPOINT_NAME": ("endpoint_name", str),
    "HAUTE_TARGET": ("target", str),
    "HAUTE_SERVING_WORKLOAD_SIZE": ("databricks.serving_workload_size", str),
    "HAUTE_SERVING_SCALE_TO_ZERO": ("databricks.serving_scale_to_zero", bool),
}


def _env_bool(name: str, raw: str) -> bool:
    """*raw* as a boolean, from ``true``/``false``, ``1``/``0`` or ``yes``/``no`` in any
    case; any other value raises rather than reading as ``False`` (a typo would turn
    scale-to-zero off)."""
    try:
        return _ENV_BOOLEANS[raw.strip().lower()]
    except KeyError:
        raise ValueError(
            f"{name}={raw!r} is not a boolean: use true or false (or 1/0, yes/no)."
        ) from None


def _apply_env_overrides(config: DeployConfig) -> DeployConfig:
    """Apply HAUTE_ prefixed env vars over TOML values.

    Resolution order (highest wins):
      1. CLI flags          (applied later via .override())
      2. Environment vars   HAUTE_MODEL_NAME=foo
      3. haute.toml         model_name = "foo"
    """
    for env_key, (attr_path, attr_type) in _ENV_OVERRIDES.items():
        raw = os.environ.get(env_key)
        if raw is None:
            continue
        value: str | bool = _env_bool(env_key, raw) if attr_type is bool else raw
        owner: object = config
        *sections, field_name = attr_path.split(".")
        for section in sections:
            owner = getattr(owner, section)
        setattr(owner, field_name, value)
    return config


def output_fields_are_valid(fields: Sequence[object], available: Collection[str]) -> bool:
    """Whether *fields* is a non-empty, duplicate-free list of non-empty column names, each
    one of *available*: the ``[deploy] output_fields`` rule resolution and validation share."""
    names = [field for field in fields if isinstance(field, str) and field]
    return (
        bool(names)
        and len(names) == len(fields)
        and len(set(names)) == len(names)
        and all(name in available for name in names)
    )


_ResolvedStep = TypeVar("_ResolvedStep", bound=Callable[..., Any])


def in_resolved_project(step: _ResolvedStep) -> _ResolvedStep:
    """Run a step on a resolved deployment in the project it was resolved in.

    Validation, test-quote scoring and dispatch read the project's pipeline settings,
    snapshots and relative paths, so they run there whoever calls them, with or
    without a project installed.
    """

    @functools.wraps(step)
    def run_in_project(resolved: ResolvedDeploy, *args: Any, **kwargs: Any) -> Any:
        from haute._project_context import ProjectContext, project_scope

        with project_scope(ProjectContext.at(resolved.project_root)):
            return step(resolved, *args, **kwargs)

    return cast(_ResolvedStep, run_in_project)


@dataclass
class ResolvedDeploy:
    """Computed state after resolving a DeployConfig against a parsed pipeline.

    Created by ``resolve_config()`` - never constructed directly.
    """

    config: DeployConfig
    pipeline_file: Path
    """The pipeline as resolved: canonical, inside the project."""
    project_root: Path
    """The resolved project root every generated file and bundled path stays inside."""
    full_graph: PipelineGraph
    pruned_graph: PipelineGraph
    input_node_ids: list[str]
    output_node_id: str
    artifacts: dict[str, Path]
    input_schema: dict[str, str]
    output_schema: dict[str, str]
    project_modules: ProjectModules
    request_rows: RequestRows
    """How a request of several quotes is answered: in request order, or refused."""
    artifact_digests: dict[str, str]
    """Each artefact's content digest, recorded before anything read it."""
    execution_policy: dict[str, Any] = field(default_factory=dict)
    removed_node_ids: list[str] = field(default_factory=list)
    snapshot_provenance: dict[str, dict[str, Any]] = field(default_factory=dict)
    model_sources: dict[str, dict[str, Any]] = field(default_factory=dict)
    workbench_form: FormDocument | None = None
    """The form the workbench nodes took their tables from; None without one."""
    _resources: ExitStack = field(default_factory=ExitStack, repr=False, compare=False)
    _closed: bool = field(default=False, init=False, repr=False, compare=False)

    def close(self) -> None:
        """Release snapshot leases and other resolution-owned resources."""
        if self._closed:
            return
        self._closed = True
        self._resources.close()

    def __enter__(self) -> ResolvedDeploy:
        return self

    def __exit__(self, *_exc_info: object) -> None:
        self.close()


def _load_env(project_root: Path) -> None:
    """Load .env file into os.environ if it exists.

    Uses the required python-dotenv dependency for quoted values,
    interpolation, and multi-line entries.
    """
    env_path = project_root / ".env"
    if not env_path.is_file():
        return
    from dotenv import load_dotenv

    load_dotenv(env_path, override=False)


def _validate_python_versions(
    config: DeployConfig, project_root: Path, runtime_target: str | None = None
) -> None:
    """Refuse a deploy whose Python differs from the project's (haute._project_python).

    The deployed model runs ``deployed_python_version``: the project's
    ``.python-version`` pin, or else the Python this deploy runs on, which CI tested.
    So the interpreter running the deploy must be the pinned one, a pinned project's
    container ``python`` base image must run that same version, and any project's must
    run one its ``requires-python`` admits (every release a minor-only tag can float
    to). A project that pins no Python (one ``haute init`` predates) otherwise keeps
    the base image it chose; an image Haute cannot read a version from (a custom
    image, a digest pin) is the project's to keep in step. *runtime_target* is the target
    whose runtime is built when it is not *config*'s own, as in :func:`resolve_config`.
    """
    from haute._project_python import (
        admits,
        base_image_python_version,
        container_base_image,
        deploy_python_mismatch,
        pinned_python_version,
        python_version_matches,
        required_python,
    )

    mismatch = deploy_python_mismatch(project_root)
    if mismatch is not None:
        raise DeployError(mismatch, project_root=str(project_root))
    if (runtime_target or config.target) not in _CONTAINER_BASED_TARGETS:
        return
    base_image = config.container.base_image
    image_python = base_image_python_version(base_image)
    if image_python is None:
        return
    serving = pinned_python_version(project_root)
    if serving is not None and not python_version_matches(serving, image_python):
        raise DeployError(
            f"container.base_image {base_image!r} runs Python {image_python}, but the "
            f"project runs Python {serving}. Set base_image in haute.toml to "
            f"{container_base_image(serving)!r} so the container runs the Python the "
            "pipeline was tested on.",
            base_image=base_image,
            python_version=serving,
        )
    allowed = required_python(project_root)
    if allowed is not None and not admits(allowed, image_python):
        raise DeployError(
            f"container.base_image {base_image!r} runs Python {image_python}, which the "
            f"project's requires-python ({allowed}) excludes. Set base_image in haute.toml "
            "to a python image tagged with a release the project admits.",
            base_image=base_image,
            requires_python=str(allowed),
        )


def check_deploy_target(target: str, *, setting: str = "[deploy] target") -> None:
    """Refuse *target* unless a deploy can go to it, naming *setting*, where it was set: a
    planned target, and one Haute does not know (a typo), each with the targets there are.

    :meth:`DeployConfig.from_settings` checks it for every command that reads the project's
    deploy, and resolution (:func:`check_deploy_settings`) for a deploy built otherwise.
    """
    implemented = ", ".join(sorted(_SUPPORTED_TARGETS | _CONTAINER_PLATFORM_TARGETS))
    if target in _PLANNED_TARGETS:
        raise DeployError(
            f"{setting} {target!r} is planned but not yet implemented. "
            f"Supported targets: {implemented}.",
            target=target,
        )
    if target not in _SUPPORTED_TARGETS | _CONTAINER_PLATFORM_TARGETS:
        raise DeployError(
            f"{setting} {target!r} is not a deploy target. Targets: {implemented}.",
            target=target,
        )


def push_registry_problem(config: DeployConfig, *, workbench: bool) -> str | None:
    """Why the project's image cannot be pushed: ``[deploy.container] registry`` is empty
    where the push needs a registry, a workbench project's app image (``haute app build
    --push``) and a container platform target's scoring image; None otherwise. A
    ``container`` target needs none: without one its image stays local.

    The push and ``haute ci registry-host``, which its job's login step runs first, refuse in
    these words.
    """
    if config.container.registry.rstrip("/"):
        return None
    if workbench:
        return (
            "[deploy.container] registry is empty: name the registry the app's image is "
            "pushed to in haute.toml."
        )
    if config.target in SERVICE_UPDATED_TARGETS:
        return (
            f"Target '{config.target}' pushes the scoring image and updates its service to "
            "it, so it needs a registry: set [deploy.container] registry in haute.toml."
        )
    if config.target in _CONTAINER_PLATFORM_TARGETS:
        return (
            f"Target '{config.target}' pushes the scoring image for a manual service update, "
            "so it needs a registry: set [deploy.container] registry in haute.toml."
        )
    return None


def check_deploy_settings(config: DeployConfig) -> None:
    """Refuse a setting no deploy of *config* could use, naming the setting.

    Resolution's first step, so a dry run refuses what a deploy would, before any
    other work: an unknown or unimplemented target, an empty model name, a negative
    number of approvers, and the target's own settings (a container's base image and
    port, a Databricks endpoint's workload size). Settings a CI job may supply from
    its environment, such as a registry, are left to the deploy that reads them.
    """
    target = config.target
    check_deploy_target(target)
    if not config.model_name.strip():
        raise DeployError(
            "The model name is empty: set [deploy] model_name in haute.toml, "
            "or pass --model-name with a name.",
            model_name=config.model_name,
        )
    if config.safety.min_approvers < 0:
        raise DeployError(
            "[safety.approval] min_approvers must be 0 or more; "
            f"got {config.safety.min_approvers}.",
            min_approvers=config.safety.min_approvers,
        )
    if target in _CONTAINER_BASED_TARGETS:
        _validate_base_image_pinning(config.container.base_image)
        if not 1 <= config.container.port <= 65535:
            raise DeployError(
                "[deploy.container] port must be a port number from 1 to 65535; "
                f"got {config.container.port}.",
                port=config.container.port,
            )
    if (
        target == "databricks"
        and config.databricks.serving_workload_size not in DATABRICKS_WORKLOAD_SIZES
    ):
        raise DeployError(
            "[deploy.databricks] serving_workload_size must be one of "
            f"{', '.join(DATABRICKS_WORKLOAD_SIZES)}; "
            f"got {config.databricks.serving_workload_size!r}.",
            serving_workload_size=config.databricks.serving_workload_size,
        )


def resolve_config(
    config: DeployConfig,
    *,
    form: FormDocument | None = None,
    dry_run: bool = True,
    runtime_target: str | None = None,
) -> ResolvedDeploy:
    """Parse pipeline, prune graph, detect I/O nodes, collect artifacts, infer schemas.

    This is the main resolution function that converts user-provided
    ``DeployConfig`` into a fully resolved ``ResolvedDeploy`` ready for
    deployment. The pipeline's workbench nodes take their tables from *form* when the caller
    read it (a release, which ships the form it read), else from the form folder, read here.

    A Workbench Output's schema is its tables' (:func:`workbench_output_schema`), so its
    pipeline is dry-run on the sample only as deploy's check that it prices, which *dry_run*
    false leaves out where nothing is deployed (``haute app serve``, the Preview's test
    quotes). Any other output's schema is learned only by the dry run, which runs whatever
    *dry_run* says.

    The packages the served code imports are pinned unless the runtime the release runs on
    pins them itself (``runtime_pins``), and a container's base image must run the project's
    Python (``_validate_python_versions``): both read *runtime_target*, the target whose
    runtime is built, which is *config*'s own unless the caller builds another (a workbench
    release's image is a container's whatever ``[deploy] target`` says, and a workbench
    project names none).
    """
    from haute._project import resolve_pipeline_file
    from haute._project_context import ProjectContext, project_scope
    from haute.deploy._bundler import (
        check_local_input_paths,
        collect_artifacts,
        prepare_deploy_snapshots,
        refuse_data_outside_pipeline_folder,
        with_served_configs,
    )
    from haute.deploy._request_rows import record_digests, request_rows
    from haute.deploy._schema import (
        DeployBatchRuntime,
        infer_deploy_execution_policy,
        infer_input_schema,
        infer_output_schema,
        workbench_output_schema,
    )
    from haute.parser import parse_pipeline_file

    # Every deploy and dry run funnels through here, after env overrides,
    # ``override()`` and attribute writes that bypass ``__post_init__``: the
    # settings are checked before any other work.
    check_deploy_settings(config)

    # Ensure .env is loaded (idempotent — also called in from_settings, but
    # needed here for programmatic DeployConfig construction).
    # The canonical pipeline is resolution's own: the caller's config keeps the path it
    # gave, so a second resolution of it (staging, then production) starts the same.
    if config.project_dir is not None:
        project_root = config.project_dir.resolve()
        pipeline_candidate = config.pipeline_file
        if not pipeline_candidate.is_absolute():
            pipeline_candidate = project_root / pipeline_candidate
        pipeline_file = resolve_pipeline_file(pipeline_candidate)
        if not is_contained(project_root, pipeline_file):
            raise DeployError(
                "Configured pipeline resolves outside the configured project root. "
                "Move it inside the project or correct [project].pipeline.",
                pipeline=str(config.pipeline_file),
                project_root=str(project_root),
            )
    else:
        pipeline_file = resolve_pipeline_file(config.pipeline_file)
        project_root = pipeline_file.parent
    _load_env(project_root)
    _validate_python_versions(config, project_root, runtime_target)

    # Everything below works in the deployed project, whoever calls: its root anchors
    # every relative path, the pipeline settings and the project's `utility`.
    with project_scope(ProjectContext.at(project_root)):
        # Parse the pipeline as it runs, as `haute run` and the editor do: each submodel
        # occurrence expanded into its own nodes (``submodel_runtime/<occurrence>/<node>``),
        # so the response, the request input and the artefacts inside a submodel are
        # found, bundled and scored, and the submodel's nodes run in its place.
        full_graph = parse_pipeline_file(pipeline_file, flatten=True)
        if not full_graph.nodes:
            raise ValueError(f"No nodes found in {pipeline_file}")
        # One request input and one response, counting those inside submodels, as
        # save requires: a pipeline file written by hand can hold more.
        validate_singleton_groups(full_graph)
        # A workbench node's tables are the form's, read once here, so the bundle carries the
        # tables the deployed pipeline was validated on and never reads a folder.
        owner = form_owner(full_graph)
        if owner is not None:
            if form is None:
                form = read_project_form(project_root, owner=owner)
            full_graph = with_tables(full_graph, workbench_tables(form.spec))
            unconnectable = connection_errors(full_graph, read_workbench_config(project_root).form)
            if unconnectable:
                raise DeployError("\n".join(unconnectable))
        else:
            form = None

        # Find output node
        output_node_id = find_output_node(full_graph)

        # Prune to scoring path
        pruned_graph, _kept_ids, removed_ids = prune_for_deploy(full_graph, output_node_id)
        if unread := unread_previous_version(pruned_graph):
            raise DeployError("\n".join(unread))

        # The request input: a request goes to a Quote Input or a Workbench Input and to
        # nothing else. A Data Input is data the deployment carries, never the request.
        deploy_inputs = find_deploy_input_nodes(pruned_graph)
        if not deploy_inputs:
            raise ValueError(NO_REQUEST_INPUT)

        # Collect artifacts. Snapshot generations remain leased until the
        # resolved deployment is validated and shipped (or explicitly closed).
        pipeline_dir = pipeline_file.parent
        resources = ExitStack()
        snapshot_provenance: dict[str, dict[str, Any]] = {}
        model_sources: dict[str, dict[str, Any]] = {}
        try:
            # Every local runtime path is checked before any bundle copy, schema read
            # or sample load: inside the project, and not two different files.
            check_local_input_paths(pruned_graph, pipeline_dir, project_root)
            # Project code is read statically before anything runs the preamble: an
            # import the bundle does not carry is not importable here either, so the
            # schema dry run below could only fail on it with a bare import error. The
            # same read finds the installed packages the served code imports, which the
            # deployment installs beside the runtime it pins whatever the code imports: the
            # target's own runtime, the image's or a Databricks model's lock.
            project_modules = resolve_project_modules(
                pruned_graph.preamble or "",
                pipeline_dir,
                [
                    (node.id, code)
                    for node in pruned_graph.nodes
                    for code in node_code_sources(node.data.config)
                ],
                installed_anyway=runtime_pins(runtime_target or config.target),
            )
            if project_modules.unbundled_imports:
                raise DeployError(" ".join(project_modules.unbundled_imports))
            # Only data in the pipeline folder ships, from a snapshot that is current.
            refuse_data_outside_pipeline_folder(pruned_graph, pipeline_dir, project_root)
            prepare_deploy_snapshots(pruned_graph, pipeline_dir, project_root)
            served_configs: dict[str, dict[str, Any]] = {}
            artifacts = collect_artifacts(
                pruned_graph,
                pipeline_dir,
                project_root=project_root,
                resources=resources,
                snapshot_provenance=snapshot_provenance,
                model_sources=model_sources,
                served_configs=served_configs,
            )
            # The graph that ships names each MLflow model's bundled file; the parsed graph,
            # whose nodes it shared, keeps the configs the pipeline file gave.
            pruned_graph = with_served_configs(pruned_graph, served_configs)
            # Before anything below reads an artefact: every copy into a bundle is checked
            # against these, so it carries the bytes this resolution checked.
            artifact_digests = record_digests(artifacts)

            # Infer schemas. The output-schema dry-run scores with the exact bundled
            # artifacts the container serves so validate-time and serve-time load the
            # same model bytes (not a live MLflow lookup), and so the schema cache key
            # reflects the served model identity.
            artifact_paths = {name: str(path) for name, path in artifacts.items()}
            # Schema inference re-resolves the graph's relative paths; scoping them to
            # the project root validated above makes it read the files that check
            # admitted, never one outside the project.
            input_schema = infer_input_schema(pruned_graph, deploy_inputs[0])
            # Plan the served batch strategy first: it needs only the one-row
            # sample, and a target that scores batches in process must refuse an
            # unprovable group-by before the schema dry-run tries to run one.
            # Container targets score batches in a hard-capped worker; the
            # Databricks pyfunc target scores them in the serving process.
            batch_runtime: DeployBatchRuntime = (
                "hard_capped_worker" if config.target in _CONTAINER_BASED_TARGETS else "in_process"
            )
            execution_policy = infer_deploy_execution_policy(
                pruned_graph,
                output_node_id,
                deploy_inputs,
                artifact_paths=artifact_paths,
                batch_runtime=batch_runtime,
            )
            # A Workbench Output's schema is declared by its tables, so the dry run is a check
            # alone there; any other output's is what the dry run gives.
            output_schema = workbench_output_schema(pruned_graph, output_node_id)
            if output_schema is None or dry_run:
                inferred = infer_output_schema(
                    pruned_graph,
                    output_node_id,
                    deploy_inputs,
                    artifact_paths=artifact_paths,
                    project_root=project_root,
                )
                if output_schema is None:
                    output_schema = inferred
            if config.output_fields is not None:
                fields = config.output_fields
                available = list(output_schema)
                if not output_fields_are_valid(fields, output_schema):
                    raise DeployError(
                        "[deploy].output_fields must be a non-empty, duplicate-free list "
                        "of non-empty output column names present in the inferred schema. "
                        f"Available fields: {available!r}. Correct [deploy].output_fields.",
                        output_fields=fields,
                        available_fields=available,
                    )
                output_schema = {field: output_schema[field] for field in fields}
            # Whether a request of several quotes is answered in request order; a lookup
            # the bundle carries is read here for repeated join keys.
            rows = request_rows(pruned_graph, deploy_inputs, output_node_id, artifact_paths)
        except BaseException:
            resources.close()
            raise

        logger.info(
            "config_resolved",
            pipeline=str(pipeline_file),
            total_nodes=len(full_graph.nodes),
            pruned_nodes=len(pruned_graph.nodes),
            removed_nodes=len(removed_ids),
            input_nodes=len(deploy_inputs),
            artifacts=len(artifacts),
            multi_quote=rows.multi_quote,
        )
        return ResolvedDeploy(
            config=config,
            pipeline_file=pipeline_file,
            project_root=project_root,
            full_graph=full_graph,
            pruned_graph=pruned_graph,
            input_node_ids=deploy_inputs,
            output_node_id=output_node_id,
            artifacts=artifacts,
            input_schema=input_schema,
            output_schema=output_schema,
            project_modules=project_modules,
            request_rows=rows,
            artifact_digests=artifact_digests,
            execution_policy=execution_policy,
            removed_node_ids=removed_ids,
            snapshot_provenance=snapshot_provenance,
            model_sources=model_sources,
            workbench_form=form,
            _resources=resources,
        )
