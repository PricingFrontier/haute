"""Tests for haute.cli._impact — the ``haute impact`` command."""

from __future__ import annotations

import builtins
import contextlib
import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

import polars as pl
import pytest

from haute.cli import cli
from haute.cli._impact import _impact_databricks
from tests._project import use_project

if TYPE_CHECKING:
    from click.testing import CliRunner


#: Why a first deployment's production is not compared, as the transport says it.
_NO_PRODUCTION = "the workspace has no production endpoint 'test-ep'."


@pytest.fixture(autouse=True)
def _staging_checked_elsewhere(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What impact records on staging is its own tests' (below, and the targets' own:
    test_deploy_databricks_promotion.py, test_deploy_azure_container_apps.py); the rest of
    this module is about the comparison, so staging names nothing to record a pass on."""
    from haute.deploy import _promotion

    recorded: list[tuple[str, str]] = []
    monkeypatch.setattr(_promotion, "staging_under_check", lambda _config, _root, _check: None)
    monkeypatch.setattr(
        _promotion,
        "record_staging_pass",
        lambda _config, _root, checked, check: recorded.append((checked, check)) or True,
    )
    return recorded


class TestImpactRecordsStagingsPass:
    """Codex codebase audit A10-1: production takes only what staging's checks passed, and
    impact, the last of them, records the pass on what staging ran as it began."""

    def _comparing(self) -> Any:
        return (
            patch("haute.cli._impact._impact_databricks", return_value=([], [], _NO_PRODUCTION)),
            patch("haute.deploy._impact.format_terminal", return_value="Report"),
            patch("haute.deploy._impact.format_markdown", return_value="# Report"),
        )

    def test_a_pass_is_recorded_once_the_report_is_written(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        _staging_checked_elsewhere: list[tuple[str, str]],
    ) -> None:
        from haute.deploy import _promotion

        _setup_impact_project(tmp_path, monkeypatch)
        monkeypatch.setattr(_promotion, "staging_under_check", lambda _config, _root, _check: "7")
        compare, terminal, markdown = self._comparing()

        with compare, terminal, markdown:
            result = runner.invoke(cli, ["impact"])

        assert result.exit_code == 0, result.output
        assert _staging_checked_elsewhere == [("7", "impact")]
        assert result.output.index("Report written") < result.output.index(
            "Recorded on staging that its checks passed 7"
        )

    def test_staging_changed_while_it_was_checked_fails_and_records_nothing(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from haute.deploy import _promotion

        _setup_impact_project(tmp_path, monkeypatch)
        monkeypatch.setattr(_promotion, "staging_under_check", lambda _config, _root, _check: "7")
        monkeypatch.setattr(_promotion, "record_staging_pass", lambda *_: False)
        compare, terminal, markdown = self._comparing()

        with compare, terminal, markdown:
            result = runner.invoke(cli, ["impact"])

        assert result.exit_code == 1
        assert "staging no longer runs 7" in result.output

    def test_a_comparison_that_fails_records_no_pass(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        _staging_checked_elsewhere: list[tuple[str, str]],
    ) -> None:
        from haute.deploy import _promotion
        from haute.deploy._impact import ImpactEndpointError

        _setup_impact_project(tmp_path, monkeypatch)
        monkeypatch.setattr(_promotion, "staging_under_check", lambda _config, _root, _check: "7")

        with patch(
            "haute.cli._impact._impact_databricks",
            side_effect=ImpactEndpointError("https://staging/invocations", "no answer"),
        ):
            result = runner.invoke(cli, ["impact"])

        assert result.exit_code == 1
        assert _staging_checked_elsewhere == []

    def test_another_endpoint_than_staging_records_nothing(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        _staging_checked_elsewhere: list[tuple[str, str]],
    ) -> None:
        """Codex review R1-5: ``--endpoint-suffix`` naming another endpoint than staging
        scores that one, so no pass is recorded on what staging runs, which it never
        scored."""
        from haute.deploy import _promotion

        _setup_impact_project(tmp_path, monkeypatch)
        read: list[str] = []
        monkeypatch.setattr(
            _promotion, "staging_under_check", lambda _c, _r, check: read.append(check) or "8"
        )
        compare, terminal, markdown = self._comparing()

        with compare, terminal, markdown:
            result = runner.invoke(cli, ["impact", "--endpoint-suffix", "-candidate"])

        assert result.exit_code == 0, result.output
        assert (read, _staging_checked_elsewhere) == ([], [])
        assert "Recorded on staging" not in result.output


def _setup_impact_project(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    target: str = "databricks",
    impact_dataset: str = "data/impact.parquet",
    staging_url: str = "",
    prod_url: str = "",
) -> None:
    """Set up a tmp project with haute.toml and impact dataset."""
    use_project(tmp_path)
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
        f'[safety]\nimpact_dataset = "{impact_dataset}"\n'
        f'[ci]\nprovider = "github"\n'
        f'[ci.staging]\nendpoint_suffix = "-staging"\n'
        f'endpoint_url = "{staging_url}"\n'
        f'[ci.production]\nendpoint_url = "{prod_url}"\n'
    )
    (tmp_path / "haute.toml").write_text(toml)
    (tmp_path / ".git").mkdir()

    # Write impact dataset
    data_dir = tmp_path / "data"
    data_dir.mkdir(exist_ok=True)
    df = pl.DataFrame(
        {
            "VehPower": [5, 6, 7],
            "Area": ["A", "B", "C"],
            "premium": [100.0, 200.0, 300.0],
        }
    )
    df.write_parquet(data_dir / "impact.parquet")


class TestImpact:
    def test_no_toml_fails(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        use_project(tmp_path)
        result = runner.invoke(cli, ["impact"])
        assert result.exit_code == 1
        assert "haute.toml" in result.output.lower()

    def test_no_impact_dataset_and_no_test_quotes_fails(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        use_project(tmp_path)
        (tmp_path / "haute.toml").write_text(
            '[project]\nname = "t"\npipeline = "main.py"\n'
            '[deploy]\nmodel_name = "m"\n'
            '[safety]\nimpact_dataset = ""\n',
        )
        (tmp_path / ".git").mkdir()
        result = runner.invoke(cli, ["impact"])
        assert result.exit_code == 1
        assert "impact_dataset" in result.output.lower()

    def test_impact_dataset_file_not_found(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        use_project(tmp_path)
        (tmp_path / "haute.toml").write_text(
            '[project]\nname = "t"\npipeline = "main.py"\n'
            '[deploy]\nmodel_name = "m"\n'
            '[safety]\nimpact_dataset = "missing.parquet"\n',
        )
        (tmp_path / ".git").mkdir()
        result = runner.invoke(cli, ["impact"])
        assert result.exit_code == 1
        assert "not found" in result.output.lower()

    def test_databricks_first_deploy(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """First deploy: prod endpoint not found → first_deploy report."""
        _setup_impact_project(tmp_path, monkeypatch)

        staging_preds = [{"premium": 100.0}, {"premium": 200.0}, {"premium": 300.0}]

        with (
            patch("haute.cli._impact._impact_databricks") as mock_db,
            patch("haute.deploy._impact.build_report"),
            patch("haute.deploy._impact.format_terminal", return_value="Report"),
            patch("haute.deploy._impact.format_markdown", return_value="# Report"),
        ):
            mock_db.return_value = (staging_preds, [], _NO_PRODUCTION)
            result = runner.invoke(cli, ["impact"])

        assert result.exit_code == 0, result.output
        assert (tmp_path / "impact_report.md").exists()

    def test_databricks_comparison(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Normal deploy: both endpoints reachable → comparison report."""
        _setup_impact_project(tmp_path, monkeypatch)

        staging_preds = [{"premium": 110.0}, {"premium": 210.0}, {"premium": 310.0}]
        prod_preds = [{"premium": 100.0}, {"premium": 200.0}, {"premium": 300.0}]

        with (
            patch("haute.cli._impact._impact_databricks") as mock_db,
            patch("haute.deploy._impact.build_report") as mock_report,
            patch("haute.deploy._impact.format_terminal", return_value="Report"),
            patch("haute.deploy._impact.format_markdown", return_value="# Report"),
        ):
            mock_db.return_value = (staging_preds, prod_preds, None)
            mock_report.return_value = MagicMock()
            result = runner.invoke(cli, ["impact"])

        assert result.exit_code == 0, result.output
        mock_report.assert_called_once()

    def test_container_target_no_staging_url_fails(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _setup_impact_project(tmp_path, monkeypatch, target="container", staging_url="")
        result = runner.invoke(cli, ["impact"])
        assert result.exit_code == 1
        assert "staging" in result.output.lower() and "url" in result.output.lower()

    @pytest.mark.parametrize(
        "failure",
        [
            "endpoint",
            "alignment",
        ],
    )
    def test_an_endpoint_or_alignment_failure_exits_naming_it(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        failure: str,
    ) -> None:
        """DEP-R11: a production that does not answer, or answers short, fails the step."""
        from haute.deploy._impact import ImpactAlignmentError, ImpactEndpointError

        _setup_impact_project(
            tmp_path, monkeypatch, target="container", staging_url="http://stg", prod_url="http://p"
        )
        error = (
            ImpactEndpointError("http://p/quote", "HTTP 404: not found", status=404)
            if failure == "endpoint"
            else ImpactAlignmentError("Batch 1 of 1 sent 2 quotes but the endpoint answered 1")
        )
        with patch("haute.cli._impact._impact_http", side_effect=error):
            result = runner.invoke(cli, ["impact"])

        assert result.exit_code == 1
        assert f"Error: {error}" in result.output
        assert not (tmp_path / "impact_report.md").exists()

    def test_container_target_success(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _setup_impact_project(
            tmp_path,
            monkeypatch,
            target="container",
            staging_url="http://staging:8080/quote",
            prod_url="http://prod:8080/quote",
        )

        staging_preds = [{"premium": 110.0}]
        prod_preds = [{"premium": 100.0}]

        with (
            patch("haute.cli._impact._impact_http") as mock_http,
            patch("haute.deploy._impact.build_report") as mock_report,
            patch("haute.deploy._impact.format_terminal", return_value="Report"),
            patch("haute.deploy._impact.format_markdown", return_value="# Report"),
        ):
            mock_http.return_value = (staging_preds, prod_preds, None)
            mock_report.return_value = MagicMock()
            result = runner.invoke(cli, ["impact"])

        assert result.exit_code == 0, result.output

    def test_container_target_rejects_endpoint_suffix(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _setup_impact_project(
            tmp_path,
            monkeypatch,
            target="container",
        )

        with patch("haute.cli._impact._impact_http") as impact_http:
            result = runner.invoke(cli, ["impact", "--endpoint-suffix", "-canary"])

        assert result.exit_code == 1
        assert "only supported for databricks" in result.output.lower()
        assert "endpoint_url" in result.output
        impact_http.assert_not_called()

    def test_github_step_summary(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Should write to GITHUB_STEP_SUMMARY when env var is set."""
        _setup_impact_project(tmp_path, monkeypatch)
        summary_file = tmp_path / "summary.md"
        monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary_file))

        with (
            patch("haute.cli._impact._impact_databricks") as mock_db,
            patch("haute.deploy._impact.format_terminal", return_value="Report"),
            patch("haute.deploy._impact.format_markdown", return_value="# Markdown Report"),
        ):
            mock_db.return_value = ([], [], _NO_PRODUCTION)
            result = runner.invoke(cli, ["impact"])

        assert result.exit_code == 0, result.output
        assert summary_file.exists()
        assert "# Markdown Report" in summary_file.read_text()

    def test_sample_option(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """--sample should downsample the dataset."""
        _setup_impact_project(tmp_path, monkeypatch)

        with (
            patch("haute.cli._impact._impact_databricks") as mock_db,
            patch("haute.deploy._impact.format_terminal", return_value="Report"),
            patch("haute.deploy._impact.format_markdown", return_value="# Report"),
        ):
            mock_db.return_value = ([], [], _NO_PRODUCTION)
            result = runner.invoke(cli, ["impact", "--sample", "2"])

        assert result.exit_code == 0, result.output
        # Verify records were limited
        records_arg = mock_db.call_args[0][2]  # 3rd positional arg = records
        assert len(records_arg) == 2


class TestImpactDatabricks:
    def test_prod_endpoint_not_found(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The workspace's own NotFound for the endpoint skips the comparison, saying why."""
        from haute.cli._impact import _impact_databricks

        monkeypatch.setenv("DATABRICKS_RATING_HOST", "https://rating.example")
        monkeypatch.setenv("DATABRICKS_RATING_TOKEN", "rating-token")

        mock_ws = MagicMock()
        mock_ws.serving_endpoints.get.side_effect = type("NotFound", (Exception,), {})("not found")

        with (
            patch("databricks.sdk.WorkspaceClient", return_value=mock_ws),
            patch("haute.deploy._config._load_env"),
            patch("haute.deploy._impact.score_endpoint_batched", return_value=[{"p": 1.0}]),
        ):
            staging, prod, first_deploy = _impact_databricks("stg", "prod", [{"x": 1}], 100)

        assert first_deploy == "the workspace has no production endpoint 'prod'."
        assert prod == []
        assert len(staging) == 1


class TestImpactWithoutAPortfolioSample:
    """BUG-23: a new project's ``impact_dataset`` named a file under the gitignored
    ``data/``, so CI's impact step stopped with "Impact dataset not found". Without a
    sample, impact compares the test quotes, the requests smoke sends."""

    def _project(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, quotes: list) -> None:
        _setup_impact_project(tmp_path, monkeypatch, impact_dataset="")
        toml = tmp_path / "haute.toml"
        toml.write_text(toml.read_text() + '[test_quotes]\ndir = "tests/quotes"\n')
        quotes_dir = tmp_path / "tests" / "quotes"
        quotes_dir.mkdir(parents=True)
        if quotes:
            (quotes_dir / "cases.json").write_text(json.dumps(quotes))

    def test_the_test_quotes_are_compared(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._project(
            tmp_path,
            monkeypatch,
            [
                {"input": {"VehPower": 5, "Area": "A", "drivers": [{"age": 30}]}},
                {"_description": "a second quote", "input": {"VehPower": 9, "Area": "B"}},
            ],
        )

        with (
            patch("haute.cli._impact._impact_databricks") as mock_db,
            patch("haute.deploy._impact.format_terminal", return_value="Report"),
        ):
            mock_db.return_value = ([{"premium": 1.0}, {"premium": 2.0}], [], _NO_PRODUCTION)
            result = runner.invoke(cli, ["impact"])

        assert result.exit_code == 0, result.output
        records = mock_db.call_args[0][2]
        assert records == [
            {"VehPower": 5, "Area": "A", "drivers": [{"age": 30}]},
            {"VehPower": 9, "Area": "B"},
        ]
        assert "comparing the test quotes" in result.output
        assert "Dataset: test quotes (tests/quotes) (2 rows)" in result.output
        assert "test quotes (tests/quotes)" in (tmp_path / "impact_report.md").read_text()

    def test_a_comparison_is_given_every_scalar_field_of_the_quotes(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        quote = {"Area": "A", "n": 1, "excess": 250.5, "renewal": True, "drivers": [{"age": 30}]}
        self._project(tmp_path, monkeypatch, [{"input": quote}] * 3)

        with (
            patch("haute.cli._impact._impact_databricks") as mock_db,
            patch("haute.deploy._impact.build_report") as report,
            patch("haute.deploy._impact.format_terminal", return_value="Report"),
            patch("haute.deploy._impact.format_markdown", return_value="# Report"),
        ):
            mock_db.return_value = ([{"p": 1.0}] * 3, [{"p": 1.0}] * 3, None)
            result = runner.invoke(cli, ["impact"])

        assert result.exit_code == 0, result.output
        input_df = report.call_args.kwargs["input_df"]
        assert input_df.to_dicts() == [{"Area": "A", "n": 1, "excess": 250.5, "renewal": True}] * 3

    def test_no_test_quotes_to_compare_fails(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._project(tmp_path, monkeypatch, [])

        with patch("haute.cli._impact._impact_databricks") as mock_db:
            result = runner.invoke(cli, ["impact"])

        assert result.exit_code == 1
        assert "has no test quotes to compare instead" in result.output
        mock_db.assert_not_called()


class TestImpactSendsTestQuotesAsSmokeDoes:
    """An endpoint a Workbench Input answers takes exactly one quote per request, so the
    test quotes impact compares go one per request, as smoke sends them, through the real
    transport; and a response's one-row tables are compared field by field."""

    def test_each_test_quote_is_a_request_of_its_own(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        TestImpactWithoutAPortfolioSample()._project(
            tmp_path,
            monkeypatch,
            [{"input": {"Area": area}} for area in ("A", "B", "C")],
        )
        premiums = {"A": 100.0, "B": 200.0, "C": 300.0}

        def query(*, name: str, inputs: list[dict]) -> MagicMock:
            # As a Workbench endpoint answers: one quote, or a refusal.
            if len(inputs) != 1:
                raise RuntimeError("WorkbenchInputError: one quote per request")
            [record] = inputs
            uplift = 1.1 if name == "test-ep-staging" else 1.0
            return MagicMock(
                predictions=[{"pricing": {"premium": premiums[record["Area"]] * uplift}}]
            )

        ws = MagicMock()
        ws.serving_endpoints.query.side_effect = query
        with (
            patch("haute.deploy._databricks_serving.serving_workspace_client", return_value=ws),
            patch("haute.deploy._config._load_env"),
        ):
            result = runner.invoke(cli, ["impact", "--endpoint-suffix", "-staging"])

        assert result.exit_code == 0, result.output
        assert ws.serving_endpoints.query.call_count == 6  # three quotes, two endpoints
        report = (tmp_path / "impact_report.md").read_text()
        assert "pricing.premium" in report
        assert "+10.0%" in report


def test_a_one_row_tables_numbers_are_compared() -> None:
    from haute.deploy._impact import build_report

    report = build_report(
        staging_preds=[{"pricing": {"premium": 200.0, "band": "A"}, "id": "q1"}],
        prod_preds=[{"pricing": {"premium": 100.0, "band": "A"}, "id": "q1"}],
        input_df=pl.DataFrame([{}]),
        pipeline_name="p",
        staging_endpoint="s",
        prod_endpoint="p",
        dataset_path="test quotes (tests/quotes)",
        total_rows=1,
    )

    [stats] = report.column_stats
    assert stats.name == "pricing.premium"
    assert stats.mean_change_pct == pytest.approx(100.0)


def test_a_field_first_answered_late_is_never_silently_dropped() -> None:
    """Haute leaves a null output field out of a response, so a field may first appear
    after the hundredth answer. It is read, not dropped by a schema sampled from the
    first answers, and the answers that leave it empty are refused by name."""
    from haute.deploy._impact import build_report

    def answers(premium: float) -> list[dict]:
        early = [{"pricing": {"base": 1.0}} for _ in range(100)]
        return [*early, {"pricing": {"base": 1.0, "premium": premium}}]

    with pytest.raises(ValueError, match=r"leave output 'pricing.premium' empty on 100 rows"):
        build_report(
            staging_preds=answers(200.0),
            prod_preds=answers(100.0),
            input_df=pl.DataFrame([{}] * 101),
            pipeline_name="p",
            staging_endpoint="s",
            prod_endpoint="p",
            dataset_path="test quotes (tests/quotes)",
            total_rows=101,
        )


class TestImpactDatasetStaysInTheProject:
    """``[safety] impact_dataset`` is read only from inside the project root."""

    @pytest.mark.parametrize("outside", ["relative", "absolute"])
    def test_a_dataset_outside_the_project_is_refused_before_reading(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        outside: str,
    ) -> None:
        project = tmp_path / "project"
        project.mkdir()
        elsewhere = tmp_path / "elsewhere.parquet"
        pl.DataFrame({"Area": ["A"]}).write_parquet(elsewhere)
        named = "../elsewhere.parquet" if outside == "relative" else elsewhere.as_posix()
        _setup_impact_project(project, monkeypatch, impact_dataset=named)

        with (
            patch("polars.read_parquet") as read_parquet,
            patch("haute.cli._impact._impact_databricks") as mock_db,
        ):
            result = runner.invoke(cli, ["impact"])

        assert result.exit_code == 1, result.output
        assert f"[safety] impact_dataset {named!r} is not a file in the project" in result.output
        read_parquet.assert_not_called()
        mock_db.assert_not_called()


@pytest.mark.sandbox_strict
class TestImpactDatabricksImportError:
    def test_missing_sdk_exits(self) -> None:
        """When ``databricks.sdk`` cannot be imported the helper should echo
        an install hint and raise SystemExit(1)."""
        real_import = builtins.__import__

        def fake_import(name: str, *args: object, **kwargs: object) -> object:
            if name == "databricks.sdk" or name.startswith("databricks.sdk"):
                raise ImportError("no databricks")
            return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

        with (
            patch("haute.deploy._config._load_env"),
            patch("haute.deploy._impact.score_endpoint_batched", return_value=[]),
            patch("builtins.__import__", side_effect=fake_import),
            pytest.raises(SystemExit) as excinfo,
        ):
            _impact_databricks("stg", "prod", [{"x": 1}], 100)

        assert excinfo.value.code == 1


@pytest.mark.sandbox_strict
class TestImpactDatabricksProdScoring:
    def test_prod_exists_scores_production(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """When the prod endpoint exists, production should also be scored and
        returned (the prod-scoring branch)."""
        monkeypatch.setenv("DATABRICKS_RATING_HOST", "https://rating.example")
        monkeypatch.setenv("DATABRICKS_RATING_TOKEN", "rating-token")
        mock_ws = MagicMock()
        # serving_endpoints.get succeeds → prod_exists stays True.
        mock_ws.serving_endpoints.get.return_value = MagicMock()

        staging_preds = [{"p": 1.0}]
        prod_preds = [{"p": 0.9}]

        with (
            patch("databricks.sdk.WorkspaceClient", return_value=mock_ws),
            patch("haute.deploy._config._load_env"),
            patch(
                "haute.deploy._impact.score_endpoint_batched",
                side_effect=[staging_preds, prod_preds],
            ) as mock_score,
        ):
            staging, prod, first_deploy = _impact_databricks("stg", "prod", [{"x": 1}], 100)

        assert first_deploy is None
        assert staging == staging_preds
        assert prod == prod_preds
        # Both staging and production were scored.
        assert mock_score.call_count == 2


class TestImpactAgainstStandInEndpoints:
    """``haute impact`` against two live stand-in endpoints, nothing of its own patched
    but the release record (DPL-06, DPL-07)."""

    @staticmethod
    def _serve(
        answer: Callable[[dict[str, Any]], dict[str, Any]], received: list[Any]
    ) -> Iterator[str]:
        import http.server
        import threading

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # the handler's own name
                quotes = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                received.extend(quotes)
                body = json.dumps(
                    {
                        "rows": [answer(quote) for quote in quotes],
                        "row_count": len(quotes),
                        "returned_rows": len(quotes),
                        "truncated": False,
                        "limit": 1000,
                    }
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args: Any) -> None:
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}"
        finally:
            server.shutdown()
            server.server_close()

    def _run(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        staging: Callable[[dict[str, Any]], dict[str, Any]],
        dataset: pl.DataFrame,
        received: list[Any],
    ) -> Any:
        def production(quote: dict[str, Any]) -> dict[str, Any]:
            return {"premium": 100.0 + quote["VehPower"], "tax": 12.0}

        staged = contextlib.contextmanager(self._serve)(staging, received)
        produced = contextlib.contextmanager(self._serve)(production, [])
        with staged as staging_url, produced as prod_url:
            _setup_impact_project(
                tmp_path,
                monkeypatch,
                target="container",
                staging_url=staging_url,
                prod_url=prod_url,
            )
            dataset.write_parquet(tmp_path / "data" / "impact.parquet")
            with patch("haute.cli._impact._production_released", return_value=True):
                return runner.invoke(cli, ["impact"])

    @pytest.mark.parametrize(
        "staging",
        [
            lambda quote: {"premium": None, "tax": 12.0},
            lambda quote: {"tax": 12.0},
        ],
        ids=["null-premium", "no-premium"],
    )
    def test_a_premium_staging_no_longer_answers_fails_naming_it(
        self,
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        staging: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> None:
        dataset = pl.DataFrame({"VehPower": [5, 6, 7], "Area": ["A", "B", "C"]})

        result = self._run(runner, tmp_path, monkeypatch, staging, dataset, [])

        assert result.exit_code == 1, result.output
        assert "'premium'" in result.output
        assert "Traceback" not in result.output
        assert not (tmp_path / "impact_report.md").exists()

    def test_a_nested_nan_in_the_dataset_is_refused_naming_its_column(self) -> None:
        from haute.deploy._impact import dataset_records

        dataset = pl.DataFrame(
            {"VehPower": [5, 6], "cover": [{"limit": 1.0}, {"limit": float("nan")}]}
        )

        with pytest.raises(ValueError, match=r"column 'cover\.limit' is nan on row 1"):
            dataset_records(dataset)

    def test_a_date_column_is_sent_as_its_iso_text(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import datetime as dt

        dataset = pl.DataFrame({"VehPower": [5], "Area": ["A"], "start": [dt.date(2026, 11, 1)]})
        received: list[Any] = []

        def staging(quote: dict[str, Any]) -> dict[str, Any]:
            return {"premium": 110.0 + quote["VehPower"], "tax": 12.0}

        result = self._run(runner, tmp_path, monkeypatch, staging, dataset, received)

        assert result.exit_code == 0, result.output
        assert received == [{"VehPower": 5, "Area": "A", "start": "2026-11-01"}]
        assert (tmp_path / "impact_report.md").exists()


class TestProductionReleased:
    """Whether origin holds a ``deploy/`` release tag, read from a real origin."""

    @staticmethod
    def _project(tmp_path: Path) -> Path:
        from tests._git_helpers import git_run, init_repo

        project = tmp_path / "project"
        project.mkdir()
        init_repo(project)
        git_run(project, "init", "--bare", "-q", str(tmp_path / "origin.git"))
        git_run(project, "remote", "add", "origin", str(tmp_path / "origin.git"))
        git_run(project, "push", "-q", "origin", "main")
        return project

    def test_production_is_released_once_origin_holds_a_release_tag(self, tmp_path: Path) -> None:
        from haute.cli._impact import _production_released
        from tests._git_helpers import git_run

        project = self._project(tmp_path)
        git_run(project, "tag", "v1")
        git_run(project, "push", "-q", "origin", "v1")
        assert _production_released(project) is False

        git_run(project, "tag", "deploy/2026-11-30")
        git_run(project, "push", "-q", "origin", "deploy/2026-11-30")

        assert _production_released(project) is True

    def test_release_tags_that_cannot_be_read_fail_the_step(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        from haute.cli._impact import _production_released
        from tests._git_helpers import git_run

        project = self._project(tmp_path)
        git_run(project, "remote", "set-url", "origin", str(tmp_path / "gone.git"))

        with pytest.raises(SystemExit) as stopped:
            _production_released(project)

        assert stopped.value.code == 1
        assert "Could not read the release tags on origin" in capsys.readouterr().err

    def test_a_read_that_outlasts_its_deadline_fails_the_step(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        import haute._git_core as git_core
        from haute.cli._impact import _production_released

        def never_answers(*args: object, **kwargs: object) -> None:
            raise git_core._GitProcessTimeoutError()

        project = self._project(tmp_path)
        monkeypatch.setattr(git_core, "_run_git_process", never_answers)

        with pytest.raises(SystemExit) as stopped:
            _production_released(project)

        assert stopped.value.code == 1
        assert "Could not read the release tags on origin" in capsys.readouterr().err

    def test_a_folder_git_does_not_trust_is_said_with_what_to_do(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A CI container often checks the repository out as another account."""
        import haute._git_core as git_core
        from haute.cli._impact import _production_released

        project = self._project(tmp_path)
        said = (
            f"fatal: detected dubious ownership in repository at '{project.as_posix()}'\n"
            "To add an exception for this directory, call:\n\n"
            f"\tgit config --global --add safe.directory {project.as_posix()}\n"
        )

        def untrusted(*args: object, **kwargs: object) -> object:
            return git_core._GitProcessResult(128, "", said)

        monkeypatch.setattr(git_core, "_run_git_process", untrusted)

        with pytest.raises(SystemExit) as stopped:
            _production_released(project)

        assert stopped.value.code == 1
        error = capsys.readouterr().err
        assert "Git does not trust this project's folder" in error
        assert f"git config --global --add safe.directory {project.as_posix()}" in error


# ── With the run's release record ────────────────────────────────────────────

_COMMIT = "c" * 40
_REVISION_ADDRESS = "https://test-model-staging--r1.example.azurecontainerapps.io"


def _record_at(path: Path, step: str) -> None:
    """The run's record of an image on the staging app, at *step*."""
    from haute.deploy._release_record import AppImage, passed, staged, write_record

    record = staged(
        target="azure-container-apps",
        model="test-model",
        commit=_COMMIT,
        artefact=AppImage(
            app="test-model-staging",
            image="registry.example/test-model@sha256:" + "b" * 64,
            version="ccccccc",
            revision="test-model-staging--r1",
        ),
        environ={},
    )
    if step == "smoked":
        record = passed(record, "smoked", environ={})
    write_record(path, record)


class TestImpactTakesTheSmokeTestsRecord:
    """specs/deploy, Production releases what the approved run checked: with the smoke
    test's record the impact analysis compares the artefact it names with production and
    writes its own record, with the release code the report and the output end name."""

    @staticmethod
    def _impact(
        runner: CliRunner,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        *,
        record_step: str = "smoked",
        staging_changes_at: int | None = None,
        rows: int = 3,
    ) -> tuple[Any, dict[str, list[object]]]:
        from haute.cli._helpers import TransportInfo
        from haute.deploy import _promotion
        from haute.errors import DeployError

        _setup_impact_project(tmp_path, monkeypatch, target="azure-container-apps")
        if rows == 0:
            pl.DataFrame(
                {"VehPower": [], "Area": []}, schema={"VehPower": pl.Int64, "Area": pl.String}
            ).write_parquet(tmp_path / "data" / "impact.parquet")
        _record_at(tmp_path / "smoked.json", record_step)
        seen: dict[str, list[object]] = {"held": [], "scored": []}

        def hold(_config: object, record: object) -> None:
            seen["held"].append(record)
            if len(seen["held"]) == staging_changes_at:
                raise DeployError("staging (test-model-staging) no longer runs the revision")

        def scored(staging: str, prod: str, records: list[object], *_: object) -> object:
            seen["scored"].append((staging, prod))
            return [{"premium": 110.0}] * len(records), [{"premium": 100.0}] * len(records), None

        monkeypatch.setattr(_promotion, "hold_staging", hold)
        monkeypatch.setattr(_promotion, "check_address", lambda _c, _r: _REVISION_ADDRESS)
        apps = TransportInfo(
            kind="http", staging_url="https://the-staging-app", prod_url="https://the-prod-app"
        )
        with (
            patch("haute.cli._impact.resolve_transport", return_value=apps),
            patch("haute.cli._impact._impact_http", side_effect=scored),
            patch("haute.deploy._utils.checked_out_commit", return_value=_COMMIT),
        ):
            result = runner.invoke(
                cli,
                [
                    "impact",
                    "--staged",
                    str(tmp_path / "smoked.json"),
                    "--record",
                    str(tmp_path / "checked.json"),
                ],
            )
        return result, seen

    def test_it_compares_the_recorded_revision_and_writes_its_record_with_the_code(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from haute.deploy._release_record import read_record

        result, seen = self._impact(runner, tmp_path, monkeypatch)

        assert result.exit_code == 0, result.output
        # The recorded revision's own address against production's app.
        assert seen["scored"] == [(_REVISION_ADDRESS, "https://the-prod-app")]
        assert len(seen["held"]) == 2
        checked = read_record(tmp_path / "checked.json", written_by="checked")
        code = checked.release_code
        assert code is not None
        assert result.output.rstrip().splitlines()[-1] == f"Release code: {code}"
        report = (tmp_path / "impact_report.md").read_text(encoding="utf-8")
        assert report.startswith(f"**Release code:** `{code}`")

    def test_the_staging_deploys_record_is_refused(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        result, seen = self._impact(runner, tmp_path, monkeypatch, record_step="staged")

        assert result.exit_code == 1
        assert "is the staging deploy's record: the impact analysis takes the smoke test's" in (
            result.output
        )
        assert seen == {"held": [], "scored": []}

    def test_a_dataset_of_no_rows_is_refused_before_any_quote_is_scored(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        result, seen = self._impact(runner, tmp_path, monkeypatch, rows=0)

        assert result.exit_code == 1
        assert "holds no rows: a comparison of no quotes passes nothing" in result.output
        assert seen["scored"] == []
        assert not (tmp_path / "checked.json").exists()

    def test_staging_changed_while_scoring_writes_no_record(
        self, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        result, seen = self._impact(runner, tmp_path, monkeypatch, staging_changes_at=2)

        assert result.exit_code == 1
        assert "staging changed while the impact analysis ran" in result.output
        assert seen["scored"]
        assert not (tmp_path / "checked.json").exists()
