"""Tests for haute.cli._smoke — the ``haute smoke`` command."""

from __future__ import annotations

import json
import shlex
import sys
import tomllib
import types
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest
import yaml

from haute.cli import cli
from tests._project import use_project

if TYPE_CHECKING:
    from click.testing import CliRunner


#: The commit the smoke test's checkout is on, in these tests.
_CHECKED_OUT = "a" * 40


@pytest.fixture(autouse=True)
def _staging_passes(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[object]]:
    """Staging names the artefact ``"7"`` for its checks, and each pass recorded on it is
    kept here: what smoke records is TestSmokeRecordsItsPass's (and the targets' own tests');
    the rest of this module is about scoring."""
    from haute.deploy import _promotion

    seen: dict[str, list[object]] = {"read": [], "recorded": []}

    def under_check(_config: object, _root: object, check: str) -> str:
        seen["read"].append(check)
        return "7"

    def record(_config: object, _root: object, checked: str, check: str) -> bool:
        seen["recorded"].append((checked, check))
        return True

    monkeypatch.setattr(_promotion, "staging_under_check", under_check)
    monkeypatch.setattr(_promotion, "record_staging_pass", record)
    return seen


def _databricks_answers(premium: float = 100.0) -> MagicMock:
    workspace = MagicMock()
    workspace.serving_endpoints.get.return_value = _ready_endpoint_mock()
    workspace.serving_endpoints.query.return_value = MagicMock(predictions=[{"premium": premium}])
    return workspace


class TestSmokeRecordsItsPass:
    """Codex review D2-5 and R1-6: the smoke test records its pass on what staging runs, and
    the impact analysis checks only what carries it, so a deploy landing between the two is
    never checked on the strength of another artefact's smoke test."""

    def test_a_smoke_of_staging_that_passes_records_its_pass(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        _staging_passes: dict[str, list[object]],
    ) -> None:
        _setup_smoke_project(tmp_path, monkeypatch)

        with (
            patch("databricks.sdk.WorkspaceClient", return_value=_databricks_answers()),
            patch("time.sleep"),
        ):
            result = runner.invoke(cli, ["smoke", "--endpoint-suffix", "-staging"])

        assert result.exit_code == 0, result.output
        assert _staging_passes == {"read": ["smoke"], "recorded": [("7", "smoke")]}
        assert "Recorded on staging that its smoke test passed 7" in result.output

    def test_a_smoke_that_fails_records_nothing(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        _staging_passes: dict[str, list[object]],
    ) -> None:
        _setup_smoke_project(tmp_path, monkeypatch)
        failing = _databricks_answers()
        failing.serving_endpoints.query.side_effect = RuntimeError("the endpoint refused")

        with patch("databricks.sdk.WorkspaceClient", return_value=failing), patch("time.sleep"):
            result = runner.invoke(cli, ["smoke", "--endpoint-suffix", "-staging"])

        assert result.exit_code == 1
        assert _staging_passes["recorded"] == []

    def test_a_smoke_of_another_endpoint_than_staging_records_nothing(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        _staging_passes: dict[str, list[object]],
    ) -> None:
        """Codex review R1-5: a smoke of production (no suffix) or of another suffix scores
        another endpoint than the one the production step releases from."""
        _setup_smoke_project(tmp_path, monkeypatch)

        with (
            patch("databricks.sdk.WorkspaceClient", return_value=_databricks_answers()),
            patch("time.sleep"),
        ):
            for given in ([], ["--endpoint-suffix", "-candidate"]):
                result = runner.invoke(cli, ["smoke", *given])
                assert result.exit_code == 0, result.output

        assert _staging_passes == {"read": [], "recorded": []}


def _setup_smoke_project(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    target: str = "databricks",
    staging_url: str = "",
) -> Path:
    """Set up a project with haute.toml and test quotes.

    A Databricks project's endpoint is reached with the serving pair, as CI provides it.
    """
    use_project(tmp_path)
    if target == "databricks":
        monkeypatch.setenv("DATABRICKS_RATING_HOST", "https://rating.example")
        monkeypatch.setenv("DATABRICKS_RATING_TOKEN", "rating-token")
    container_section = (
        '[deploy.container]\nbase_image = "python:3.11.9-slim"\n'
        if target in {"container", "azure-container-apps", "aws-ecs", "gcp-run"}
        else ""
    )
    toml = (
        f'[project]\nname = "t"\npipeline = "main.py"\n'
        f'[deploy]\nmodel_name = "test-model"\nendpoint_name = "test-ep"\n'
        f'target = "{target}"\n'
        f"{container_section}"
        f'[test_quotes]\ndir = "tests/quotes"\n'
        f'[ci]\nprovider = "github"\n'
        f'[ci.staging]\nendpoint_suffix = "-staging"\n'
        f'endpoint_url = "{staging_url}"\n'
    )
    (tmp_path / "haute.toml").write_text(toml)

    # Create test quotes
    quotes_dir = tmp_path / "tests" / "quotes"
    quotes_dir.mkdir(parents=True)
    (quotes_dir / "basic.json").write_text(json.dumps([{"input": {"VehPower": 5, "Area": "A"}}]))
    (quotes_dir / "multi.json").write_text(
        json.dumps(
            [
                {"input": {"VehPower": 5, "Area": "A"}},
                {"input": {"VehPower": 10, "Area": "B"}},
            ]
        )
    )
    return quotes_dir


def _ready_endpoint_mock() -> MagicMock:
    """Create a mock endpoint that appears ready."""
    mock_state = MagicMock()
    mock_state.ready = "EndpointStateReady.READY"
    mock_state.config_update = "EndpointStateConfigUpdate.NOT_UPDATING"
    mock_ep = MagicMock()
    mock_ep.state = mock_state
    return mock_ep


class TestSmokeDatabricks:
    """Databricks smoke tests.

    Mocking strategy:
    - ``WorkspaceClient`` — always mocked (external SDK, needs credentials)
    - ``time.sleep`` — always mocked (avoid real delays in tests)
    - ``_load_env`` — NOT mocked: no ``.env`` file in tmp_path, so it's a no-op
    - ``load_test_quote_file`` — NOT mocked: reads real test-quote JSON
      files created by ``_setup_smoke_project``
    """

    def test_databricks_success(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _setup_smoke_project(tmp_path, monkeypatch)

        mock_ws = MagicMock()
        mock_ws.serving_endpoints.get.return_value = _ready_endpoint_mock()

        mock_response = MagicMock()
        mock_response.predictions = [{"premium": 100.0}]
        mock_ws.serving_endpoints.query.return_value = mock_response

        with patch("databricks.sdk.WorkspaceClient", return_value=mock_ws), patch("time.sleep"):
            result = runner.invoke(cli, ["smoke"])

        assert result.exit_code == 0, result.output
        assert "passed" in result.output.lower()

    def test_databricks_endpoint_not_ready_polls(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Should poll until endpoint is ready."""
        _setup_smoke_project(tmp_path, monkeypatch)

        mock_ws = MagicMock()

        not_ready_state = MagicMock()
        not_ready_state.ready = "PENDING"
        not_ready_state.config_update = None
        not_ready_ep = MagicMock()
        not_ready_ep.state = not_ready_state

        mock_ws.serving_endpoints.get.side_effect = [not_ready_ep, _ready_endpoint_mock()]

        mock_response = MagicMock()
        mock_response.predictions = [{"premium": 100.0}]
        mock_ws.serving_endpoints.query.return_value = mock_response

        with patch("databricks.sdk.WorkspaceClient", return_value=mock_ws), patch("time.sleep"):
            result = runner.invoke(cli, ["smoke"])

        assert result.exit_code == 0, result.output
        # Polling occurred: endpoint.get() called twice (once PENDING, once READY)
        assert mock_ws.serving_endpoints.get.call_count == 2

    def test_databricks_query_failure(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Endpoint query failure should fail smoke test."""
        _setup_smoke_project(tmp_path, monkeypatch)

        mock_ws = MagicMock()
        mock_ws.serving_endpoints.get.return_value = _ready_endpoint_mock()
        mock_ws.serving_endpoints.query.side_effect = RuntimeError("500 Internal Server Error")

        with patch("databricks.sdk.WorkspaceClient", return_value=mock_ws), patch("time.sleep"):
            result = runner.invoke(cli, ["smoke"])

        assert result.exit_code == 1
        assert "failed" in result.output.lower()

    def test_databricks_null_predictions(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Endpoint returns no predictions -> failure."""
        _setup_smoke_project(tmp_path, monkeypatch)

        mock_ws = MagicMock()
        mock_ws.serving_endpoints.get.return_value = _ready_endpoint_mock()

        mock_response = MagicMock()
        mock_response.predictions = None
        mock_ws.serving_endpoints.query.return_value = mock_response

        with patch("databricks.sdk.WorkspaceClient", return_value=mock_ws), patch("time.sleep"):
            result = runner.invoke(cli, ["smoke"])

        assert result.exit_code == 1

    def test_endpoint_suffix_override(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _setup_smoke_project(tmp_path, monkeypatch)

        mock_ws = MagicMock()
        mock_ws.serving_endpoints.get.return_value = _ready_endpoint_mock()

        mock_response = MagicMock()
        mock_response.predictions = [{"premium": 100.0}]
        mock_ws.serving_endpoints.query.return_value = mock_response

        with patch("databricks.sdk.WorkspaceClient", return_value=mock_ws), patch("time.sleep"):
            result = runner.invoke(cli, ["smoke", "--endpoint-suffix", "-canary"])

        assert result.exit_code == 0, result.output
        # Verify the suffix was used in the endpoint name lookup
        call_args = mock_ws.serving_endpoints.get.call_args
        assert "-canary" in str(call_args)


class TestSmokeHttp:
    def test_http_rejects_endpoint_suffix(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _setup_smoke_project(
            tmp_path,
            monkeypatch,
            target="container",
            staging_url="http://localhost:8080/quote",
        )

        with patch("haute.cli._smoke._smoke_http") as smoke_http:
            result = runner.invoke(cli, ["smoke", "--endpoint-suffix", "-canary"])

        assert result.exit_code == 1
        assert "only supported for databricks" in result.output.lower()
        assert "endpoint_url" in result.output
        smoke_http.assert_not_called()

    def test_http_success(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _setup_smoke_project(
            tmp_path, monkeypatch, target="container", staging_url="http://localhost:8080/quote"
        )

        with patch("haute.cli._smoke._smoke_http", return_value=True):
            result = runner.invoke(cli, ["smoke"])

        assert result.exit_code == 0, result.output
        assert "passed" in result.output.lower()

    def test_http_health_failure(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _setup_smoke_project(
            tmp_path, monkeypatch, target="container", staging_url="http://localhost:8080/quote"
        )

        with patch("haute.cli._smoke._smoke_http", return_value=False):
            result = runner.invoke(cli, ["smoke"])

        assert result.exit_code == 1
        assert "failed" in result.output.lower()

    def test_http_no_staging_url_fails(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _setup_smoke_project(tmp_path, monkeypatch, target="container", staging_url="")
        result = runner.invoke(cli, ["smoke"])
        assert result.exit_code == 1
        assert "staging" in result.output.lower()

    def test_a_scaffolded_container_projects_smoke_step_calls_its_address(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """BUG-21: the generated step ran ``haute smoke --endpoint-suffix "-staging"``,
        which the command refuses for a container target, on every run."""
        use_project(tmp_path)
        assert (
            runner.invoke(cli, ["init", "--target", "container", "--ci", "github"]).exit_code == 0
        )
        workflow = tmp_path / ".github" / "workflows" / "deploy-staging.yml"
        steps = yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"]["smoke-test"]["steps"]
        (command,) = [step["run"] for step in steps if "haute smoke" in step.get("run", "")]
        arguments = shlex.split(command)[3:]  # past "uv run haute"

        unset = runner.invoke(cli, arguments)
        assert unset.exit_code == 1
        assert "No staging endpoint URL configured" in unset.output

        toml = tmp_path / "haute.toml"
        text = toml.read_text(encoding="utf-8")
        toml.write_text(text.replace("# endpoint_url = ", "endpoint_url = ", 1), encoding="utf-8")
        address = tomllib.loads(toml.read_text(encoding="utf-8"))["ci"]["staging"]["endpoint_url"]
        with patch("haute.cli._smoke._smoke_http", return_value=True) as smoke_http:
            result = runner.invoke(cli, arguments)

        assert result.exit_code == 0, result.output
        assert smoke_http.call_args.args[0] == address


class TestSmokeDatabricksEdgeCases:
    """Edge cases for Databricks smoke tests."""

    def test_databricks_sdk_import_error(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Missing databricks-sdk should fail with install instructions."""
        _setup_smoke_project(tmp_path, monkeypatch)

        with patch(
            "databricks.sdk.WorkspaceClient",
            side_effect=ImportError("No module named 'databricks.sdk'"),
        ):
            # Need to also make the import inside _smoke_databricks fail
            import builtins

            real_import = builtins.__import__

            def mock_import(name, *args, **kwargs):
                if name == "databricks.sdk":
                    raise ModuleNotFoundError(
                        "No module named 'databricks.sdk'",
                        name="databricks.sdk",
                    )
                return real_import(name, *args, **kwargs)

            monkeypatch.setattr(builtins, "__import__", mock_import)
            result = runner.invoke(cli, ["smoke"])

        assert result.exit_code == 1
        assert "databricks-sdk" in result.output.lower() or "databricks" in result.output.lower()

    def test_old_databricks_sdk_has_upgrade_guidance(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _setup_smoke_project(tmp_path, monkeypatch)

        databricks_module = types.ModuleType("databricks")
        databricks_module.__path__ = []
        sdk_module = types.ModuleType("databricks.sdk")
        sdk_module.__path__ = []
        sdk_module.WorkspaceClient = MagicMock
        errors_module = types.ModuleType("databricks.sdk.errors")
        databricks_module.sdk = sdk_module
        sdk_module.errors = errors_module
        monkeypatch.setitem(sys.modules, "databricks", databricks_module)
        monkeypatch.setitem(sys.modules, "databricks.sdk", sdk_module)
        monkeypatch.setitem(sys.modules, "databricks.sdk.errors", errors_module)

        result = runner.invoke(cli, ["smoke"])

        assert result.exit_code == 1
        assert "upgrade" in result.output.lower()
        assert "not installed" not in result.output.lower()

    def test_databricks_endpoint_timeout(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Endpoint that never becomes ready should timeout."""
        _setup_smoke_project(tmp_path, monkeypatch)

        mock_ws = MagicMock()

        not_ready_state = MagicMock()
        not_ready_state.ready = "PENDING"
        not_ready_state.config_update = "IN_PROGRESS"
        not_ready_ep = MagicMock()
        not_ready_ep.state = not_ready_state

        # Always return not-ready — the function loops max_wait/poll_interval = 60 times
        mock_ws.serving_endpoints.get.return_value = not_ready_ep

        with patch("databricks.sdk.WorkspaceClient", return_value=mock_ws), patch("time.sleep"):
            result = runner.invoke(cli, ["smoke"])

        assert result.exit_code == 1
        assert "not ready" in result.output.lower() or "minutes" in result.output.lower()

    def test_databricks_endpoint_get_error_fails_without_retry(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Only the SDK's NotFound signal is retryable."""
        _setup_smoke_project(tmp_path, monkeypatch)

        mock_ws = MagicMock()

        # A transport/auth-style error must surface immediately.
        mock_ws.serving_endpoints.get.side_effect = [
            RuntimeError("endpoint not found"),
            _ready_endpoint_mock(),
        ]

        mock_response = MagicMock()
        mock_response.predictions = [{"premium": 200.0}]
        mock_ws.serving_endpoints.query.return_value = mock_response

        with patch("databricks.sdk.WorkspaceClient", return_value=mock_ws), patch("time.sleep"):
            result = runner.invoke(cli, ["smoke"])

        assert result.exit_code == 1, result.output
        assert mock_ws.serving_endpoints.get.call_count == 1
        assert "could not check databricks endpoint" in result.output.lower()

    def test_databricks_prices_each_test_quote_as_a_request_of_its_own(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A pipeline reading one quote per request takes each case alone, as deploy does."""
        _setup_smoke_project(tmp_path, monkeypatch)

        mock_ws = MagicMock()
        mock_ws.serving_endpoints.get.return_value = _ready_endpoint_mock()
        mock_response = MagicMock()
        mock_response.predictions = [{"premium": 100.0}]
        mock_ws.serving_endpoints.query.return_value = mock_response

        with patch("databricks.sdk.WorkspaceClient", return_value=mock_ws), patch("time.sleep"):
            result = runner.invoke(cli, ["smoke"])

        assert result.exit_code == 0, result.output
        sent = [call.kwargs["inputs"] for call in mock_ws.serving_endpoints.query.call_args_list]
        assert sent == [
            [{"VehPower": 5, "Area": "A"}],
            [{"VehPower": 5, "Area": "A"}],
            [{"VehPower": 10, "Area": "B"}],
        ]
        assert "multi.json: 2 quote(s) priced, 0 checked against expected outputs" in result.output

    @pytest.mark.parametrize(
        ("predictions", "outcome"),
        [
            ([{"pricing": {"premium": 50.4}, "ok": True}], None),
            (
                [{"pricing": {"premium": 70.0}, "ok": True}],
                "row 0 column 'pricing.premium' outside tolerance: expected=50.0 actual=70.0",
            ),
            (
                [{"pricing": {"premium": 50.0}}, {"pricing": {"premium": 50.0}}],
                "row 0: expected one output row, 2 output row(s).",
            ),
            ([7.5], "row 0: the response is 7.5, not an object of output columns."),
        ],
        ids=["within-tolerance", "outside-tolerance", "two-rows", "not-an-object"],
    )
    def test_databricks_checks_each_quotes_expected_output(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        predictions: list[object],
        outcome: str | None,
    ) -> None:
        """The same comparison as deploy's, walked into a Workbench Output's tables."""
        _setup_smoke_project(tmp_path, monkeypatch)
        quotes_dir = tmp_path / "tests" / "quotes"
        for stale in quotes_dir.glob("*.json"):
            stale.unlink()
        (quotes_dir / "golden.json").write_text(
            json.dumps(
                [
                    {
                        "input": {"policy": {"limit": 5}},
                        "expected": {"pricing": {"premium": 50.0}},
                        "tolerance_pct": 0.01,
                    }
                ]
            )
        )

        mock_ws = MagicMock()
        mock_ws.serving_endpoints.get.return_value = _ready_endpoint_mock()
        mock_response = MagicMock()
        mock_response.predictions = predictions
        mock_ws.serving_endpoints.query.return_value = mock_response

        with patch("databricks.sdk.WorkspaceClient", return_value=mock_ws), patch("time.sleep"):
            result = runner.invoke(cli, ["smoke"])

        if outcome is None:
            assert result.exit_code == 0, result.output
            assert "golden.json: 1 quote(s) priced, 1 checked against expected outputs" in (
                result.output
            )
        else:
            assert result.exit_code == 1
            assert outcome in result.output

    def test_databricks_reports_each_failed_request_and_prices_the_rest(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _setup_smoke_project(tmp_path, monkeypatch)

        mock_ws = MagicMock()
        mock_ws.serving_endpoints.get.return_value = _ready_endpoint_mock()
        priced = MagicMock()
        priced.predictions = [{"premium": 100.0}]
        mock_ws.serving_endpoints.query.side_effect = [priced, RuntimeError("503"), priced]

        with patch("databricks.sdk.WorkspaceClient", return_value=mock_ws), patch("time.sleep"):
            result = runner.invoke(cli, ["smoke"])

        assert result.exit_code == 1
        assert "multi.json: row 0: 503" in result.output
        assert mock_ws.serving_endpoints.query.call_count == 3

    def test_a_file_that_cannot_be_read_fails_the_smoke(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _setup_smoke_project(tmp_path, monkeypatch)
        quotes_dir = tmp_path / "tests" / "quotes"
        (quotes_dir / "broken.json").write_text("[{}]")

        mock_ws = MagicMock()
        mock_ws.serving_endpoints.get.return_value = _ready_endpoint_mock()
        mock_response = MagicMock()
        mock_response.predictions = [{"premium": 100.0}]
        mock_ws.serving_endpoints.query.return_value = mock_response

        with patch("databricks.sdk.WorkspaceClient", return_value=mock_ws), patch("time.sleep"):
            result = runner.invoke(cli, ["smoke"])

        assert result.exit_code == 1
        assert "broken.json: test quote row 0: input must be a JSON object" in result.output


class TestSmokeHttpRequests:
    """The HTTP transport sends each case to ``/quote`` as a request of its own."""

    def test_each_quote_is_its_own_request_and_its_expected_output_is_checked(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _setup_smoke_project(
            tmp_path, monkeypatch, target="container", staging_url="http://localhost:8080"
        )
        quotes_dir = tmp_path / "tests" / "quotes"
        (quotes_dir / "golden.json").write_text(
            json.dumps([{"input": {"VehPower": 7, "Area": "C"}, "expected": {"premium": 9.0}}])
        )
        health = MagicMock()
        health.__enter__.return_value.read.return_value = json.dumps(
            {"status": "ok", "commit": _CHECKED_OUT}
        ).encode()
        sent: list[list[dict[str, object]]] = []

        def score(url: str, records: list[dict[str, object]], batch_size: int) -> list[object]:
            sent.append(records)
            return [{"premium": 9.0}]

        with (
            patch("urllib.request.urlopen", return_value=health),
            patch("haute.deploy._utils.checked_out_commit", return_value=_CHECKED_OUT),
            patch("haute.deploy._impact.score_http_endpoint_batched", side_effect=score),
        ):
            result = runner.invoke(cli, ["smoke"])

        assert result.exit_code == 0, result.output
        assert "The service runs this commit's build (aaaaaaaaaaaa)" in result.output
        assert sent == [
            [{"VehPower": 5, "Area": "A"}],
            [{"VehPower": 7, "Area": "C"}],
            [{"VehPower": 5, "Area": "A"}],
            [{"VehPower": 10, "Area": "B"}],
        ]
        assert "golden.json: 1 quote(s) priced, 1 checked against expected outputs" in (
            result.output
        )


class TestSmokeHoldsTheServiceToTheCommit:
    """The plain Docker target pushes an image and starts nothing. Until IT runs it, the
    staging address is answered by the release before, and a smoke test that priced its
    quotes there passed on the wrong release (asked of Ralph as Q58, built 2026-12-11)."""

    @staticmethod
    def _smoke(
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        health: dict[str, object],
        checked_out: str | None,
    ) -> tuple[object, MagicMock]:
        _setup_smoke_project(
            tmp_path, monkeypatch, target="container", staging_url="http://staging.example:8080"
        )
        answer = MagicMock()
        answer.__enter__.return_value.read.return_value = json.dumps(health).encode()
        with (
            patch("urllib.request.urlopen", return_value=answer),
            patch("haute.deploy._utils.checked_out_commit", return_value=checked_out),
            patch(
                "haute.deploy._impact.score_http_endpoint_batched",
                return_value=[{"premium": 9.0}],
            ) as priced,
        ):
            return runner.invoke(cli, ["smoke"]), priced

    @pytest.mark.parametrize(
        ("health", "said"),
        [
            (
                {"status": "ok", "commit": "b" * 40},
                "runs the build of commit bbbbbbbbbbbb, not aaaaaaaaaaaa, the commit checked out",
            ),
            ({"status": "ok", "commit": None}, "names no commit in /health"),
            ({"status": "ok"}, "names no commit in /health"),
        ],
        ids=["another commit", "built outside a checkout", "built before images named one"],
    )
    def test_a_service_running_another_build_is_refused_before_any_quote(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        health: dict[str, object],
        said: str,
    ) -> None:
        result, priced = self._smoke(runner, tmp_path, monkeypatch, health, _CHECKED_OUT)

        assert result.exit_code == 1, result.output
        assert said in result.output
        # Where, and what to do: the reader is an analyst looking at a red CI job.
        assert "http://staging.example:8080" in result.output
        assert "run this job again" in result.output
        priced.assert_not_called()

    def test_a_short_form_of_the_commit_is_not_the_commit(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        result, priced = self._smoke(
            runner, tmp_path, monkeypatch, {"status": "ok", "commit": "a" * 12}, _CHECKED_OUT
        )

        assert result.exit_code == 1, result.output
        priced.assert_not_called()

    def test_a_checkout_in_which_git_names_no_commit_is_refused(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Skipping the check there would pass on whatever answers."""
        result, priced = self._smoke(
            runner, tmp_path, monkeypatch, {"status": "ok", "commit": "b" * 40}, None
        )

        assert result.exit_code == 1, result.output
        assert "git names no commit here" in result.output
        priced.assert_not_called()

    def test_the_service_of_this_commit_is_priced(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        result, priced = self._smoke(
            runner, tmp_path, monkeypatch, {"status": "ok", "commit": _CHECKED_OUT}, _CHECKED_OUT
        )

        assert result.exit_code == 0, result.output
        assert priced.call_count == 3  # one request per test quote


class TestSmokePlannedTarget:
    def test_a_planned_target_is_refused_naming_its_key(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        use_project(tmp_path)
        (tmp_path / "haute.toml").write_text(
            '[project]\nname = "t"\npipeline = "main.py"\n'
            '[deploy]\nmodel_name = "m"\nendpoint_name = "e"\ntarget = "sagemaker"\n'
            '[test_quotes]\ndir = "tests/quotes"\n',
        )
        quotes_dir = tmp_path / "tests" / "quotes"
        quotes_dir.mkdir(parents=True)
        (quotes_dir / "test.json").write_text(json.dumps([{"input": {"x": 1}}]))

        result = runner.invoke(cli, ["smoke"])
        assert result.exit_code == 1
        assert (
            "Error: [deploy] target 'sagemaker' is planned but not yet implemented."
            in result.output
        )


class TestSmokeReachesTheEndpointWithTheServingPair:
    """Smoke reaches the endpoint as deploy does, with the serving pair.

    BUG-22: smoke built ``WorkspaceClient()`` from the SDK's default credentials, which
    the generated workflows do not set, so it failed in CI before scoring a quote.
    """

    def test_the_client_is_built_from_the_serving_pair(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _setup_smoke_project(tmp_path, monkeypatch)
        monkeypatch.delenv("DATABRICKS_HOST", raising=False)
        monkeypatch.delenv("DATABRICKS_TOKEN", raising=False)
        mock_ws = MagicMock()
        mock_ws.serving_endpoints.get.return_value = _ready_endpoint_mock()
        mock_ws.serving_endpoints.query.return_value = MagicMock(predictions=[{"premium": 1.0}])

        with (
            patch("databricks.sdk.WorkspaceClient", return_value=mock_ws) as client,
            patch("time.sleep"),
        ):
            result = runner.invoke(cli, ["smoke", "--endpoint-suffix", "-staging"])

        assert result.exit_code == 0, result.output
        client.assert_called_once_with(
            host="https://rating.example", token="rating-token", auth_type="pat", profile=""
        )
        mock_ws.serving_endpoints.get.assert_called_with("test-ep-staging")

    def test_a_missing_serving_pair_is_named_before_any_request(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _setup_smoke_project(tmp_path, monkeypatch)
        monkeypatch.delenv("DATABRICKS_RATING_HOST")
        monkeypatch.delenv("DATABRICKS_RATING_TOKEN")

        with patch("databricks.sdk.WorkspaceClient") as client, patch("time.sleep"):
            result = runner.invoke(cli, ["smoke"])

        assert result.exit_code == 1
        assert "DATABRICKS_RATING_HOST and DATABRICKS_RATING_TOKEN are not set" in result.output
        client.assert_not_called()

    def test_a_failed_update_fails_at_once_with_its_build_log(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _setup_smoke_project(tmp_path, monkeypatch)
        failed = MagicMock()
        failed.state.ready = "EndpointStateReady.READY"
        failed.state.config_update = "EndpointStateConfigUpdate.UPDATE_FAILED"
        entity = MagicMock(entity_version="4")
        entity.name = "test-ep-4"
        entity.state.deployment = "DEPLOYMENT_FAILED"
        entity.state.deployment_state_message = "Container build failed"
        failed.pending_config.served_entities = [entity]
        mock_ws = MagicMock()
        mock_ws.serving_endpoints.get.return_value = failed
        mock_ws.serving_endpoints.build_logs.return_value = MagicMock(
            logs="ERROR: Could not find a version that satisfies haute==9.9"
        )

        with patch("databricks.sdk.WorkspaceClient", return_value=mock_ws), patch("time.sleep"):
            result = runner.invoke(cli, ["smoke"])

        assert result.exit_code == 1
        assert "its update is UPDATE_FAILED" in result.output
        assert "satisfies haute==9.9" in result.output
        assert mock_ws.serving_endpoints.get.call_count == 1
        mock_ws.serving_endpoints.query.assert_not_called()

    def test_a_missing_endpoint_fails_at_once(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from databricks.sdk.errors import NotFound

        _setup_smoke_project(tmp_path, monkeypatch)
        mock_ws = MagicMock()
        mock_ws.serving_endpoints.get.side_effect = NotFound("no such endpoint")

        with patch("databricks.sdk.WorkspaceClient", return_value=mock_ws), patch("time.sleep"):
            result = runner.invoke(cli, ["smoke"])

        assert result.exit_code == 1
        assert "Endpoint 'test-ep' does not exist" in result.output
        assert mock_ws.serving_endpoints.get.call_count == 1


# ── With the run's release record ────────────────────────────────────────────

_REVISION_ADDRESS = "https://test-model-staging--r1.example.azurecontainerapps.io"


def _staged_record(path: Path, step: str = "staged") -> None:
    """The run's record of an image on the staging app, at *step*."""
    from haute.deploy._release_record import AppImage, passed, staged, write_record

    record = staged(
        target="azure-container-apps",
        model="test-model",
        commit=_CHECKED_OUT,
        artefact=AppImage(
            app="test-model-staging",
            image="registry.example/test-model@sha256:" + "b" * 64,
            version="aaaaaaa",
            revision="test-model-staging--r1",
        ),
        environ={},
    )
    if step in ("smoked", "checked"):
        record = passed(record, "smoked", environ={})
    if step == "checked":
        record = passed(record, "checked", environ={})
    write_record(path, record)


class TestSmokeTakesTheRunsRecord:
    """specs/deploy, Production releases what the approved run checked: with the staging
    deploy's record the smoke test prices the artefact it names, where it alone answers, and
    writes its own record only once every quote passed and staging still serves it."""

    @staticmethod
    def _smoke(
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        *,
        record_step: str = "staged",
        staging_changes_at: int | None = None,
        answer: object = None,
    ) -> tuple[object, dict[str, list[object]]]:
        from haute.deploy import _promotion
        from haute.errors import DeployError

        _setup_smoke_project(tmp_path, monkeypatch, target="azure-container-apps")
        _staged_record(tmp_path / "staged.json", record_step)
        seen: dict[str, list[object]] = {"held": [], "sent": []}

        def hold(_config: object, record: object) -> None:
            seen["held"].append(record)
            if len(seen["held"]) == staging_changes_at:
                raise DeployError("staging (test-model-staging) no longer runs the revision")

        monkeypatch.setattr(_promotion, "hold_staging", hold)
        monkeypatch.setattr(_promotion, "check_address", lambda _c, _r: _REVISION_ADDRESS)
        health = MagicMock()
        health.__enter__.return_value.read.return_value = json.dumps(
            {"status": "ok", "commit": _CHECKED_OUT}
        ).encode()

        def score(url: str, records: list[dict[str, object]], batch_size: int) -> list[object]:
            seen["sent"].append(url)
            if isinstance(answer, Exception):
                raise answer
            return [{"premium": 9.0}]

        with (
            patch("urllib.request.urlopen", return_value=health) as opened,
            patch("haute.deploy._utils.checked_out_commit", return_value=_CHECKED_OUT),
            patch("haute.deploy._impact.score_http_endpoint_batched", side_effect=score),
        ):
            result = runner.invoke(
                cli,
                [
                    "smoke",
                    "--staged",
                    str(tmp_path / "staged.json"),
                    "--record",
                    str(tmp_path / "smoked.json"),
                ],
            )
            seen["health"] = [call.args[0].full_url for call in opened.call_args_list]
        return result, seen

    def test_it_prices_the_recorded_revision_and_writes_its_own_record(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from haute.deploy._release_record import read_record

        result, seen = self._smoke(runner, tmp_path, monkeypatch)

        assert result.exit_code == 0, result.output
        # The revision's own address, never the app's, which may still route to the last one.
        assert seen["health"] == [f"{_REVISION_ADDRESS}/health"]
        assert set(seen["sent"]) == {_REVISION_ADDRESS}
        # Staging held to the record before the quotes and again after them.
        assert len(seen["held"]) == 2
        smoked = read_record(tmp_path / "smoked.json", written_by="smoked")
        assert smoked.staging.revision == "test-model-staging--r1"  # type: ignore[union-attr]

    def test_a_record_of_another_step_is_refused_and_nothing_sent(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        result, seen = self._smoke(runner, tmp_path, monkeypatch, record_step="smoked")

        assert result.exit_code == 1
        assert "is the smoke test's record: the smoke test takes the staging deploy's" in (
            result.output
        )
        assert seen == {"held": [], "sent": [], "health": []}
        assert not (tmp_path / "smoked.json").exists()

    def test_staging_changed_before_the_quotes_sends_none(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        result, seen = self._smoke(runner, tmp_path, monkeypatch, staging_changes_at=1)

        assert result.exit_code == 1
        assert "no longer runs the revision" in result.output
        assert seen["sent"] == [] and seen["health"] == []
        assert not (tmp_path / "smoked.json").exists()

    def test_staging_changed_while_the_quotes_were_priced_writes_no_record(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        result, seen = self._smoke(runner, tmp_path, monkeypatch, staging_changes_at=2)

        assert result.exit_code == 1
        assert "staging changed while the smoke test ran" in result.output
        assert seen["sent"]
        assert not (tmp_path / "smoked.json").exists()

    def test_a_failing_quote_writes_no_record(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        result, seen = self._smoke(
            runner, tmp_path, monkeypatch, answer=RuntimeError("the revision refused")
        )

        assert result.exit_code == 1
        assert len(seen["held"]) == 1
        assert not (tmp_path / "smoked.json").exists()

    @pytest.mark.parametrize(
        "given",
        [["--record", "smoked.json"], ["--staged", "staged.json", "--endpoint-suffix", "-staging"]],
    )
    def test_a_record_without_its_staged_or_beside_a_suffix_is_a_usage_error(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, given: list[str]
    ) -> None:
        _setup_smoke_project(tmp_path, monkeypatch, target="azure-container-apps")

        result = runner.invoke(cli, ["smoke", *given])

        assert result.exit_code == 2, result.output
