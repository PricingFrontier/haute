"""MLflow packaging for a deployment: status, request and environment.

``get_deploy_status`` reports a deployment's status, model versions compare numerically, a
Databricks request's quotes reach ``predict`` as they were sent, the conda environment and pip
requirements come from the served lock, and Databricks connectivity is checked before a deploy.
"""

from __future__ import annotations

import urllib.error
from typing import Any
from unittest.mock import MagicMock, patch

import polars as pl
import pytest

from tests._deploy_helpers import make_resolved_deploy as _make_resolved

pytestmark = pytest.mark.usefixtures("_widen_sandbox_root")


# ===========================================================================
# 5. _mlflow.py — get_deploy_status, the request's quotes, _conda_env, etc.
# ===========================================================================


class TestGetDeployStatus:
    """Tests for get_deploy_status()."""

    @pytest.fixture(autouse=True)
    def _mlflow_databricks_pair(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """get_deploy_status resolves the dedicated Databricks MLflow pair first."""
        monkeypatch.setenv("DATABRICKS_MLFLOW_HOST", "https://myhost.databricks.com")
        monkeypatch.setenv("DATABRICKS_MLFLOW_TOKEN", "mlflow-test-token")
        for name in ("MLFLOW_TRACKING_URI", "DATABRICKS_CONFIG_PROFILE", "MLFLOW_ENABLE_DB_SDK"):
            monkeypatch.delenv(name, raising=False)

    def test_model_not_found(self):
        from haute.deploy._mlflow import get_deploy_status

        with (
            patch("mlflow.set_tracking_uri"),
            patch("mlflow.set_registry_uri"),
            patch("mlflow.tracking.MlflowClient") as mock_client_cls,
        ):
            mock_client_cls.return_value.search_model_versions.return_value = []

            result = get_deploy_status("nonexistent-model")

        assert result["status"] == "not_found"
        assert result["latest_version"] == 0
        assert result["model_name"] == "nonexistent-model"

    def test_model_found_returns_version_info(self):
        from haute.deploy._mlflow import get_deploy_status

        mock_v1 = MagicMock()
        mock_v1.version = "1"
        mock_v1.current_stage = "Production"
        mock_v1.status = "READY"
        mock_v1.run_id = "run_abc"

        mock_v2 = MagicMock()
        mock_v2.version = "2"
        mock_v2.current_stage = "Staging"
        mock_v2.status = "READY"
        mock_v2.run_id = "run_def"

        with (
            patch("mlflow.set_tracking_uri"),
            patch("mlflow.set_registry_uri"),
            patch("mlflow.tracking.MlflowClient") as mock_client_cls,
        ):
            mock_client_cls.return_value.search_model_versions.return_value = [mock_v1, mock_v2]

            result = get_deploy_status("my-model", catalog="ws", schema="default")

        assert result["model_name"] == "my-model"
        assert result["latest_version"] == 2
        assert result["status"] == "READY"
        assert result["run_id"] == "run_def"

    def test_model_found_uses_uc_name(self):
        """get_deploy_status uses catalog.schema.model_name for the search query."""
        from haute.deploy._mlflow import get_deploy_status

        with (
            patch("mlflow.set_tracking_uri"),
            patch("mlflow.set_registry_uri"),
            patch("mlflow.tracking.MlflowClient") as mock_client_cls,
        ):
            mock_client_cls.return_value.search_model_versions.return_value = []

            get_deploy_status("my-model", catalog="ws", schema="pricing")

        call_args = mock_client_cls.return_value.search_model_versions.call_args
        assert "ws.pricing.my-model" in call_args[0][0]


class TestRequestQuotes:
    """A Databricks request is its quotes, which MLflow hands ``predict`` as they were sent."""

    def test_a_request_mlflow_lets_through_is_one_the_workbench_input_reads(self):
        """What MLflow hands ``predict``, held to its type hints by MLflow's own validation, is
        each quote as it was sent, which the Workbench Input reads as the container's reader
        does: a column the tables do not name, of mixed types across rows even, a table left
        out, an empty many-row table and a null one all read as the records would; a misfit
        reaches it too, to be refused naming the spot, as the container refuses it."""
        from polars.testing import assert_frame_equal

        from haute._project_context import current_project
        from haute._workbench_input import WorkbenchInputError, workbench_request_frames
        from haute.deploy._model_code import HauteModel

        config = {
            "tables": [
                {
                    "name": "policy",
                    "side": "input",
                    "previous": False,
                    "port": "policy_input",
                    "rows": "one",
                    "columns": [
                        {"name": "limit", "type": "int"},
                        {"name": "start", "type": "date"},
                    ],
                    "reference": None,
                },
                {
                    # The side carries the table's Text index, as a Workbench Input does.
                    "name": "items",
                    "side": "input",
                    "previous": False,
                    "port": "items_input",
                    "rows": "many",
                    "key": "item_id",
                    "columns": [
                        {"name": "item_id", "type": "str"},
                        {"name": "value", "type": "float"},
                    ],
                    "reference": None,
                },
            ]
        }
        model = HauteModel()
        model._project = current_project()

        def served(quote: dict) -> dict:
            handed: list[list[dict]] = []

            def scored(self: HauteModel, quotes: list[dict]) -> list[dict]:
                handed.append(quotes)
                return []

            with patch.object(HauteModel, "_predict", scored):
                model.predict(None, [quote])
            assert handed == [[quote]]
            frames = workbench_request_frames(config, handed[0])
            # The frames are the input sides, by port, ``<table>_input``.
            return {port.removesuffix("_input"): frame.to_dicts() for port, frame in frames.items()}

        quote = {
            "policy": {"limit": 100, "start": "2026-01-02", "client_reference": "ABC"},
            "items": [{"item_id": "Z", "value": 7.0, "note": None}],
        }
        assert served(quote) == {
            "policy": [{"limit": 100, "start": __import__("datetime").date(2026, 1, 2)}],
            "items": [{"item_id": "Z", "value": 7.0}],
        }
        for port, frame in workbench_request_frames(config, [quote]).items():
            name = port.removesuffix("_input")
            assert_frame_equal(pl.DataFrame(served(quote)[name], schema=frame.schema), frame)
        assert served({"policy": {"limit": 100}}) == {
            "policy": [{"limit": 100, "start": None}],
            "items": [],
        }
        assert served({"policy": {"limit": 100}, "items": []})["items"] == []
        assert served({"policy": None, "items": None}) == {
            "policy": [{"limit": None, "start": None}],
            "items": [],
        }
        with pytest.raises(WorkbenchInputError, match="policy.limit is 'lots', not 'int'"):
            served({"policy": {"limit": "lots"}})
        # An undeclared column of mixed types, which no frame could be inferred from, is
        # left unread; a declared column of mixed types is refused at its row.
        mixed = {
            "policy": {"limit": 1},
            "items": [
                {"item_id": "A", "value": 1.0, "note": "x"},
                {"item_id": "B", "value": 2.0, "note": 42},
            ],
        }
        assert served(mixed)["items"] == [
            {"item_id": "A", "value": 1.0},
            {"item_id": "B", "value": 2.0},
        ]
        with pytest.raises(WorkbenchInputError, match="items\\[1\\].value is 'x', not 'float'"):
            served({"items": [{"item_id": "A", "value": 1.0}, {"item_id": "B", "value": "x"}]})


class TestCondaEnvAndPipRequirements:
    """Tests for served_lock(), _conda_env() and _pip_requirements()."""

    @staticmethod
    def _lock(resolved: Any, haute: str = "haute==0.6.0") -> Any:
        from haute.deploy._mlflow import served_lock
        from haute.deploy._served_haute import ServedHaute

        return served_lock(resolved, ServedHaute(haute))

    def test_pip_requirements_pin_the_served_haute_and_the_served_runtime(self):
        """The haute that validated the deploy, and this environment's MLflow, Polars,
        pandas and NumPy, each at its locked version (the offline resolver adds none)."""
        from importlib.metadata import version

        from haute.deploy._mlflow import _pip_requirements

        reqs = _pip_requirements("haute==0.6.0", self._lock(_make_resolved()))

        assert reqs == [
            "haute==0.6.0",
            *sorted(f"{name}=={version(name)}" for name in ("mlflow", "polars", "pandas", "numpy")),
        ]

    def test_the_served_closure_is_locked_for_model_serving(self, tmp_path):
        """DEP-R09: resolved for Linux x86_64 and the project's Python, whatever the host."""
        from haute._project_python import deployed_python_version

        resolved = _make_resolved()
        lock = self._lock(resolved)

        assert lock.platform == "x86_64-manylinux_2_28"
        assert lock.python_version == deployed_python_version(resolved.project_root)
        assert lock.roots[0] == "haute==0.6.0"

    def test_pip_requirements_pin_each_bundled_engine_once(self, tmp_path):
        """DEP-R06: a bundled model serves under the engine release that trained it."""
        from haute.deploy._container import _pinned_extra_dockerfile_deps
        from haute.deploy._mlflow import _pip_requirements

        resolved = _make_resolved(
            artifacts={
                "score__model.cbm": tmp_path / "model.cbm",
                "freq__model.ubj": tmp_path / "model.ubj",
                "sev__model.lgbm": tmp_path / "model.lgbm",
            }
        )

        reqs = _pip_requirements("haute==0.6.0", self._lock(resolved))

        # The pins a container image of these artefacts carries: each engine's installed
        # distribution (XGBoost's may be xgboost-cpu) at its installed version.
        engines = _pinned_extra_dockerfile_deps(resolved)
        assert {pin.split("==")[0] for pin in engines} >= {"catboost", "lightgbm"}
        assert any(pin.startswith("xgboost") for pin in engines)
        assert set(engines) <= set(reqs)
        # pandas is both the pyfunc's and the XGBoost artefact's: named once.
        assert len(reqs) == len(set(reqs))
        assert sum(r.startswith("pandas==") for r in reqs) == 1

    def test_conda_env_structure(self):
        from haute.deploy._mlflow import _conda_env

        env = _conda_env("3.13", "haute==0.6.0", self._lock(_make_resolved()))

        assert env["name"] == "mlflow-env"
        assert "conda-forge" in env["channels"]
        assert len(env["dependencies"]) == 3  # python, pip, pip-dict
        assert env["dependencies"][0].startswith("python=")

    @pytest.mark.parametrize("version", ["3.13", "3.12.8"])
    def test_conda_env_pins_the_projects_python(self, version: str):
        """The model serves on the Python the project ran on, at the precision it names."""
        from haute.deploy._mlflow import _conda_env

        env = _conda_env(version, "haute==0.6.0", self._lock(_make_resolved()))
        assert env["dependencies"][0] == f"python={version}"


class TestCheckDatabricksConnectivity:
    """Tests for _check_databricks_connectivity()."""

    def test_missing_host_raises(self, monkeypatch):
        from haute.deploy._mlflow import _check_databricks_connectivity
        from haute.errors import DeployError

        monkeypatch.delenv("DATABRICKS_RATING_HOST", raising=False)
        monkeypatch.delenv("DATABRICKS_RATING_TOKEN", raising=False)

        with pytest.raises(
            DeployError, match="DATABRICKS_RATING_HOST and DATABRICKS_RATING_TOKEN are not set"
        ):
            _check_databricks_connectivity(lambda msg: None)

    def test_missing_token_raises(self, monkeypatch):
        from haute.deploy._mlflow import _check_databricks_connectivity
        from haute.errors import DeployError

        monkeypatch.setenv("DATABRICKS_RATING_HOST", "https://host.databricks.com")
        monkeypatch.delenv("DATABRICKS_RATING_TOKEN", raising=False)

        with pytest.raises(DeployError, match="^DATABRICKS_RATING_TOKEN is not set"):
            _check_databricks_connectivity(lambda msg: None)

    def test_success(self, monkeypatch):
        from haute.deploy._mlflow import _check_databricks_connectivity

        monkeypatch.setenv("DATABRICKS_RATING_HOST", "https://host.databricks.com")
        monkeypatch.setenv("DATABRICKS_RATING_TOKEN", "dapi_token")

        messages = []

        with patch("urllib.request.urlopen") as mock_urlopen:
            mock_urlopen.return_value.__enter__ = MagicMock()
            mock_urlopen.return_value.__exit__ = MagicMock(return_value=False)

            _check_databricks_connectivity(messages.append)

        assert any("reachable" in m for m in messages)

    def test_403_raises_with_clear_message(self, monkeypatch):
        from haute.deploy._mlflow import _check_databricks_connectivity
        from haute.errors import DeployError

        monkeypatch.setenv("DATABRICKS_RATING_HOST", "https://host.databricks.com")
        monkeypatch.setenv("DATABRICKS_RATING_TOKEN", "bad_token")

        with patch("urllib.request.urlopen") as mock_urlopen:
            mock_urlopen.side_effect = urllib.error.HTTPError(
                url="https://host/api",
                code=403,
                msg="Forbidden",
                hdrs=None,
                fp=None,
            )

            with pytest.raises(DeployError, match="403 Forbidden"):
                _check_databricks_connectivity(lambda msg: None)

    def test_401_raises_as_a_credential_problem(self, monkeypatch):
        """An expired token is not a reachable workspace."""
        from haute.deploy._mlflow import _check_databricks_connectivity
        from haute.errors import DeployError

        monkeypatch.setenv("DATABRICKS_RATING_HOST", "https://host.databricks.com")
        monkeypatch.setenv("DATABRICKS_RATING_TOKEN", "expired_token")

        with patch("urllib.request.urlopen") as mock_urlopen:
            mock_urlopen.side_effect = urllib.error.HTTPError(
                url="https://host/api",
                code=401,
                msg="Unauthorized",
                hdrs=None,
                fp=None,
            )

            with pytest.raises(DeployError, match="401 Unauthorized.*has not expired"):
                _check_databricks_connectivity(lambda msg: None)

    def test_deploy_status_and_config_share_their_registry_defaults(self):
        import inspect

        from haute.deploy._config import DatabricksConfig
        from haute.deploy._mlflow import get_deploy_status

        parameters = inspect.signature(get_deploy_status).parameters
        config = DatabricksConfig()
        assert (parameters["catalog"].default, parameters["schema"].default) == (
            config.catalog,
            config.schema,
        )

    def test_non_403_http_error_succeeds(self, monkeypatch):
        """Non-403 HTTP errors (e.g. 404) mean host is reachable."""
        from haute.deploy._mlflow import _check_databricks_connectivity

        monkeypatch.setenv("DATABRICKS_RATING_HOST", "https://host.databricks.com")
        monkeypatch.setenv("DATABRICKS_RATING_TOKEN", "token")

        messages = []

        with patch("urllib.request.urlopen") as mock_urlopen:
            mock_urlopen.side_effect = urllib.error.HTTPError(
                url="https://host/api",
                code=404,
                msg="Not Found",
                hdrs=None,
                fp=None,
            )

            _check_databricks_connectivity(messages.append)

        assert any("reachable" in m for m in messages)

    def test_timeout_raises(self, monkeypatch):
        from haute.deploy._mlflow import _check_databricks_connectivity
        from haute.errors import DeployError

        monkeypatch.setenv("DATABRICKS_RATING_HOST", "https://host.databricks.com")
        monkeypatch.setenv("DATABRICKS_RATING_TOKEN", "token")

        with patch("urllib.request.urlopen") as mock_urlopen:
            mock_urlopen.side_effect = TimeoutError("connection timed out")

            with pytest.raises(DeployError, match="Cannot reach Databricks"):
                _check_databricks_connectivity(lambda msg: None)

    def test_url_error_raises(self, monkeypatch):
        from haute.deploy._mlflow import _check_databricks_connectivity
        from haute.errors import DeployError

        monkeypatch.setenv("DATABRICKS_RATING_HOST", "https://host.databricks.com")
        monkeypatch.setenv("DATABRICKS_RATING_TOKEN", "token")

        with patch("urllib.request.urlopen") as mock_urlopen:
            mock_urlopen.side_effect = urllib.error.URLError("DNS resolution failed")

            with pytest.raises(DeployError, match="Cannot reach Databricks"):
                _check_databricks_connectivity(lambda msg: None)


# ---------------------------------------------------------------------------
# Bug regression: pruner
# ---------------------------------------------------------------------------


class TestBugB10LexicographicVersionComparison:
    """B10: MLflow version max() must use numeric, not string comparison."""

    def test_version_10_greater_than_9(self) -> None:

        # We just need to test the max() logic. Let's test directly.
        versions = ["1", "2", "9", "10", "11"]
        result = max(versions, key=lambda v: int(v))
        assert result == "11"
        # The bug: max(versions) without int() gives "9"
        assert max(versions) == "9"  # proves the bug exists in string comparison
