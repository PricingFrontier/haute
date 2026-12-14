"""A deployed pipeline carries the project's utility package (DEP-R01).

The bundle regressions score through the built bundle in a separate process
after the project's ``utility`` directory is deleted, so a passing test proves
the bundle's own copy was imported, not the one next to the pipeline.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

import haute
from haute.deploy import DeployConfig, resolve_config, validate_deploy
from haute.deploy._config import ResolvedDeploy
from haute.deploy._served_haute import ServedHaute
from haute.errors import DeployError
from tests._project import use_project

_EXAMPLE = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "haute"
    / "assistant"
    / "assets"
    / "examples"
    / "minimal_live_quote"
)

_PIPELINE = '''\
"""A live quote scaled by a factor from the project's utility package."""

import polars as pl

import haute

{preamble}

pipeline = haute.Pipeline("utility_quote", description="Scales the quote by a utility factor.")


@pipeline.api_input(config="config/request.json")
def quote_input(): ...


@pipeline.polars
def scaled(quote: pl.LazyFrame) -> pl.LazyFrame:
    return quote.with_columns(fixture_value=pl.col("fixture_value") * {factor})


@pipeline.output(config="config/output.json")
def quote_response(scaled): ...


pipeline.connect("quote_input", "scaled", source_port="quote")
pipeline.connect("scaled", "quote_response")
'''

_CONTAINER_DEPLOY = (
    '\n[deploy]\ntarget = "container"\n\n[deploy.container]\nbase_image = "python:3.11.9-slim"\n'
)


def _make_project(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    preamble: str = "from utility.helpers import FACTOR",
    factor: str = "FACTOR",
    helpers: str = "FACTOR = 3\n",
) -> None:
    """Build a deployable project at *project* whose preamble imports utility."""
    use_project(project.parent)
    shutil.copytree(_EXAMPLE, project)
    (project / "pipeline.py").write_text(
        _PIPELINE.format(preamble=preamble, factor=factor), encoding="utf-8"
    )
    output_config = project / "config" / "output.json"
    output_config.write_text(
        output_config.read_text(encoding="utf-8").replace(
            '"source_port":"quote"', '"source_port":"scaled"'
        ),
        encoding="utf-8",
    )
    utility = project / "utility"
    utility.mkdir()
    (utility / "__init__.py").write_text("", encoding="utf-8")
    (utility / "helpers.py").write_text(helpers, encoding="utf-8")
    toml_path = project / "haute.toml"
    toml_path.write_text(
        toml_path.read_text(encoding="utf-8") + _CONTAINER_DEPLOY, encoding="utf-8"
    )


def _resolve(project: Path) -> ResolvedDeploy:
    return resolve_config(DeployConfig.from_project(project))


def _run_isolated(script: str, *args: str, cwd: Path) -> str:
    result = subprocess.run(
        [sys.executable, "-c", script, *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert result.returncode == 0, f"STDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
    return result.stdout.strip().splitlines()[-1]


_SCORE_THROUGH_APP = textwrap.dedent(
    """\
    import sys
    from pathlib import Path

    from fastapi.testclient import TestClient

    import app

    body = Path(sys.argv[1]).read_bytes()
    with TestClient(app.app) as client:
        response = client.post(
            "/quote", content=body, headers={"Content-Type": "application/json"}
        )
    assert response.status_code == 200, response.text
    print(response.text)
    """
)

_SCORE_THROUGH_PYFUNC = textwrap.dedent(
    """\
    import json
    import sys

    import mlflow.pyfunc
    from fastapi.testclient import TestClient
    from mlflow.pyfunc import scoring_server

    model = mlflow.pyfunc.load_model(sys.argv[1])
    rows = json.loads(open(sys.argv[2], encoding="utf-8").read())
    body = {"inputs": rows if isinstance(rows, list) else [rows]}
    with TestClient(scoring_server.init(model)) as client:
        response = client.post("/invocations", json=body)
    assert response.status_code == 200, response.text
    print(json.dumps(response.json()["predictions"]))
    """
)


@pytest.mark.timeout(240)
def test_container_bundle_scores_with_its_own_utility_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from haute.deploy._container import prepare_build_directory

    project = tmp_path / "project"
    _make_project(project, monkeypatch)
    with _resolve(project) as resolved:
        validate_deploy(resolved)
        image = tmp_path / "image"
        prepare_build_directory(resolved, image)

    dockerfile = (image / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY utility/ utility/" in dockerfile
    assert not list((image / "utility").rglob("__pycache__"))
    shutil.rmtree(project / "utility")

    output = _run_isolated(_SCORE_THROUGH_APP, str(project / "golden_request.json"), cwd=image)
    assert json.loads(output)["rows"] == [{"fixture_value": 30}]


@pytest.mark.timeout(240)
def test_pyfunc_model_scores_with_its_own_utility_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import mlflow.pyfunc

    from haute.deploy._mlflow import _pyfunc_model_arguments, _stage_artifacts, served_lock
    from haute.deploy._utils import build_manifest

    project = tmp_path / "project"
    _make_project(project, monkeypatch)
    model_dir = tmp_path / "model"
    staging = tmp_path / "staging"
    staging.mkdir()
    with _resolve(project) as resolved:
        validate_deploy(resolved)
        manifest_path = tmp_path / "deploy_manifest.json"
        manifest_path.write_text(json.dumps(build_manifest(resolved)), encoding="utf-8")
        mlflow.pyfunc.save_model(
            path=str(model_dir),
            **_pyfunc_model_arguments(
                resolved,
                manifest_path,
                _stage_artifacts(resolved, staging),
                ServedHaute(f"haute=={haute.__version__}"),
                served_lock(resolved, ServedHaute(f"haute=={haute.__version__}")),
            ),
        )

    # The signature MLflow recorded is predict's type hints, never one built from the
    # pipeline's columns: an object of any values per quote, in and out.
    from mlflow.models import Model

    signature = Model.load(str(model_dir)).signature
    quote = {"type": "map", "values": {"type": "any"}, "required": True}
    assert [spec.to_dict() for spec in signature.inputs.inputs] == [quote]
    assert [spec.to_dict() for spec in signature.outputs.inputs] == [quote]

    shutil.rmtree(project / "utility")

    output = _run_isolated(
        _SCORE_THROUGH_PYFUNC,
        str(model_dir),
        str(project / "golden_request.json"),
        cwd=tmp_path,
    )
    assert json.loads(output) == [{"fixture_value": 30}]


def test_a_served_haute_wheel_is_where_the_environment_installs_it_from(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A haute that is no release ships in the model: MLflow logs the wheel under ``code/``,
    the path the model's environment requires it by (Model Serving's private-library route)."""
    import mlflow.pyfunc
    import yaml

    from haute.deploy._mlflow import _pyfunc_model_arguments, _stage_artifacts, served_lock
    from haute.deploy._utils import build_manifest

    project = tmp_path / "project"
    _make_project(project, monkeypatch)
    wheel = tmp_path / "wheels" / "haute-0.6.0-py3-none-any.whl"
    wheel.parent.mkdir()
    wheel.write_bytes(b"a wheel")
    model_dir = tmp_path / "model"
    staging = tmp_path / "staging"
    staging.mkdir()
    with _resolve(project) as resolved:
        validate_deploy(resolved)
        manifest_path = tmp_path / "deploy_manifest.json"
        manifest_path.write_text(json.dumps(build_manifest(resolved)), encoding="utf-8")
        mlflow.pyfunc.save_model(
            path=str(model_dir),
            **_pyfunc_model_arguments(
                resolved,
                manifest_path,
                _stage_artifacts(resolved, staging),
                ServedHaute(f"code/{wheel.name}", wheel),
                served_lock(resolved, ServedHaute(f"code/{wheel.name}", wheel)),
            ),
        )

    assert (model_dir / "code" / wheel.name).read_bytes() == b"a wheel"
    assert (model_dir / "code" / "utility").is_dir()
    conda = yaml.safe_load((model_dir / "conda.yaml").read_text(encoding="utf-8"))
    [pip] = [entry["pip"] for entry in conda["dependencies"] if isinstance(entry, dict)]
    assert pip[0] == f"code/{wheel.name}"
    assert f"code/{wheel.name}" in (model_dir / "requirements.txt").read_text(encoding="utf-8")


def test_a_project_module_outside_utility_is_refused_at_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "project"
    _make_project(project, monkeypatch, preamble="from local_rates import FACTOR")
    (project / "local_rates.py").write_text("FACTOR = 3\n", encoding="utf-8")

    # Resolving the deploy refuses it: the pipeline cannot run without the module.
    with pytest.raises(DeployError, match=r"the preamble imports project module 'local_rates'"):
        with _resolve(project):
            pass


def test_a_utility_module_importing_other_project_code_is_refused_at_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "project"
    _make_project(
        project,
        monkeypatch,
        helpers="from local_rates import FACTOR\n",
    )
    (project / "local_rates.py").write_text("FACTOR = 3\n", encoding="utf-8")

    with pytest.raises(
        DeployError, match=r"utility/helpers\.py imports project module 'local_rates'"
    ):
        with _resolve(project):
            pass


def test_a_pipeline_without_project_modules_bundles_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from haute.deploy._container import prepare_build_directory

    project = tmp_path / "project"
    _make_project(project, monkeypatch, preamble="import math", factor="math.floor(3.5)")
    shutil.rmtree(project / "utility")

    with _resolve(project) as resolved:
        validate_deploy(resolved)
        assert resolved.project_modules.utility is None
        image = tmp_path / "image"
        prepare_build_directory(resolved, image)

    assert "utility" not in (image / "Dockerfile").read_text(encoding="utf-8")
    assert not (image / "utility").exists()


def test_a_build_directory_holding_an_earlier_build_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DEP-R12A: a stale package left by an earlier build would shadow the module this
    build validated, so a bundle is written only into an empty directory."""
    from haute.deploy._container import prepare_build_directory

    project = tmp_path / "project"
    _make_project(project, monkeypatch, preamble="from utility.rates import FACTOR")
    (project / "utility" / "rates").mkdir()
    (project / "utility" / "rates" / "__init__.py").write_text("FACTOR = 2\n", encoding="utf-8")
    image = tmp_path / "image"
    with _resolve(project) as resolved:
        prepare_build_directory(resolved, image)
    assert (image / "utility" / "rates" / "__init__.py").is_file()

    shutil.rmtree(project / "utility" / "rates")
    (project / "utility" / "rates.py").write_text("FACTOR = 3\n", encoding="utf-8")
    with _resolve(project) as resolved:
        with pytest.raises(DeployError, match="already holds files"):
            prepare_build_directory(resolved, image)
        prepare_build_directory(resolved, tmp_path / "fresh")
    assert (image / "utility" / "rates" / "__init__.py").is_file(), "the earlier build is untouched"
    fresh = tmp_path / "fresh" / "utility"
    assert not (fresh / "rates").exists()
    assert (fresh / "rates.py").read_text(encoding="utf-8") == "FACTOR = 3\n"


def test_a_namespace_utility_deployed_from_its_pipeline_directory_is_bundled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "project"
    _make_project(project, monkeypatch)
    (project / "utility" / "__init__.py").unlink()
    use_project(project)

    with _resolve(project) as resolved:
        validate_deploy(resolved)
        assert resolved.project_modules.utility == (project / "utility").resolve()


def test_a_utility_namespace_split_across_project_directories_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The pipeline folder and the project root are both searched: a namespace package
    with a part in each cannot ship as one package."""
    from haute.deploy._project_modules import resolve_project_modules

    pipelines = tmp_path / "pipelines"
    (pipelines / "utility").mkdir(parents=True)
    (tmp_path / "utility").mkdir()

    with pytest.raises(DeployError, match="namespace package split across 2 directories"):
        resolve_project_modules("import utility", pipelines)


def test_a_bundled_utility_file_that_does_not_parse_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "project"
    _make_project(project, monkeypatch)
    (project / "utility" / "draft.py").write_text("def unfinished(:\n", encoding="utf-8")

    with pytest.raises(DeployError, match=r"utility/draft\.py does not parse"):
        _resolve(project)


def test_a_utility_file_with_a_byte_order_mark_is_checked_like_python_imports_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "project"
    _make_project(project, monkeypatch, helpers="\ufeffFACTOR = 3\n")

    with _resolve(project) as resolved:
        validate_deploy(resolved)
        assert resolved.project_modules.unbundled_imports == ()


# ── The packages the served code imports (DPL-16) ────────────────────────────
#
# A deployment installs what the pipeline's imports, its utility files and its nodes'
# own code import, at the versions installed where the deploy runs.

_SCIPY_PREAMBLE = "from utility.helpers import FACTOR\nfrom scipy.stats import norm"


def _distributions(project: Path) -> dict[str, tuple[str, ...]]:
    with _resolve(project) as resolved:
        return dict(resolved.project_modules.distributions)


def test_a_package_the_preamble_imports_is_one_the_deployment_installs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "project"
    _make_project(project, monkeypatch, preamble=_SCIPY_PREAMBLE)

    assert _distributions(project)["scipy"] == ("the preamble",)


def test_a_utility_files_import_counts_as_the_pipelines_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "project"
    _make_project(project, monkeypatch, helpers="import tomlkit\n\nFACTOR = 3\n")

    assert _distributions(project)["tomlkit"] == ("utility/helpers.py",)


def test_a_nodes_own_code_names_its_packages_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "project"
    _make_project(project, monkeypatch)
    pipeline = tmp_path / "project" / "pipeline.py"
    body = "    return quote.with_columns("
    source = pipeline.read_text(encoding="utf-8")
    assert source.count(body) == 1
    pipeline.write_text(source.replace(body, f"    import tomlkit\n{body}"), encoding="utf-8")

    assert _distributions(project)["tomlkit"] == ("node 'scaled'",)


def test_the_image_and_a_databricks_model_pin_what_the_served_code_imports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One list feeds the image's pins, the release's recorded runtime and a Databricks
    model's lock, so every target installs the package at the version installed here."""
    from importlib.metadata import version

    from haute.deploy import _mlflow
    from haute.deploy._container import _pinned_dockerfile_deps, runtime_versions

    project = tmp_path / "project"
    _make_project(project, monkeypatch, preamble=_SCIPY_PREAMBLE)
    pin = f"scipy=={version('scipy')}"
    roots: list[str] = []
    monkeypatch.setattr(_mlflow, "lock_requirements", lambda given, **_: roots.extend(given))

    with _resolve(project) as resolved:
        assert pin in _pinned_dockerfile_deps(resolved)
        assert pin in runtime_versions(resolved)
        _mlflow.served_lock(resolved, ServedHaute(f"haute=={haute.__version__}"))

    assert pin in roots


def test_a_databricks_model_pins_a_package_only_the_image_pins_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex review R1-3 (codebase audit A10-6): resolution left out every package the
    container image pins itself, for every target, but a Databricks model's lock pins only
    MLflow, Polars, pandas and NumPy beside what it is given: a served ``import pyarrow``
    reached Model Serving as whatever haute's own range let the resolver pick, not the
    version the repository locks. Each target leaves out what its own runtime pins."""
    import dataclasses
    from importlib.metadata import version

    from haute.deploy import _mlflow

    project = tmp_path / "project"
    _make_project(project, monkeypatch, helpers="import pyarrow.compute\n\nFACTOR = 3\n")
    roots: list[str] = []
    monkeypatch.setattr(_mlflow, "lock_requirements", lambda given, **_: roots.extend(given))
    databricks = dataclasses.replace(DeployConfig.from_project(project), target="databricks")

    with resolve_config(databricks) as resolved:
        assert dict(resolved.project_modules.distributions)["pyarrow"] == ("utility/helpers.py",)
        _mlflow.served_lock(resolved, ServedHaute(f"haute=={haute.__version__}"))
    with _resolve(project) as resolved:
        assert "pyarrow" not in dict(resolved.project_modules.distributions)

    assert f"pyarrow=={version('pyarrow')}" in roots


def test_a_package_the_scoring_runtime_names_is_left_to_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The pipeline file's own ``import polars`` adds no second pin beside the runtime's."""
    from haute.deploy._container import _pinned_dockerfile_deps

    project = tmp_path / "project"
    _make_project(project, monkeypatch, helpers="import polars\n\nFACTOR = 3\n")

    with _resolve(project) as resolved:
        pins = _pinned_dockerfile_deps(resolved)

    assert len([pin for pin in pins if pin.startswith("polars==")]) == 1


@pytest.mark.timeout(300)
def test_a_pipeline_importing_a_package_outside_the_scoring_runtime_is_served(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Before DPL-16 this pipeline deployed green and answered every quote 422
    ``preamble_failed``: scipy is installed wherever haute is and was left out of the image.
    The app is served where nothing outside the image's lock can be imported."""
    from haute.deploy._container import prepare_build_directory
    from tests.test_container_smoke_script import _SLIM_APP_CHILD, _modules_outside_the_image

    project = tmp_path / "project"
    _make_project(
        project,
        monkeypatch,
        preamble=_SCIPY_PREAMBLE,
        factor="FACTOR * int(norm.cdf(0) * 2)",
    )
    with _resolve(project) as resolved:
        validate_deploy(resolved)
        image = tmp_path / "image"
        manifest_path = prepare_build_directory(resolved, image)
    runtime = json.loads(manifest_path.read_text(encoding="utf-8"))["container_dependencies"][1:]
    blocked = _modules_outside_the_image(runtime)
    assert any(pin.startswith("scipy==") for pin in runtime)
    assert "scipy" not in blocked and "mlflow" in blocked

    child = tmp_path / "serve_one_quote.py"
    child.write_text(_SLIM_APP_CHILD, encoding="utf-8")
    completed = subprocess.run(
        [sys.executable, str(child), str(project / "golden_request.json"), json.dumps(blocked)],
        cwd=image,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=240,
    )

    assert completed.returncode == 0, completed.stderr[-4000:]
    result = json.loads(completed.stdout.strip().splitlines()[-1])
    assert result["status"] == 200, result
    assert result["body"]["rows"] == [{"fixture_value": 30}]


class _InstalledPackage:
    """A stand-in for an installed distribution: its recorded files and where it came from."""

    def __init__(self, *files: str, direct_url: str | None = None) -> None:
        from pathlib import PurePosixPath

        self.files = [PurePosixPath(file) for file in files]
        self._direct_url = direct_url

    def read_text(self, filename: str) -> str | None:
        return self._direct_url if filename == "direct_url.json" else None


def _install(monkeypatch: pytest.MonkeyPatch, **packages: tuple[str, _InstalledPackage]) -> None:
    """Make *packages* the installed ones: each distribution's top-level package and files."""
    from haute.deploy import _project_modules

    providers: dict[str, list[str]] = {}
    for name, (top_level, _package) in packages.items():
        providers.setdefault(top_level, []).append(name.replace("_", "-"))
    monkeypatch.setattr(_project_modules, "_providers", lambda: providers)
    monkeypatch.setattr(
        _project_modules, "_distribution", lambda name: packages[name.replace("-", "_")][1]
    )


def test_of_the_packages_sharing_a_namespace_the_one_holding_the_module_is_taken(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from haute.deploy._project_modules import resolve_project_modules

    _install(
        monkeypatch,
        cloud_storage=("cloud", _InstalledPackage("cloud/storage/__init__.py")),
        cloud_tables=("cloud", _InstalledPackage("cloud/tables.cpython-311-x86_64-linux-gnu.so")),
        cloud_queues=("cloud", _InstalledPackage("cloud/queues/__init__.py")),
    )

    modules = resolve_project_modules(
        "from cloud.storage import bucket\nfrom cloud import tables\n", tmp_path
    )

    assert modules.distributions == (
        ("cloud-storage", ("the preamble",)),
        ("cloud-tables", ("the preamble",)),
    )


def test_packages_sharing_a_namespace_are_all_taken_when_no_file_settles_which(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from haute.deploy._project_modules import resolve_project_modules

    _install(
        monkeypatch,
        cloud_storage=("cloud", _InstalledPackage()),
        cloud_queues=("cloud", _InstalledPackage()),
    )

    modules = resolve_project_modules("import cloud.storage\n", tmp_path)

    assert [name for name, _ in modules.distributions] == ["cloud-queues", "cloud-storage"]


def test_a_module_no_installed_package_provides_is_refused_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It imports here, so the deploy's own checks would pass, and no deployment could
    install it."""
    project = tmp_path / "project"
    _make_project(
        project, monkeypatch, preamble="from utility.helpers import FACTOR\nimport loose_dpl16"
    )
    loose = tmp_path / "loose"
    loose.mkdir()
    module = tmp_path / "loose" / "loose_dpl16.py"
    module.write_text("VALUE = 1\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(loose))

    with pytest.raises(DeployError, match=r"'loose_dpl16' \(line \d+\), which no installed"):
        _resolve(project)


def test_a_module_that_does_not_import_here_is_left_to_the_dry_run(tmp_path: Path) -> None:
    from haute.deploy._project_modules import resolve_project_modules

    modules = resolve_project_modules(
        "try:\n    import nothing_provides_dpl16\nexcept ImportError:\n    pass\n", tmp_path
    )

    assert modules.unbundled_imports == () and modules.distributions == ()


def test_a_package_installed_from_a_path_is_refused_since_its_version_names_other_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from haute.deploy._project_modules import resolve_project_modules

    _install(
        monkeypatch,
        pricing_lib=(
            "pricing_lib",
            _InstalledPackage(
                "pricing_lib/__init__.py", direct_url='{"url": "file:///work/pricing-lib"}'
            ),
        ),
    )

    modules = resolve_project_modules("import pricing_lib\n", tmp_path)

    assert modules.distributions == ()
    (message,) = modules.unbundled_imports
    assert "'pricing_lib' (line 1)" in message
    assert "installed from file:///work/pricing-lib" in message


def test_a_package_the_runtime_pins_itself_is_not_judged_by_the_import_rule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every pipeline imports Polars, which the scoring runtime pins as it always has: a
    machine whose Polars came from a local wheel deploys as before. The same import of a
    package only the pipeline brings in is refused."""
    from haute.deploy._container import runtime_distribution_names
    from haute.deploy._project_modules import resolve_project_modules

    from_a_path = _InstalledPackage(
        "polars/__init__.py", direct_url='{"url": "file:///wheels/polars.whl"}'
    )
    _install(monkeypatch, polars=("polars", from_a_path))
    assert "polars" in runtime_distribution_names()

    pinned_anyway = resolve_project_modules(
        "import polars\n", tmp_path, installed_anyway=runtime_distribution_names()
    )
    judged = resolve_project_modules("import polars\n", tmp_path)

    assert (pinned_anyway.distributions, pinned_anyway.unbundled_imports) == ((), ())
    assert len(judged.unbundled_imports) == 1


# ── each import judged as execution resolves it ───────────────────────────────


def test_a_project_file_named_like_an_installed_package_hides_nothing(tmp_path: Path) -> None:
    """Second branch review P03-2: execution never imports from the project's folders, so a
    node's ``import packaging`` imports the installed package whatever ``packaging.py`` the
    pipeline folder holds; the scan let that file hide the import, and the deployment
    installed no ``packaging``."""
    from haute.deploy._project_modules import resolve_project_modules

    pipeline_dir = tmp_path / "rating"
    pipeline_dir.mkdir()
    (pipeline_dir / "packaging.py").write_text("SHADOW = 1\n", encoding="utf-8")

    modules = resolve_project_modules("", pipeline_dir, [("score", "import packaging\ndf = df")])

    assert "packaging" in dict(modules.distributions)
    assert modules.unbundled_imports == ()


def test_a_node_importing_project_code_the_bundle_does_not_carry_is_refused(
    tmp_path: Path,
) -> None:
    from haute.deploy._project_modules import resolve_project_modules

    pipeline_dir = tmp_path / "rating"
    pipeline_dir.mkdir()
    (pipeline_dir / "helpers_only_here.py").write_text("RATE = 1\n", encoding="utf-8")

    modules = resolve_project_modules(
        "", pipeline_dir, [("score", "import helpers_only_here\ndf = df")]
    )

    (message,) = modules.unbundled_imports
    assert "node 'score' imports project module 'helpers_only_here'" in message


def test_utility_is_judged_like_any_import_when_the_project_has_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Second branch review P03-3: with no project ``utility``, an import of ``utility``
    is another package's, which execution imports from the path; the scan let it through
    unjudged, so the deployment carried neither the files nor the package."""
    from haute.deploy._project_modules import resolve_project_modules

    pipeline_dir = tmp_path / "rating"
    pipeline_dir.mkdir()
    elsewhere = tmp_path / "site"
    (elsewhere / "utility").mkdir(parents=True)
    (elsewhere / "utility" / "__init__.py").write_text("FACTOR = 2\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(elsewhere))

    modules = resolve_project_modules("from utility import FACTOR\n", pipeline_dir)

    assert modules.utility is None
    # A folder on the path is no installed distribution: refused, never passed unjudged.
    assert any("utility" in message for message in modules.unbundled_imports)
