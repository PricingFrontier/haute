"""A CI job's environment read as its provider means it (DPL-14).

The generated files give every step that resolves a pipeline the MLflow credentials,
whether or not the project has set them. On Azure DevOps a variable the pipeline lacks
reaches the step as its own macro, which haute reads as the variable unset.
"""

from __future__ import annotations

import os

import pytest
from click.testing import CliRunner

from haute._ci_environment import drop_unexpanded_macros, missing_credentials_hint
from haute._scaffold import PIPELINE_READ_SECRETS
from haute.cli import cli
from haute.modelling._mlflow_settings import MlflowDestinationUnconfigured


def test_an_azure_devops_macro_left_unexpanded_is_the_variable_unset() -> None:
    environ = {
        "DATABRICKS_MLFLOW_HOST": "$(DATABRICKS_MLFLOW_HOST)",
        "DATABRICKS_MLFLOW_TOKEN": "dapi-real",
        # Another variable's macro is a value like any other: only its own says unset.
        "OTHER": "$(DATABRICKS_MLFLOW_HOST)",
        "EMPTY": "",
    }

    assert drop_unexpanded_macros(environ) == ["DATABRICKS_MLFLOW_HOST"]
    assert environ == {
        "DATABRICKS_MLFLOW_TOKEN": "dapi-real",
        "OTHER": "$(DATABRICKS_MLFLOW_HOST)",
        "EMPTY": "",
    }


def test_every_command_reads_its_environment_that_way(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in PIPELINE_READ_SECRETS:
        monkeypatch.setenv(name, f"$({name})")

    result = CliRunner().invoke(cli, ["ci", "--help"])

    assert result.exit_code == 0, result.output
    assert not set(PIPELINE_READ_SECRETS) & set(os.environ)


def test_a_ci_job_with_no_mlflow_credentials_is_told_what_to_add() -> None:
    unconfigured = MlflowDestinationUnconfigured(
        "Databricks is not configured for MLflow", destination="databricks"
    )

    hint = missing_credentials_hint(unconfigured, {"CI": "true"})

    assert hint is not None
    assert all(name in hint for name in PIPELINE_READ_SECRETS)
    # On an analyst's machine the error's own words, which name .env, are the remedy.
    assert missing_credentials_hint(unconfigured, {}) is None
    assert missing_credentials_hint(ValueError("no output node"), {"CI": "true"}) is None


def test_a_server_destination_left_unset_is_not_told_to_add_the_databricks_pair() -> None:
    """Second branch review P05-7: the hint named the Databricks pair whatever destination
    was unset, so a pipeline reading an MLflow server was told to add secrets it never
    reads."""
    unconfigured = MlflowDestinationUnconfigured(
        "MLflow server is not configured", destination="server"
    )

    assert missing_credentials_hint(unconfigured, {"CI": "true"}) is None
