"""Tests for haute.cli._deploy — the ``haute deploy`` command."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import ANY, MagicMock, patch

import pytest

from haute.cli import cli
from haute.cli._deploy import _CI_PROVIDER_ENV_VARS
from haute.errors import DeployError
from tests._project import use_project

if TYPE_CHECKING:
    from click.testing import CliRunner


def _make_toml(tmp_path: Path) -> None:
    (tmp_path / "haute.toml").write_text(
        '[project]\nname = "t"\npipeline = "main.py"\n'
        '[deploy]\nmodel_name = "test-model"\nendpoint_name = "test-ep"\n'
        '[test_quotes]\ndir = "tests/quotes"\n',
    )
    (tmp_path / "main.py").write_text(
        'import haute\n\npipeline = haute.Pipeline("test")\n',
        encoding="utf-8",
    )


def _mock_resolved() -> MagicMock:
    """Build a mock ResolvedDeploy."""
    resolved = MagicMock()
    resolved.close = MagicMock()
    resolved.config.target = "databricks"
    resolved.pruned_graph.nodes = [MagicMock(), MagicMock()]
    resolved.pruned_graph.edges = [MagicMock()]
    resolved.removed_node_ids = ["sink1"]
    resolved.artifacts = {"model.cbm": Path("model.cbm")}
    resolved.input_node_ids = ["quotes"]
    resolved.output_node_id = "output"
    resolved.input_schema = {"VehPower": "Int64"}
    resolved.output_schema = {"premium": "Float64"}
    return resolved


def _clear_ci_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove every CI marker recognised by the deploy guard."""
    for var in _CI_PROVIDER_ENV_VARS:
        monkeypatch.delenv(var, raising=False)


@pytest.fixture(autouse=True)
def _databricks_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    """The secrets a generated workflow gives a Databricks deploy, which it checks first.

    ``tests/test_databricks_serving.py`` covers a deploy refused for missing ones.
    """
    for name, value in {
        "DATABRICKS_MLFLOW_HOST": "https://mlflow.example",
        "DATABRICKS_MLFLOW_TOKEN": "mlflow-token",
        "DATABRICKS_RATING_HOST": "https://rating.example",
        "DATABRICKS_RATING_TOKEN": "rating-token",
    }.items():
        monkeypatch.setenv(name, value)
    for name in ("MLFLOW_TRACKING_URI", "DATABRICKS_CONFIG_PROFILE", "MLFLOW_ENABLE_DB_SDK"):
        monkeypatch.delenv(name, raising=False)


class TestDeploy:
    @pytest.mark.parametrize("args", [["deploy"], ["deploy", "--dry-run"]])
    def test_a_workbench_project_hosts_no_scoring_api(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        args: list[str],
    ) -> None:
        """A workbench project releases the underwriter app: deploy refuses before it reads
        or resolves anything, a dry run included, in CI or not (specs/cli)."""
        use_project(tmp_path)
        monkeypatch.setenv("GITHUB_ACTIONS", "true")
        _make_toml(tmp_path)
        toml = tmp_path / "haute.toml"
        toml.write_text(
            toml.read_text(encoding="utf-8") + "[workbench]\nenabled = true\n", encoding="utf-8"
        )

        with patch("haute.deploy._config.resolve_config") as resolve:
            result = runner.invoke(cli, args)

        assert result.exit_code == 1
        assert "prices in the workbench, which hosts no scoring API" in result.output
        assert "haute app build" in result.output
        assert "Loaded config" not in result.output
        resolve.assert_not_called()

    def test_non_ci_non_dry_run_blocked(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Deploys must go through CI/CD unless --dry-run is used."""
        use_project(tmp_path)
        _make_toml(tmp_path)
        _clear_ci_env(monkeypatch)

        result = runner.invoke(cli, ["deploy"])
        assert result.exit_code == 1
        assert "ci/cd" in result.output.lower() or "dry-run" in result.output.lower()

    def test_dry_run_skips_actual_deploy(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        use_project(tmp_path)
        _make_toml(tmp_path)

        resolved = _mock_resolved()

        with (
            patch("haute.deploy._config.resolve_config", return_value=resolved),
            patch("haute.deploy._validators.validate_deploy", return_value=[]),
        ):
            result = runner.invoke(cli, ["deploy", "--dry-run"])

        assert result.exit_code == 0, result.output
        assert "dry run" in result.output.lower()
        resolved.close.assert_called_once_with()

    def test_a_deployment_answering_quote_by_quote_is_marked_with_its_reasons(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from haute.deploy._request_rows import RequestRows, RowRefusal

        use_project(tmp_path)
        _make_toml(tmp_path)
        resolved = _mock_resolved()
        resolved.request_rows = RequestRows(
            "quote_by_quote", (RowRefusal("calc", "calc", "sort", "reorders"),)
        )
        with (
            patch("haute.deploy._config.resolve_config", return_value=resolved),
            patch("haute.deploy._validators.validate_deploy", return_value=[]),
        ):
            result = runner.invoke(cli, ["deploy", "--dry-run"])

        assert result.exit_code == 0, result.output
        assert (
            "! Answers several quotes per request one quote at a time: 'calc' (sort) can "
            "change the quotes' order" in result.output
        )

    def test_toml_pipeline_uses_shared_resolver(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        use_project(tmp_path)
        _make_toml(tmp_path)

        resolved = _mock_resolved()
        resolved_path = (tmp_path / "main.py").resolve()

        with (
            patch(
                "haute.cli._deploy.resolve_pipeline_file",
                return_value=resolved_path,
            ) as resolve_pipeline,
            patch("haute.deploy._config.resolve_config", return_value=resolved) as resolve_deploy,
            patch("haute.deploy._validators.validate_deploy", return_value=[]),
        ):
            result = runner.invoke(cli, ["deploy", "--dry-run"])

        assert result.exit_code == 0, result.output
        resolve_pipeline.assert_called_once_with(tmp_path)
        assert resolve_deploy.call_args.args[0].pipeline_file == resolved_path

    def test_no_toml_cli_passes_a_canonical_pipeline_to_resolution(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        use_project(tmp_path)
        pipeline = tmp_path / "rating.py"
        pipeline.write_text('import haute\npipeline = haute.Pipeline("rating")\n')
        resolved = _mock_resolved()

        with (
            patch("haute.deploy._config.resolve_config", return_value=resolved) as resolve_deploy,
            patch("haute.deploy._validators.validate_deploy", return_value=[]),
        ):
            result = runner.invoke(
                cli,
                ["deploy", "rating.py", "--model-name", "rating", "--dry-run"],
            )

        assert result.exit_code == 0, result.output
        assert resolve_deploy.call_args.args[0].pipeline_file == pipeline.resolve()

    def test_resolution_failure(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        use_project(tmp_path)
        _make_toml(tmp_path)

        with patch("haute.deploy._config.resolve_config", side_effect=ValueError("No output node")):
            result = runner.invoke(cli, ["deploy", "--dry-run"])

        assert result.exit_code == 1
        assert "resolution failed" in result.output.lower() or "no output" in result.output.lower()

    def test_validation_failure(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        use_project(tmp_path)
        _make_toml(tmp_path)

        resolved = _mock_resolved()

        with (
            patch("haute.deploy._config.resolve_config", return_value=resolved),
            patch(
                "haute.deploy._validators.validate_deploy",
                side_effect=DeployError(
                    "Deploy validation failed",
                    structural_errors=["Missing artifact"],
                    test_quote_errors=[],
                ),
            ),
        ):
            result = runner.invoke(cli, ["deploy", "--dry-run"])

        assert result.exit_code == 1
        assert "validation failed" in result.output.lower()
        resolved.close.assert_called_once_with()

    def test_validation_quote_results_render_without_rescoring(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        use_project(tmp_path)
        _make_toml(tmp_path)

        resolved = _mock_resolved()
        quote_results = [
            {
                "file": "ok.json",
                "rows": 5,
                "status": "ok",
                "time_ms": 10,
                "error": "",
                "left_out": 2,
            },
        ]

        with (
            patch("haute.deploy._config.resolve_config", return_value=resolved),
            patch(
                "haute.deploy._validators.validate_deploy",
                return_value=quote_results,
            ) as validate,
            patch(
                "haute.deploy._validators.score_test_quotes",
                side_effect=AssertionError("CLI must render validation results without rescoring"),
            ) as scorer,
        ):
            result = runner.invoke(cli, ["deploy", "--dry-run"])

        assert result.exit_code == 0, result.output
        assert "ok.json" in result.output
        assert (
            "  ! 2 test quotes are MTAs or cancellations, which the endpoint does not price: "
            "left out" in result.output
        )
        validate.assert_called_once_with(resolved)
        scorer.assert_not_called()

    def test_deploy_success_in_ci(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        use_project(tmp_path)
        _make_toml(tmp_path)
        monkeypatch.setenv("CI", "true")

        resolved = _mock_resolved()
        deploy_result = MagicMock()
        deploy_result.build_dir = None
        deploy_result.model_name = "test-model"
        deploy_result.model_version = 2
        deploy_result.endpoint_url = "https://host/serving-endpoints/test-ep/invocations"
        deploy_result.model_uri = None

        with (
            patch("haute.deploy._config.resolve_config", return_value=resolved),
            patch("haute.deploy._validators.validate_deploy", return_value=[]),
            patch("haute.deploy.deploy_resolved", return_value=deploy_result),
        ):
            result = runner.invoke(cli, ["deploy"])

        assert result.exit_code == 0, result.output
        assert "deployed" in result.output.lower() or "v2" in result.output
        assert "invocations" in result.output

    def test_a_target_whose_service_the_deploy_updated_says_where_it_serves(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """DPL-13: an Azure Container Apps deploy updates the container app, so its report
        names the image and the address the new revision serves at, never a manual step."""
        use_project(tmp_path)
        _make_toml(tmp_path)
        monkeypatch.setenv("CI", "true")
        resolved = _mock_resolved()
        resolved.config.target = "azure-container-apps"
        deploy_result = MagicMock()
        deploy_result.build_dir = None
        deploy_result.model_name = "test-model"
        deploy_result.model_version = "abc1234"
        deploy_result.endpoint_url = "https://motor-staging.example.azurecontainerapps.io"
        deploy_result.model_uri = "registry.example/test-model:abc1234"

        with (
            patch("haute.deploy._config.resolve_config", return_value=resolved),
            patch("haute.deploy._validators.validate_deploy", return_value=[]),
            patch("haute.deploy.deploy_resolved", return_value=deploy_result),
        ):
            result = runner.invoke(cli, ["deploy"])

        assert result.exit_code == 0, result.output
        assert "Deployed: test-model at abc1234" in result.output
        assert "Image: registry.example/test-model:abc1234" in result.output
        assert "POST https://motor-staging.example.azurecontainerapps.io/quote" in result.output
        assert "was not updated" not in result.output

    @pytest.mark.parametrize("target", ["aws-ecs", "gcp-run"])
    def test_build_and_push_only_target_succeeds_and_names_the_image(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        target: str,
    ) -> None:
        use_project(tmp_path)
        _make_toml(tmp_path)
        monkeypatch.setenv("CI", "true")

        resolved = _mock_resolved()
        resolved.config.target = target
        deploy_result = MagicMock()
        deploy_result.build_dir = None
        deploy_result.model_name = "test-model"
        deploy_result.model_version = 2
        deploy_result.endpoint_url = None
        deploy_result.model_uri = "registry.example/test-model:abc"

        with (
            patch("haute.deploy._config.resolve_config", return_value=resolved),
            patch("haute.deploy._validators.validate_deploy", return_value=[]),
            patch("haute.deploy.deploy_resolved", return_value=deploy_result),
        ):
            result = runner.invoke(cli, ["deploy"])

        assert result.exit_code == 0, result.output
        # The push is a step, which the target says as it takes it: the command words
        # the outcome alone, so a log reads each once.
        assert "Image pushed" not in result.output
        assert f"The {target} service was not updated" in result.output
        assert "Point the service at registry.example/test-model:abc" in result.output
        assert "Deployed:" not in result.output
        assert "mlflow models serve" not in result.output

    def test_container_target_names_the_image_not_an_mlflow_hint(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        use_project(tmp_path)
        _make_toml(tmp_path)
        monkeypatch.setenv("CI", "true")

        resolved = _mock_resolved()
        resolved.config.target = "container"
        deploy_result = MagicMock()
        deploy_result.build_dir = None
        deploy_result.model_name = "test-model"
        deploy_result.model_version = "abc"
        deploy_result.endpoint_url = None
        deploy_result.model_uri = "test-model:abc"

        with (
            patch("haute.deploy._config.resolve_config", return_value=resolved),
            patch("haute.deploy._validators.validate_deploy", return_value=[]),
            patch("haute.deploy.deploy_resolved", return_value=deploy_result),
        ):
            result = runner.invoke(cli, ["deploy"])

        assert result.exit_code == 0, result.output
        assert "Deployed: test-model at abc" in result.output
        assert "Image: test-model:abc" in result.output
        assert "mlflow models serve" not in result.output

    def test_keep_build_ships_with_the_build_kept_and_names_it(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # DEP-R12A: a build's directory is removed once it shipped, unless asked to keep it.
        use_project(tmp_path)
        _make_toml(tmp_path)
        monkeypatch.setenv("CI", "true")
        resolved = _mock_resolved()
        resolved.config.target = "container"
        deploy_result = MagicMock()
        deploy_result.model_name = "test-model"
        deploy_result.model_version = "abc"
        deploy_result.endpoint_url = None
        deploy_result.model_uri = "test-model:abc"
        deploy_result.build_dir = tmp_path / ".haute_build" / "test-model-x1"

        with (
            patch("haute.deploy._config.resolve_config", return_value=resolved),
            patch("haute.deploy._validators.validate_deploy", return_value=[]),
            patch("haute.deploy.deploy_resolved", return_value=deploy_result) as ship,
        ):
            result = runner.invoke(cli, ["deploy", "--keep-build"])

        assert result.exit_code == 0, result.output
        ship.assert_called_once_with(resolved, progress=ANY, keep_build=True)
        assert f"Build kept in {deploy_result.build_dir}" in result.output

    @pytest.mark.parametrize("fails", [False, True], ids=["serves", "fails"])
    def test_a_deploy_prints_each_step_as_its_target_takes_it(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        fails: bool,
    ) -> None:
        """A CI log is where a release is watched. A rehearsal on Azure DevOps
        (2026-12-11) showed a deploy step that printed nothing for the minute and a half
        it built the image and waited for the container app, and would have printed
        nothing for the ten minutes a revision may take: the command gave its target no
        way to say a step. Each is printed as it happens, before the outcome, and a
        deploy that fails has said how far it got."""
        use_project(tmp_path)
        _make_toml(tmp_path)
        monkeypatch.setenv("CI", "true")
        resolved = _mock_resolved()
        resolved.config.target = "azure-container-apps"
        deploy_result = MagicMock()
        deploy_result.build_dir = None
        deploy_result.model_name = "test-model"
        deploy_result.model_version = "abc1234"
        deploy_result.endpoint_url = "https://test-model.example.azurecontainerapps.io"
        deploy_result.model_uri = "registry.example/test-model:abc1234"
        building = "Building Docker image: registry.example/test-model:abc1234"
        started = "  ✓ Started the revision test-model--h1 on registry.example/test-model@sha256:aa"

        def ship(shipped: object, progress: object = None, *, keep_build: bool = False) -> object:
            assert callable(progress)
            progress(building)
            progress(started)
            if fails:
                raise DeployError("The revision test-model--h1 did not answer /health.")
            return deploy_result

        with (
            patch("haute.deploy._config.resolve_config", return_value=resolved),
            patch("haute.deploy._validators.validate_deploy", return_value=[]),
            patch("haute.deploy._container.deploy_to_platform_container", side_effect=ship),
        ):
            result = runner.invoke(cli, ["deploy"])

        lines = result.output.splitlines()
        # A step its target set out (indented, ticked) is printed as it is; a bare one is
        # set under the command's own lines.
        said_building = lines.index(f"  … {building}")
        said_started = lines.index(started)
        assert said_building < said_started
        if fails:
            assert result.exit_code == 1, result.output
            failed = next(i for i, line in enumerate(lines) if "Deployment failed" in line)
            assert said_started < failed
            return
        assert result.exit_code == 0, result.output
        assert said_started < lines.index("  ✓ Deployed: test-model at abc1234")

    def test_non_dry_run_resolves_once_and_ships_validated_resolved_deploy(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The CLI must deploy the exact ResolvedDeploy it validated and scored."""
        use_project(tmp_path)
        _make_toml(tmp_path)
        monkeypatch.setenv("CI", "true")

        validated_resolved = _mock_resolved()
        divergent_resolved = _mock_resolved()
        deploy_result = MagicMock()
        deploy_result.build_dir = None
        deploy_result.model_name = "test-model"
        deploy_result.model_version = 7
        deploy_result.endpoint_url = "https://host/serving-endpoints/test-ep/invocations"
        deploy_result.model_uri = None

        with (
            patch(
                "haute.deploy._config.resolve_config",
                return_value=validated_resolved,
            ) as cli_resolve,
            patch(
                "haute.deploy.resolve_config",
                return_value=divergent_resolved,
            ) as public_resolve,
            patch(
                "haute.deploy._validators.validate_deploy",
                return_value=[],
            ) as cli_validate,
            patch("haute.deploy.validate_deploy") as public_validate,
            patch(
                "haute.deploy._validators.score_test_quotes",
                side_effect=AssertionError("CLI must not score quotes outside validation"),
            ) as mock_score,
            patch("haute.deploy.deploy_to_mlflow", return_value=deploy_result) as backend,
        ):
            result = runner.invoke(cli, ["deploy"])

        assert result.exit_code == 0, result.output
        cli_resolve.assert_called_once()
        public_resolve.assert_not_called()
        cli_validate.assert_called_once_with(validated_resolved)
        public_validate.assert_not_called()
        mock_score.assert_not_called()
        backend.assert_called_once_with(validated_resolved, ANY, keep_build=False)

    def test_deploy_import_error(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        use_project(tmp_path)
        _make_toml(tmp_path)
        monkeypatch.setenv("CI", "true")

        resolved = _mock_resolved()

        with (
            patch("haute.deploy._config.resolve_config", return_value=resolved),
            patch("haute.deploy._validators.validate_deploy", return_value=[]),
            patch(
                "haute.deploy.deploy_resolved",
                side_effect=ImportError("No module named 'mlflow'"),
            ),
        ):
            result = runner.invoke(cli, ["deploy"])

        assert result.exit_code == 1
        assert "missing dependency" in result.output.lower() or "mlflow" in result.output.lower()

    def test_deploy_not_implemented(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        use_project(tmp_path)
        _make_toml(tmp_path)
        monkeypatch.setenv("CI", "true")

        resolved = _mock_resolved()

        with (
            patch("haute.deploy._config.resolve_config", return_value=resolved),
            patch("haute.deploy._validators.validate_deploy", return_value=[]),
            patch(
                "haute.deploy.deploy_resolved", side_effect=NotImplementedError("sagemaker planned")
            ),
        ):
            result = runner.invoke(cli, ["deploy"])

        assert result.exit_code == 1

    def test_deploy_unexpected_runtime_error_is_an_incident(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A backend programming failure is not relabelled as a deployment failure: it ends
        the command as an incident, its traceback written to the incident's record."""
        use_project(tmp_path)
        _make_toml(tmp_path)
        monkeypatch.setenv("CI", "true")
        resolved = _mock_resolved()

        with (
            patch("haute.deploy._config.resolve_config", return_value=resolved),
            patch("haute.deploy._validators.validate_deploy", return_value=[]),
            patch("haute.deploy.deploy_resolved", side_effect=RuntimeError("backend bug")),
        ):
            result = runner.invoke(cli, ["deploy"])

        assert result.exit_code == 1
        assert "does not recognise (incident " in result.output
        assert "Deployment failed" not in result.output
        assert "Traceback" not in result.output

    def test_endpoint_suffix_override(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        use_project(tmp_path)
        _make_toml(tmp_path)

        resolved = _mock_resolved()

        with (
            patch("haute.deploy._config.resolve_config", return_value=resolved),
            patch("haute.deploy._validators.validate_deploy", return_value=[]),
        ):
            result = runner.invoke(cli, ["deploy", "--dry-run", "--endpoint-suffix", "-staging"])

        assert result.exit_code == 0, result.output
        assert "-staging" in result.output


class TestResolutionFailures:
    """Resolution's expected failures are one line and exit 1; a defect keeps its traceback."""

    @pytest.mark.parametrize(
        "failure",
        [DeployError("no output node"), ValueError("no output node"), FileNotFoundError("x")],
    )
    def test_an_expected_failure_is_one_line(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        failure: Exception,
    ) -> None:
        use_project(tmp_path)
        _make_toml(tmp_path)
        with patch("haute.deploy._config.resolve_config", side_effect=failure):
            result = runner.invoke(cli, ["deploy", "--dry-run"])

        assert result.exit_code == 1
        assert isinstance(result.exception, SystemExit)
        assert f"Resolution failed: {failure}" in result.output

    def test_a_ci_job_without_mlflow_credentials_is_told_what_to_add(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """DPL-14: the error's own words name .env, which a CI job has none of."""
        from haute.modelling._mlflow_settings import MlflowDestinationUnconfigured

        use_project(tmp_path)
        _make_toml(tmp_path)
        failure = MlflowDestinationUnconfigured(
            "Databricks is not configured for MLflow", destination="databricks"
        )
        monkeypatch.setenv("CI", "true")
        with patch("haute.deploy._config.resolve_config", side_effect=failure):
            result = runner.invoke(cli, ["deploy", "--dry-run"])

        assert result.exit_code == 1
        assert f"Resolution failed: {failure}" in result.output
        assert "Add DATABRICKS_MLFLOW_HOST and DATABRICKS_MLFLOW_TOKEN" in result.output

    def test_a_type_error_is_an_incident_not_a_resolution_failure(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        use_project(tmp_path)
        _make_toml(tmp_path)
        with patch(
            "haute.deploy._config.resolve_config",
            side_effect=TypeError("unsupported operand"),
        ):
            result = runner.invoke(cli, ["deploy", "--dry-run"])

        assert result.exit_code == 1
        assert "does not recognise (incident " in result.output
        assert "Resolution failed" not in result.output


class TestDryRunSettings:
    """A dry run refuses a setting no deploy can use, as a deploy would, naming it (DPL-03).

    Nothing is patched: the check is resolution's first step, so the trivial pipeline
    file is never parsed.
    """

    @pytest.mark.parametrize(
        ("toml", "args", "named"),
        [
            ('[deploy]\ntarget = "nowhere"\n', [], "'nowhere' is not a deploy target"),
            ('[deploy]\ntarget = "sagemaker"\n', [], "planned but not yet implemented"),
            ('[deploy]\nmodel_name = ""\n', [], "[deploy] model_name"),
            ("", ["--model-name", ""], "--model-name"),
            ("[safety.approval]\nmin_approvers = -1\n", [], "min_approvers must be 0 or more"),
            (
                '[deploy.databricks]\nserving_workload_size = "Enormous"\n',
                [],
                "serving_workload_size must be one of Small, Medium, Large; got 'Enormous'",
            ),
            (
                '[deploy]\ntarget = "container"\n[deploy.container]\n'
                'base_image = "python:3.11.9-slim"\nport = 0\n',
                [],
                "port must be a port number from 1 to 65535",
            ),
        ],
    )
    def test_an_unusable_setting_is_refused_by_name(
        self,
        runner: CliRunner,
        tmp_path: Path,
        toml: str,
        args: list[str],
        named: str,
    ) -> None:
        use_project(tmp_path)
        (tmp_path / "haute.toml").write_text(
            '[project]\nname = "t"\npipeline = "main.py"\n' + toml, encoding="utf-8"
        )
        (tmp_path / "main.py").write_text(
            'import haute\n\npipeline = haute.Pipeline("t")\n', encoding="utf-8"
        )

        result = runner.invoke(cli, ["deploy", "--dry-run", *args])

        assert result.exit_code == 1, result.output
        assert isinstance(result.exception, SystemExit)
        assert named in result.output
        assert "Dry run complete" not in result.output
        if "deploy target" in named or "planned" in named:
            assert "aws-ecs, azure-container-apps, container, databricks, gcp-run" in result.output

    def test_a_missing_pipeline_file_is_one_line_and_the_hint(
        self, runner: CliRunner, tmp_path: Path
    ) -> None:
        use_project(tmp_path)
        (tmp_path / "haute.toml").write_text(
            '[project]\nname = "t"\npipeline = "gone.py"\n', encoding="utf-8"
        )

        result = runner.invoke(cli, ["deploy", "--dry-run"])

        assert result.exit_code == 1
        assert isinstance(result.exception, SystemExit)
        assert "Traceback" not in result.output
        # The command's own lines, not the log's.
        lines = [
            line for line in result.output.splitlines() if line.strip() and "[info" not in line
        ]
        assert lines[-2].startswith("Error: ") and "gone.py" in lines[-2], result.output
        assert lines[-1] == "  Correct haute.toml, or pass the pipeline file explicitly."
        assert [line for line in lines if line.startswith("Error")] == [lines[-2]]


class TestFromStaging:
    """``haute deploy --from-staging RECORD``: production released from the artefact the
    run's impact analysis checked, nothing built (specs/deploy, Production releases what the
    approved run checked)."""

    DIGEST = "acr.example.io/motor@sha256:" + "a" * 64

    @staticmethod
    def _project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        use_project(tmp_path)
        (tmp_path / "haute.toml").write_text(
            '[project]\nname = "motor"\npipeline = "main.py"\n'
            '[deploy]\ntarget = "azure-container-apps"\nmodel_name = "motor"\n'
            'endpoint_name = "motor"\n'
            '[deploy.container]\nregistry = "acr.example.io"\n'
            'base_image = "python:3.11.9-slim"\n'
            '[deploy.azure-container-apps]\nresource_group = "rg-pricing"\n'
            'container_app_name = "motor"\n',
            encoding="utf-8",
        )
        (tmp_path / "main.py").write_text(
            'import haute\n\npipeline = haute.Pipeline("motor")\n', encoding="utf-8"
        )
        monkeypatch.setenv("CI", "true")

    def _released(self) -> MagicMock:
        released = MagicMock()
        released.model_name = "motor"
        released.model_version = "abc1234"
        released.model_uri = self.DIGEST
        released.endpoint_url = "https://motor.example.azurecontainerapps.io"
        released.build_dir = None
        return released

    def test_it_releases_the_image_staging_runs_and_resolves_nothing(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._project(tmp_path, monkeypatch)

        def promote(
            config: object, record: object, *, release_code: object, progress: object
        ) -> MagicMock:
            assert (record, release_code) == (Path("checked.json"), None)
            assert callable(progress)
            progress(f"  ✓ The run checked {self.DIGEST} for commit c0ffee000000")
            return self._released()

        with (
            patch("haute.deploy.promote_staging", side_effect=promote) as promoted,
            patch(
                "haute.deploy._config.resolve_config",
                side_effect=AssertionError("nothing is built, so nothing is resolved"),
            ),
            patch(
                "haute.deploy.deploy_resolved",
                side_effect=AssertionError("nothing is built"),
            ),
        ):
            result = runner.invoke(cli, ["deploy", "--from-staging", "checked.json"])

        assert result.exit_code == 0, result.output
        (config, _record) = promoted.call_args.args
        assert (config.target, config.endpoint_suffix) == ("azure-container-apps", None)
        lines = result.output.splitlines()
        staged = lines.index(f"  ✓ The run checked {self.DIGEST} for commit c0ffee000000")
        assert staged < lines.index("  ✓ Deployed: motor at abc1234")
        assert f"Image: {self.DIGEST}" in lines
        assert "  POST https://motor.example.azurecontainerapps.io/quote" in lines

    _DATABRICKS = (
        '[project]\nname = "motor"\npipeline = "main.py"\n'
        '[deploy]\ntarget = "databricks"\nmodel_name = "motor"\n'
        'endpoint_name = "motor"\n'
    )
    _DATABRICKS_SECRETS = (
        "DATABRICKS_MLFLOW_HOST",
        "DATABRICKS_MLFLOW_TOKEN",
        "DATABRICKS_RATING_HOST",
        "DATABRICKS_RATING_TOKEN",
    )

    def test_a_databricks_project_releases_the_version_staging_serves(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The same command on Databricks: its four secrets are checked first, and the
        release is worded as a model version and the endpoint it serves on."""
        self._project(tmp_path, monkeypatch)
        (tmp_path / "haute.toml").write_text(self._DATABRICKS, encoding="utf-8")
        for name in self._DATABRICKS_SECRETS:
            monkeypatch.setenv(name, "https://dbx.example" if name.endswith("HOST") else "t")
        released = self._released()
        released.model_version = "4"
        released.model_uri = "models:/main.pricing.motor/4"
        released.endpoint_url = "https://dbx.example/serving-endpoints/motor/invocations"

        with patch("haute.deploy.promote_staging", return_value=released) as promoted:
            result = runner.invoke(cli, ["deploy", "--from-staging", "checked.json"])

        assert result.exit_code == 0, result.output
        (config, _record) = promoted.call_args.args
        assert (config.target, config.endpoint_suffix) == ("databricks", None)
        lines = result.output.splitlines()
        assert "  From: the release the run's checks passed (checked.json)" in lines
        assert "  ✓ Deployed: motor v4" in lines
        assert "  POST https://dbx.example/serving-endpoints/motor/invocations" in lines

    def test_a_databricks_release_names_a_missing_secret_before_it_reaches_databricks(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._project(tmp_path, monkeypatch)
        (tmp_path / "haute.toml").write_text(self._DATABRICKS, encoding="utf-8")
        for name in self._DATABRICKS_SECRETS:
            monkeypatch.delenv(name, raising=False)

        with patch("haute.deploy.promote_staging") as promoted:
            result = runner.invoke(cli, ["deploy", "--from-staging", "checked.json"])

        assert result.exit_code == 1
        assert "DATABRICKS_MLFLOW_TOKEN" in result.output
        promoted.assert_not_called()

    def test_a_databricks_release_reads_the_environment_s_overrides(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The Databricks page keeps production running with HAUTE_SERVING_SCALE_TO_ZERO on
        the production job: the release reads it, as a deploy does."""
        self._project(tmp_path, monkeypatch)
        (tmp_path / "haute.toml").write_text(self._DATABRICKS, encoding="utf-8")
        for name in self._DATABRICKS_SECRETS:
            monkeypatch.setenv(name, "https://dbx.example" if name.endswith("HOST") else "t")
        monkeypatch.setenv("HAUTE_SERVING_SCALE_TO_ZERO", "false")

        with patch("haute.deploy.promote_staging", return_value=self._released()) as promoted:
            result = runner.invoke(cli, ["deploy", "--from-staging", "checked.json"])

        assert result.exit_code == 0, result.output
        (config, _record) = promoted.call_args.args
        assert config.databricks.serving_scale_to_zero is False

    @pytest.mark.parametrize(
        ("flags", "named"),
        [
            (["--dry-run"], "--dry-run"),
            (["--endpoint-suffix", "-staging"], "--endpoint-suffix"),
            # Each would be dropped without a word: the release reads haute.toml alone.
            (["--model-name", "another"], "--model-name"),
            (["--keep-build"], "--keep-build"),
            (["main.py"], "pipeline file"),
        ],
    )
    def test_it_takes_nothing_it_would_not_use(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        flags: list[str],
        named: str,
    ) -> None:
        self._project(tmp_path, monkeypatch)

        with patch("haute.deploy.promote_staging") as promoted:
            result = runner.invoke(cli, ["deploy", "--from-staging", "checked.json", *flags])

        assert result.exit_code == 1, result.output
        assert "--from-staging" in result.output and named in result.output
        promoted.assert_not_called()

    def test_it_is_a_deploy_so_it_goes_through_ci(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._project(tmp_path, monkeypatch)
        _clear_ci_env(monkeypatch)

        with patch("haute.deploy.promote_staging") as promoted:
            result = runner.invoke(cli, ["deploy", "--from-staging", "checked.json"])

        assert result.exit_code == 1
        assert "Deploys must go through CI/CD" in result.output
        promoted.assert_not_called()

    def test_a_refusal_is_one_line_and_exits_1(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._project(tmp_path, monkeypatch)
        refusal = "staging's app records no release: deploy staging first."

        with patch("haute.deploy.promote_staging", side_effect=DeployError(refusal)):
            result = runner.invoke(cli, ["deploy", "--from-staging", "checked.json"])

        assert result.exit_code == 1
        assert f"Deployment failed: {refusal}" in result.output

    def test_the_release_code_reaches_the_release_and_needs_its_record(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._project(tmp_path, monkeypatch)

        with patch("haute.deploy.promote_staging", return_value=self._released()) as promoted:
            given = runner.invoke(
                cli, ["deploy", "--from-staging", "checked.json", "--release-code", "AB12CD34"]
            )
            alone = runner.invoke(cli, ["deploy", "--release-code", "ab12cd34"])

        assert given.exit_code == 0, given.output
        assert promoted.call_args.kwargs["release_code"] == "AB12CD34"
        assert alone.exit_code == 2

    def test_the_production_step_writes_the_receipt_of_what_it_released(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from haute.deploy._mlflow import DeployResult
        from haute.deploy._release_record import AppImage, passed, read_record, staged, write_record

        self._project(tmp_path, monkeypatch)
        staging = AppImage(app="motor-staging", image=self.DIGEST, version="abc1234", revision="r1")
        checked = passed(
            passed(
                staged(
                    target="azure-container-apps",
                    model="motor",
                    commit="c" * 40,
                    artefact=staging,
                    environ={},
                ),
                "smoked",
                environ={},
            ),
            "checked",
            environ={},
        )
        write_record(tmp_path / "checked.json", checked)
        production = AppImage(app="motor", image=self.DIGEST, version="abc1234", revision="r9")
        shipped = DeployResult(
            model_name="motor",
            model_version="abc1234",
            model_uri=self.DIGEST,
            endpoint_url="https://motor.example.azurecontainerapps.io",
            artefact=production,
        )

        with patch("haute.deploy.promote_staging", return_value=shipped):
            result = runner.invoke(
                cli,
                [
                    "deploy",
                    "--from-staging",
                    str(tmp_path / "checked.json"),
                    "--record",
                    str(tmp_path / "released.json"),
                ],
            )

        assert result.exit_code == 0, result.output
        receipt = read_record(tmp_path / "released.json", written_by="released")
        assert (receipt.staging, receipt.production) == (staging, production)
        assert receipt.release_code == checked.release_code


class TestTheReleaseCode:
    """``promote_staging`` given a release code: GitLab binds a release to the impact
    report its starter read by that code (specs/deploy, One checked release per run)."""

    @staticmethod
    def _checked(tmp_path: Path) -> str:
        from haute.deploy._release_record import AppImage, passed, staged, write_record

        record = passed(
            passed(
                staged(
                    target="azure-container-apps",
                    model="motor",
                    commit="c" * 40,
                    artefact=AppImage(
                        app="motor-staging",
                        image="acr.example.io/motor@sha256:" + "a" * 64,
                        version="abc1234",
                        revision="r1",
                    ),
                    environ={},
                ),
                "smoked",
                environ={},
            ),
            "checked",
            environ={},
        )
        write_record(tmp_path / "checked.json", record)
        assert record.release_code is not None
        return record.release_code

    @staticmethod
    def _config() -> object:
        from haute.deploy._config import (
            AzureContainerAppsConfig,
            ContainerConfig,
            DeployConfig,
        )

        return DeployConfig(
            pipeline_file=Path("main.py"),
            model_name="motor",
            target="azure-container-apps",
            container=ContainerConfig(base_image="python:3.11.9-slim", registry="acr.example.io"),
            azure_container_apps=AzureContainerAppsConfig(
                resource_group="rg-pricing", container_app_name="motor"
            ),
            project_dir=Path(),
        )

    @pytest.mark.parametrize(
        ("given", "says"),
        [
            ("", "No release code was given"),
            ("  ", "HAUTE_RELEASE_CODE"),
            ("0badc0de", "is not this release's"),
        ],
    )
    def test_an_empty_or_another_code_is_refused_before_anything_changes(
        self, tmp_path: Path, given: str, says: str
    ) -> None:
        from haute.deploy import promote_staging

        self._checked(tmp_path)
        with (
            patch("haute.deploy._azure_container_apps.promote_to_container_app") as released,
            pytest.raises(DeployError, match=says),
        ):
            promote_staging(self._config(), tmp_path / "checked.json", release_code=given)
        released.assert_not_called()

    def test_the_records_code_in_any_case_releases_it(self, tmp_path: Path) -> None:
        from haute.deploy import promote_staging

        code = self._checked(tmp_path)
        with patch("haute.deploy._azure_container_apps.promote_to_container_app") as released:
            promote_staging(self._config(), tmp_path / "checked.json", release_code=code.upper())
        released.assert_called_once()


class TestTheStagingDeployRecordsWhatItPutIntoService:
    """specs/deploy, Production releases what the approved run checked: ``--record`` writes
    the run's release record of what the staging deploy put into service, and is refused,
    before anything is resolved, where there is no such record to write."""

    _COMMIT = "d" * 40

    @staticmethod
    def _azure_toml(tmp_path: Path, target: str = "azure-container-apps") -> None:
        (tmp_path / "haute.toml").write_text(
            '[project]\nname = "t"\npipeline = "main.py"\n'
            f'[deploy]\nmodel_name = "test-model"\ntarget = "{target}"\n'
            '[deploy.container]\nbase_image = "python:3.11.9-slim"\n'
            '[test_quotes]\ndir = "tests/quotes"\n'
            '[ci.staging]\nendpoint_suffix = "-staging"\n',
        )
        (tmp_path / "main.py").write_text(
            'import haute\n\npipeline = haute.Pipeline("test")\n', encoding="utf-8"
        )

    def test_a_staging_deploy_writes_the_record_of_its_image(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from haute.deploy._mlflow import DeployResult
        from haute.deploy._release_record import AppImage, read_record

        use_project(tmp_path)
        self._azure_toml(tmp_path)
        monkeypatch.setenv("CI", "true")
        resolved = _mock_resolved()
        resolved.config.target = "azure-container-apps"
        image = AppImage(
            app="test-model-staging",
            image="registry.example/test-model@sha256:" + "e" * 64,
            version="ddddddd",
            revision="test-model-staging--r7",
        )
        shipped = DeployResult(
            model_name="test-model",
            model_version="ddddddd",
            model_uri="registry.example/test-model:ddddddd",
            endpoint_url="https://test-model-staging.example.azurecontainerapps.io",
            artefact=image,
        )

        with (
            patch("haute.deploy._config.resolve_config", return_value=resolved),
            patch("haute.deploy._validators.validate_deploy", return_value=[]),
            patch("haute.deploy.deploy_resolved", return_value=shipped),
            patch("haute.deploy._utils.checked_out_commit", return_value=self._COMMIT),
        ):
            result = runner.invoke(
                cli,
                [
                    "deploy",
                    "--endpoint-suffix",
                    "-staging",
                    "--record",
                    str(tmp_path / "staged.json"),
                ],
            )

        assert result.exit_code == 0, result.output
        record = read_record(
            tmp_path / "staged.json",
            written_by="staged",
            target="azure-container-apps",
            model="test-model",
        )
        assert (record.staging, record.commit) == (image, self._COMMIT)

    @pytest.mark.parametrize(
        ("target", "given", "says"),
        [
            ("azure-container-apps", ["--dry-run", "--endpoint-suffix", "-staging"], "a dry run"),
            ("container", ["--endpoint-suffix", "-staging"], "a container production step"),
            ("azure-container-apps", [], "this deploy is not to staging"),
            ("azure-container-apps", ["--endpoint-suffix", "-other"], "is not to staging"),
        ],
    )
    def test_a_record_no_staging_deploy_writes_is_refused_before_anything_is_resolved(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        target: str,
        given: list[str],
        says: str,
    ) -> None:
        use_project(tmp_path)
        self._azure_toml(tmp_path, target)
        monkeypatch.setenv("CI", "true")

        with patch("haute.deploy._config.resolve_config") as resolve:
            result = runner.invoke(cli, ["deploy", *given, "--record", "staged.json"])

        assert result.exit_code == 1
        assert says in result.output, result.output
        resolve.assert_not_called()
