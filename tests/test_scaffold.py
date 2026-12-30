"""Tests for haute._scaffold - template generation for ``haute init``."""

import http.server
import io
import json
import os
import re
import subprocess
import sys
import threading
import tomllib
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

from haute._git_core import LEDGER_SUFFIX
from haute._scaffold import (
    _CONTAINER_BASED_TARGETS,
    _GITHUB_ROLLOUT_VERIFY_SCRIPT,
    _GITHUB_VERIFY_SCRIPT,
    _LOCK_AND_RUFF_CHECKS,
    _RUFF_CHECKS,
    BUILD_AND_PUSH_ONLY_TARGETS,
    CHECKED_RELEASE_ARTIFACT,
    CI_FILE_MARK,
    GENERATED_CI_FILES,
    PROMOTING_TARGETS,
    PUBLISH_STEP_NAME,
    STAGING_JOB_NAME,
    TARGETS,
    _release_tag_script,
    app_env_example,
    azure_devops_yml,
    ci_credentials,
    ci_files,
    ci_secret_names,
    connection_variables,
    connections_toml,
    env_example,
    env_example_placeholders,
    github_ci_yml,
    github_deploy_prod_yml,
    github_deploy_yml,
    gitlab_ci_yml,
    haute_toml,
    pre_commit_hook,
    starter_form,
    starter_pipeline,
    starter_test,
    starter_test_quote,
    uses_service_connection,
    workbench_ci_files,
    workbench_haute_toml,
)
from tests._posix_shell import posix_shell


def _builds_in_production(target: str) -> bool:
    """Whether *target*'s production job builds what it releases. A promoting target
    releases there what staging runs, a container app's image or a Databricks endpoint's
    model version, and builds nothing, so that job logs in to no registry and runs no
    Docker (TestProductionReleasesWhatStagingRuns)."""
    return target not in PROMOTING_TARGETS


class TestHauteToml:
    """haute_toml() generates target-specific config with no leaking sections."""

    def test_databricks_only_contains_databricks_section(self) -> None:
        result = haute_toml("motor", "databricks", "github")
        assert "[deploy.databricks]" in result
        assert "[deploy.docker]" not in result
        assert "[deploy.aws-ecs]" not in result
        assert "[deploy.gcp-run]" not in result

    def test_container_only_contains_container_section(self) -> None:
        result = haute_toml("motor", "container", "github")
        assert "[deploy.container]" in result
        assert "[deploy.databricks]" not in result
        assert "[deploy.aws-ecs]" not in result
        assert "[deploy.gcp-run]" not in result

    def test_project_name_substituted(self) -> None:
        result = haute_toml("my_pipeline", "databricks", "github")
        assert 'name = "my_pipeline"' in result
        assert 'model_name = "my_pipeline"' in result
        assert 'endpoint_name = "my_pipeline"' in result

    def test_ci_provider_set(self) -> None:
        result = haute_toml("motor", "databricks", "none")
        assert 'provider = "none"' in result

    def test_team_defaults(self) -> None:
        result = haute_toml("motor", "databricks", "github")
        assert "min_approvers = 2" in result

    def test_safety_section_present(self) -> None:
        result = haute_toml("motor", "databricks", "github")
        assert "[safety]" in result
        assert "impact_dataset" in result

    def test_staging_section(self) -> None:
        result = haute_toml("motor", "databricks", "github")
        assert "[ci.staging]" in result
        assert 'endpoint_suffix = "-staging"' in result
        assert "endpoint_url" not in result

    def test_a_target_whose_deploy_updates_its_service_writes_no_address(self) -> None:
        """DPL-13: an Azure Container Apps project's smoke test and impact analysis read each
        container app's address from Azure, so haute.toml holds none to fill in."""
        result = haute_toml("motor", "azure-container-apps", "github")

        assert "endpoint_url" not in result
        assert tomllib.loads(result)["deploy"]["azure-container-apps"] == {
            "resource_group": "",
            "container_app_name": "motor",
        }

    @pytest.mark.parametrize("target", ["container", "aws-ecs", "gcp-run"])
    def test_a_container_target_writes_its_service_addresses_commented(self, target: str) -> None:
        """BUG-21: smoke and impact call [ci.staging] and [ci.production] endpoint_url,
        which only IT can fill in; until then they stop naming the missing address."""
        result = haute_toml("motor", target, "github")

        assert tomllib.loads(result)["ci"]["production"] == {}
        assert "endpoint_url" not in tomllib.loads(result)["ci"]["staging"]
        uncommented = result.replace("# endpoint_url = ", "endpoint_url = ")
        ci = tomllib.loads(uncommented)["ci"]
        assert ci["staging"]["endpoint_url"] == "https://motor-staging.example.com"
        assert ci["production"]["endpoint_url"] == "https://motor.example.com"

    def test_azure_container_apps_contains_both_sections(self) -> None:
        result = haute_toml("motor", "azure-container-apps", "github")
        assert "[deploy.container]" in result
        assert "[deploy.azure-container-apps]" in result
        assert "[deploy.databricks]" not in result

    def test_aws_ecs_contains_both_sections(self) -> None:
        result = haute_toml("motor", "aws-ecs", "github")
        assert "[deploy.container]" in result
        assert "[deploy.aws-ecs]" in result
        assert "[deploy.databricks]" not in result

    def test_gcp_run_contains_both_sections(self) -> None:
        result = haute_toml("motor", "gcp-run", "github")
        assert "[deploy.container]" in result
        assert "[deploy.gcp-run]" in result
        assert "[deploy.databricks]" not in result

    def test_unknown_target_raises(self) -> None:
        import pytest

        with pytest.raises(ValueError, match="Unknown target"):
            haute_toml("motor", "unknown", "github")

    def test_an_automated_project_has_no_workbench(self) -> None:
        for target in TARGETS:
            assert "[workbench" not in haute_toml("motor", target, "github")

    @pytest.mark.parametrize(
        ("store", "hosted"),
        [
            ("sqlserver", {"provider": "sqlserver", "auth": "managed-identity"}),
            (
                "postgresql",
                {
                    "provider": "postgresql",
                    "auth": "managed-identity",
                    "username_env": "HAUTE_STORE_USERNAME",
                },
            ),
        ],
    )
    def test_a_workbench_project_holds_the_app_image_the_host_and_one_store(
        self, store: str, hosted: dict[str, str]
    ) -> None:
        """A workbench project hosts no scoring API: [deploy] holds the app's image alone,
        beside the workbench, its host and the quote store's environments, all three on the
        one database (specs/workbench)."""
        from haute._workbench_config import store_environments

        doc = tomllib.loads(
            workbench_haute_toml(
                "motor", "gitlab", host="azure-container-apps", store=store, python_version="3.12"
            )
        )
        assert doc["project"] == {"name": "motor", "pipeline": "rating/main.py"}
        from haute._project_python import container_base_image

        # No setting at its default is written: no port (8080) and no [test_quotes] dir
        # (tests/quotes) (READ-41).
        assert doc["deploy"] == {
            "container": {
                "registry": "",
                "base_image": container_base_image("3.12"),
            }
        }
        assert "test_quotes" not in doc
        assert doc["ci"] == {"provider": "gitlab"}
        unnamed = {"resource_group": "", "container_app": ""}
        assert doc["workbench"] == {
            "enabled": True,
            # Each environment's Container App, left for IT to name; dev's, left empty, gives
            # the project no dev app.
            "app": {
                "host": "azure-container-apps",
                "dev": unnamed,
                "staging": unnamed,
                "prod": unnamed,
            },
            "store": {"dev": hosted, "staging": hosted, "prod": hosted},
        }
        # Declared as the project's workbench config reads them.
        declared = store_environments(doc["workbench"]["store"], "[workbench.store]")
        assert [(each.name, each.provider) for each in declared] == [
            (name, store) for name in ("dev", "staging", "prod")
        ]

    def test_a_workbench_project_refuses_an_unknown_host_or_store(self) -> None:
        with pytest.raises(ValueError, match="Unknown app host: aws-ecs"):
            workbench_haute_toml("motor", "github", host="aws-ecs", store="sqlserver")
        with pytest.raises(ValueError, match="Unknown quote store: sqlite"):
            workbench_haute_toml("motor", "github", host="azure-container-apps", store="sqlite")


class TestConnectionsToml:
    """connections_toml() and the variables its sign-ins read, which .env.example names."""

    def test_a_connection_for_each_environment_left_for_the_analyst_to_fill_in(self) -> None:
        connections = tomllib.loads(connections_toml("sqlserver", "password"))

        assert list(connections) == ["dev", "staging", "prod"]
        for name, connection in connections.items():
            assert connection == {
                "provider": "sqlserver",
                "server": "",
                "database": "",
                "auth": "password",
                "username_env": f"HAUTE_{name.upper()}_USERNAME",
                "password_env": f"HAUTE_{name.upper()}_PASSWORD",
            }

    @pytest.mark.parametrize("store", ["sqlserver", "postgresql"])
    @pytest.mark.parametrize("sign_in", ["password", "entra", "service-principal"])
    def test_each_database_and_sign_in_reads_as_the_connections_reader_reads_it(
        self, tmp_path: Path, store: str, sign_in: str
    ) -> None:
        from haute._connections import connection_sign_in_keys, read_connections

        (tmp_path / "connections.toml").write_text(
            connections_toml(store, sign_in), encoding="utf-8"
        )

        connections = read_connections(tmp_path)

        keys = connection_sign_in_keys(store, sign_in)
        for name, connection in connections.items():
            assert (connection.provider, connection.auth) == (store, sign_in)
            assert dict(connection.variables) == {
                key: f"HAUTE_{name.upper()}_{key.removesuffix('_env').upper()}" for key in keys
            }

    def test_an_unknown_store_or_sign_in_is_refused(self) -> None:
        with pytest.raises(ValueError, match="Unknown quote store: sqlite"):
            connections_toml("sqlite", "password")
        with pytest.raises(ValueError, match="Unknown sign-in: managed-identity"):
            connections_toml("sqlserver", "managed-identity")

    def test_env_example_names_the_variables_the_connections_sign_ins_read(
        self, tmp_path: Path
    ) -> None:
        assert connection_variables(tmp_path) == []
        (tmp_path / "connections.toml").write_text(
            connections_toml("sqlserver", "password"), encoding="utf-8"
        )

        variables = connection_variables(tmp_path)

        assert variables == [
            "HAUTE_DEV_USERNAME",
            "HAUTE_DEV_PASSWORD",
            "HAUTE_STAGING_USERNAME",
            "HAUTE_STAGING_PASSWORD",
            "HAUTE_PROD_USERNAME",
            "HAUTE_PROD_PASSWORD",
        ]
        assert env_example("databricks", variables) == env_example("databricks") + (
            "\n# The sign-ins connections.toml names, for the editor and haute app serve\n"
            + "".join(f"{variable}=\n" for variable in variables)
        )
        # Without connections, .env.example is the target's alone.
        assert env_example("databricks", []) == env_example("databricks")
        # A workbench project's names its app host's credentials, with no scoring notice.
        app = app_env_example("azure-container-apps", variables)
        assert "AZURE_CLIENT_SECRET=" in app and "HAUTE_PROD_PASSWORD=" in app
        assert "Build and push only" not in app and "haute deploy" not in app


class TestEnvExample:
    """env_example() generates only the chosen target's credentials."""

    def test_databricks_creds_only(self) -> None:
        result = env_example("databricks")
        assert "DATABRICKS_HOST" in result
        assert "DATABRICKS_TOKEN" in result
        assert "DATABRICKS_RATING_HOST" in result
        assert "DATABRICKS_RATING_TOKEN" in result

    def test_databricks_env_example_separates_the_three_credential_spaces(self) -> None:
        """Data access, MLflow and serving each get their own pair, in that order."""
        result = env_example("databricks")
        lines = [
            line.split("=", 1)[0]
            for line in result.splitlines()
            if "=" in line and not line.startswith("#")
        ]
        assert lines == [
            "DATABRICKS_HOST",
            "DATABRICKS_TOKEN",
            "DATABRICKS_MLFLOW_HOST",
            "DATABRICKS_MLFLOW_TOKEN",
            "DATABRICKS_RATING_HOST",
            "DATABRICKS_RATING_TOKEN",
        ]
        assert "MLflow never uses the data access" in result
        assert "AWS_ACCESS_KEY" not in result
        assert "AZURE_" not in result

    def test_container_creds_only(self) -> None:
        result = env_example("container")
        assert "DOCKER_USERNAME" in result
        assert "DATABRICKS_" not in result

    def test_azure_container_apps_creds(self) -> None:
        # The registry login uses the service principal, not a Docker pair.
        result = env_example("azure-container-apps")
        assert "DOCKER_" not in result
        assert "AZURE_CLIENT_SECRET" in result
        assert "AZURE_SUBSCRIPTION_ID" in result
        assert "DATABRICKS_" not in result

    def test_aws_ecs_creds(self) -> None:
        # The registry login fetches an ECR password with the AWS keys.
        result = env_example("aws-ecs")
        assert "DOCKER_" not in result
        assert "AWS_ACCESS_KEY_ID" in result
        assert "DATABRICKS_" not in result

    def test_gcp_run_creds(self) -> None:
        # The registry login uses the service account key.
        result = env_example("gcp-run")
        assert "DOCKER_" not in result
        assert "GCP_SERVICE_ACCOUNT_KEY" in result
        assert "GCP_PROJECT_ID" in result
        assert "DATABRICKS_" not in result

    def test_unknown_target_raises(self) -> None:
        import pytest

        with pytest.raises(ValueError, match="Unknown target"):
            env_example("unknown")


class TestGithubCiYml:
    """github_ci_yml() generates valid CI workflow."""

    def test_contains_required_jobs(self) -> None:
        result = github_ci_yml()
        assert "lint:" in result
        assert "typecheck:" in result
        assert "test:" in result
        assert "pipeline-validate:" in result

    def test_triggers_on_pr_to_main(self) -> None:
        result = github_ci_yml()
        assert "pull_request:" in result
        assert "branches: [main]" in result


class TestGithubDeployYml:
    """github_deploy_yml() generates valid deploy workflow with correct secrets."""

    def test_databricks_secrets(self) -> None:
        result = github_deploy_yml("databricks")
        assert "secrets.DATABRICKS_RATING_HOST" in result
        assert "secrets.DATABRICKS_RATING_TOKEN" in result
        # Deploy registers the model through MLflow with its own credentials.
        assert "secrets.DATABRICKS_MLFLOW_HOST" in result
        assert "secrets.DATABRICKS_MLFLOW_TOKEN" in result
        # The data access pair is never a deploy secret.
        assert "secrets.DATABRICKS_HOST " not in result
        assert "secrets.DATABRICKS_TOKEN " not in result
        assert "secrets.AWS_ACCESS_KEY_ID" not in result

    def test_aws_ecs_secrets(self) -> None:
        result = github_deploy_yml("aws-ecs")
        assert "secrets.AWS_ACCESS_KEY_ID" in result
        assert "secrets.DOCKER_USERNAME" not in result
        assert "secrets.DATABRICKS_RATING_HOST" not in result

    def test_contains_staging_and_impact(self) -> None:
        result = github_deploy_yml("databricks")
        assert list(yaml.safe_load(result)["jobs"]) == ["validate", "staging"]
        assert "uv run haute smoke" in result
        assert "uv run haute impact" in result
        assert "deploy-production:" not in result

    def test_deploy_prod_yml_contains_production(self) -> None:
        from haute._scaffold import github_deploy_prod_yml

        result = github_deploy_prod_yml("databricks")
        assert "deploy-production:" in result
        assert "workflow_dispatch" in result
        assert "secrets.DATABRICKS_RATING_HOST" in result

    def test_deploy_prod_yml_tags_release(self) -> None:
        from haute._scaffold import github_deploy_prod_yml

        result = github_deploy_prod_yml("databricks")
        assert "Tag release" in result

    def test_triggers_on_push_to_main(self) -> None:
        result = github_deploy_yml("databricks")
        assert "push:" in result
        assert "branches: [main]" in result


class TestGithubDeployProdYml:
    """github_deploy_prod_yml() includes SHA pinning and strict tag handling."""

    def test_sha_input_present(self) -> None:
        from haute._scaffold import github_deploy_prod_yml

        # A target that builds in production; a promoting one is started with the Deploy run
        # (TestGithubProductionReleasesTheRunsCheckedRelease).
        result = github_deploy_prod_yml("container")
        assert "inputs:" in result
        assert "sha:" in result

    def test_sha_verification_step(self) -> None:
        from haute._scaffold import github_deploy_prod_yml

        # A target whose production job builds: a promoting one checks the commit out
        # and has the command hold staging to it (TestProductionReleasesWhatStagingRuns).
        result = github_deploy_prod_yml("container")
        assert "Verify commit matches staged SHA" in result
        assert "GITHUB_SHA" in result

    def test_tag_step_uses_strict_mode(self) -> None:
        from haute._scaffold import github_deploy_prod_yml

        result = github_deploy_prod_yml("databricks")
        assert "set -euo pipefail" in result
        assert "|| true" not in result

    def test_timeout_set(self) -> None:
        from haute._scaffold import github_deploy_prod_yml

        result = github_deploy_prod_yml("databricks")
        assert "timeout-minutes:" in result


class TestGithubDeployYmlImprovements:
    """Verify engineering improvements in deploy-staging workflow."""

    def test_impact_report_uploaded_as_artifact(self) -> None:
        result = github_deploy_yml("databricks")
        assert "actions/upload-artifact@" in result
        assert "impact-report" in result

    def test_the_summary_names_what_production_is_started_with(self) -> None:
        """A promoting target's production workflow takes the Deploy run, so the summary
        names the run; another target's takes the commit, so it names the commit."""
        for target in ("databricks", "azure-container-apps"):
            result = github_deploy_yml(target)
            assert "start Deploy → Production with run $GITHUB_RUN_ID" in result
            assert "GITHUB_SHA" not in result
        result = github_deploy_yml("container")
        assert 'echo "Staged commit: $GITHUB_SHA" >> "$GITHUB_STEP_SUMMARY"' in result

    @pytest.mark.parametrize("target", TARGETS)
    def test_timeouts_on_all_jobs(self, target: str) -> None:
        # The validate job runs ci.yml, whose jobs carry their own.
        for workflow in (github_deploy_yml(target), github_deploy_prod_yml(target)):
            for name, job in yaml.safe_load(workflow)["jobs"].items():
                assert ("timeout-minutes" in job) is ("uses" not in job), (target, name)


class TestGithubCiYmlImprovements:
    """Verify engineering improvements in CI workflow."""

    def test_timeouts_on_all_jobs(self) -> None:
        result = github_ci_yml()
        assert result.count("timeout-minutes:") == 4


class TestGitlabCiYml:
    """gitlab_ci_yml() generates valid GitLab CI pipeline."""

    def test_contains_all_stages(self) -> None:
        from haute._scaffold import gitlab_ci_yml

        result = gitlab_ci_yml("databricks")
        assert yaml.safe_load(result)["stages"] == ["validate", "staging", "deploy-production"]
        assert "uv run haute smoke" in result
        assert "uv run haute impact" in result

    def test_secrets_not_at_top_level(self) -> None:
        from haute._scaffold import gitlab_ci_yml

        result = gitlab_ci_yml("databricks")
        lines = result.split("\n")
        # Top-level variables: block should not contain secrets
        in_top_variables = False
        for line in lines:
            if line == "variables:" and not line.startswith(" "):
                in_top_variables = True
                continue
            if in_top_variables and not line.startswith(" ") and line.strip():
                in_top_variables = False
            if in_top_variables:
                assert "DATABRICKS_RATING_HOST" not in line

    def test_secrets_in_deploy_jobs_only(self) -> None:
        from haute._scaffold import gitlab_ci_yml

        result = gitlab_ci_yml("databricks")
        # Secrets should appear in the staging and production jobs
        assert "DATABRICKS_RATING_HOST" in result
        # The lint section should NOT have variables with secrets
        parts = result.split("# ── Validate")
        assert len(parts) == 2, "Expected exactly one '# ── Validate' sentinel"
        lint_section = parts[1].split("# ── Staging")[0]
        assert "DATABRICKS_RATING_HOST" not in lint_section

    def test_concurrency_control(self) -> None:
        from haute._scaffold import gitlab_ci_yml

        result = gitlab_ci_yml("databricks")
        assert "resource_group: deploy" in result

    def test_timeouts(self) -> None:
        from haute._scaffold import gitlab_ci_yml

        result = gitlab_ci_yml("databricks")
        assert "timeout:" in result

    def test_caching(self) -> None:
        """BUG-26: uv writes ``~/.cache/uv`` unless ``UV_CACHE_DIR`` names the kept path."""
        from haute._scaffold import gitlab_ci_yml

        document = yaml.safe_load(gitlab_ci_yml("databricks"))
        (kept,) = document["default"]["cache"]["paths"]
        assert document["variables"]["UV_CACHE_DIR"] == f"$CI_PROJECT_DIR/{kept}"

    def test_uv_version_pinned(self) -> None:
        from haute._scaffold import gitlab_ci_yml

        result = gitlab_ci_yml("databricks")
        assert '"uv>=0.5,<1"' in result

    def test_databricks_secrets(self) -> None:
        from haute._scaffold import gitlab_ci_yml

        result = gitlab_ci_yml("databricks")
        assert "$DATABRICKS_RATING_HOST" in result
        assert "$DATABRICKS_RATING_TOKEN" in result

    def test_container_secrets(self) -> None:
        from haute._scaffold import gitlab_ci_yml

        result = gitlab_ci_yml("container")
        assert "$DOCKER_USERNAME" in result
        assert "$DOCKER_PASSWORD" in result

    def test_azure_container_apps_secrets(self) -> None:
        from haute._scaffold import gitlab_ci_yml

        result = gitlab_ci_yml("azure-container-apps")
        assert "$DOCKER_USERNAME" not in result
        assert "$AZURE_CLIENT_SECRET" in result
        assert "$AZURE_SUBSCRIPTION_ID" in result

    def test_aws_ecs_secrets(self) -> None:
        from haute._scaffold import gitlab_ci_yml

        result = gitlab_ci_yml("aws-ecs")
        assert "$DOCKER_USERNAME" not in result
        assert "$AWS_ACCESS_KEY_ID" in result

    def test_gcp_run_secrets(self) -> None:
        from haute._scaffold import gitlab_ci_yml

        result = gitlab_ci_yml("gcp-run")
        assert "$DOCKER_USERNAME" not in result
        assert "$GCP_SERVICE_ACCOUNT_KEY" in result
        assert "$GCP_PROJECT_ID" in result


class TestAzureDevopsYml:
    """azure_devops_yml() generates valid Azure DevOps pipeline."""

    def test_contains_all_stages(self) -> None:
        from haute._scaffold import azure_devops_yml

        result = azure_devops_yml("databricks")
        stages = [stage["stage"] for stage in yaml.safe_load(result)["stages"]]
        assert stages == ["Validate", "Staging", "DeployProduction"]

    def test_ci_env_var_set(self) -> None:
        from haute._scaffold import azure_devops_yml

        result = azure_devops_yml("databricks")
        assert 'CI: "true"' in result

    def test_the_validate_stage_holds_what_resolving_the_pipeline_takes_and_no_more(self) -> None:
        """Its dry run resolves the pipeline, which reads MLflow when a node's model is chosen
        there: that one step is given those credentials, and no step any other."""
        from haute._scaffold import azure_devops_yml

        for target in ("databricks", "container"):
            document = yaml.safe_load(azure_devops_yml(target))
            (validate,) = [stage for stage in document["stages"] if stage["stage"] == "Validate"]
            assert validate["variables"] == [{"group": "haute-credentials"}]
            held = [
                (step["displayName"], step["env"])
                for job in validate["jobs"]
                for step in job["steps"]
                if "env" in step
            ]
            assert held == [("Dry-run deploy", _read_secrets("$({secret})"))], target

    def test_secrets_in_deploy_stages(self) -> None:
        from haute._scaffold import azure_devops_yml

        result = azure_devops_yml("databricks")
        parts = result.split("# ── Staging")
        assert len(parts) == 2, "Expected exactly one '# ── Staging' sentinel"
        deploy_onwards = parts[1]
        assert "haute-credentials" in deploy_onwards

    def test_generated_yaml_fully_parses(self) -> None:
        """The whole pipeline must be valid YAML, not just have the right headers.

        Regression for the production ``env:`` secrets being emitted at the same
        14-space indent as the job-level blocks: under the deeper
        ``DeployProduction`` deployment ``env:`` (18 spaces) the keys were LESS
        indented than their parent, so ``yaml.safe_load`` could not parse the
        document at all.
        """
        result = azure_devops_yml("databricks")
        doc = yaml.safe_load(result)
        assert isinstance(doc, dict)
        assert "stages" in doc

    def test_production_deploy_secrets_nest_under_env(self) -> None:
        """The production deploy step's ``env:`` must carry the secret keys.

        A full structural walk of the parsed document proves the secrets are
        nested inside the deployment step's ``env`` mapping rather than
        dedenting out of it.
        """
        result = azure_devops_yml("databricks")
        doc = yaml.safe_load(result)

        stages = {stage["stage"]: stage for stage in doc["stages"]}
        production = stages["DeployProduction"]
        deployment_job = production["jobs"][0]
        deploy_steps = deployment_job["strategy"]["runOnce"]["deploy"]["steps"]

        deploy_script = next(
            step for step in deploy_steps if step.get("displayName") == "Deploy production"
        )
        env = deploy_script["env"]
        assert env == {
            "DATABRICKS_MLFLOW_HOST": "$(DATABRICKS_MLFLOW_HOST)",
            "DATABRICKS_MLFLOW_TOKEN": "$(DATABRICKS_MLFLOW_TOKEN)",
            "DATABRICKS_RATING_HOST": "$(DATABRICKS_RATING_HOST)",
            "DATABRICKS_RATING_TOKEN": "$(DATABRICKS_RATING_TOKEN)",
        }

    def test_python_version_pinned(self) -> None:
        from haute._scaffold import azure_devops_yml

        result = azure_devops_yml("databricks")
        assert "UsePythonVersion@0" in result
        assert 'versionSpec: "3.11"' in result

    def test_uv_version_pinned(self) -> None:
        from haute._scaffold import azure_devops_yml

        result = azure_devops_yml("databricks")
        assert '"uv>=0.5,<1"' in result

    def test_timeouts(self) -> None:
        from haute._scaffold import azure_devops_yml

        result = azure_devops_yml("databricks")
        assert "timeoutInMinutes:" in result

    def test_tag_step_uses_strict_mode(self) -> None:
        from haute._scaffold import azure_devops_yml

        result = azure_devops_yml("databricks")
        assert "set -euo pipefail" in result
        assert "|| true" not in result

    def test_path_filters_use_prefix(self) -> None:
        from haute._scaffold import azure_devops_yml

        result = azure_devops_yml("databricks")
        assert "- rating/" in result
        assert "- tests/quotes/" in result


# ---------------------------------------------------------------------------
# Structural YAML validation — ensures generated YAML is parseable and has
# expected top-level keys and job/stage structure.
# ---------------------------------------------------------------------------


class TestYamlStructure:
    """Validate that generated CI/CD YAML is syntactically valid and has required keys."""

    def test_github_ci_yml_parses(self) -> None:
        doc = yaml.safe_load(github_ci_yml())
        assert isinstance(doc, dict)
        # YAML parses bare `on:` as boolean True
        assert True in doc or "on" in doc
        assert "jobs" in doc
        jobs = doc["jobs"]
        assert "lint" in jobs
        assert "test" in jobs

    def test_github_deploy_yml_header_parses(self) -> None:
        """The deploy YAML header (triggers, name) is valid YAML.

        Full parsing fails because embedded bash steps contain unquoted colons
        which is valid in GitHub Actions but not strict YAML.  We extract and
        validate the trigger/name section instead.
        """
        raw = github_deploy_yml("databricks")
        # Extract everything before the first `jobs:` line
        header = raw.split("\njobs:")[0] + "\njobs: {}"
        doc = yaml.safe_load(header)
        assert isinstance(doc, dict)
        assert True in doc or "on" in doc
        assert "name" in doc

    def test_github_deploy_yml_has_expected_jobs(self) -> None:
        jobs = yaml.safe_load(github_deploy_yml("databricks"))["jobs"]
        assert list(jobs) == ["validate", "staging"]
        assert jobs["staging"]["needs"] == "validate"

    def test_github_deploy_prod_yml_header_parses(self) -> None:
        from haute._scaffold import github_deploy_prod_yml

        raw = github_deploy_prod_yml("databricks")
        header = raw.split("\njobs:")[0] + "\njobs: {}"
        doc = yaml.safe_load(header)
        assert isinstance(doc, dict)
        assert "deploy-production:" in raw

    def test_gitlab_ci_yml_parses(self) -> None:
        from haute._scaffold import gitlab_ci_yml

        doc = yaml.safe_load(gitlab_ci_yml("databricks"))
        assert isinstance(doc, dict)
        assert "stages" in doc
        stages = doc["stages"]
        assert "validate" in stages
        assert "staging" in stages

    def test_databricks_secrets(self) -> None:
        from haute._scaffold import azure_devops_yml

        result = azure_devops_yml("databricks")
        assert "$(DATABRICKS_RATING_HOST)" in result
        assert "$(DATABRICKS_RATING_TOKEN)" in result

    def test_aws_ecs_secrets(self) -> None:
        from haute._scaffold import azure_devops_yml

        result = azure_devops_yml("aws-ecs")
        assert "$(AWS_ACCESS_KEY_ID)" in result
        assert "$(DOCKER_USERNAME)" not in result
        assert "$(DATABRICKS_RATING_HOST)" not in result


def _target_secrets(target: str, formatter: str) -> dict[str, str]:
    secrets = TARGETS[target]["secrets"]
    assert isinstance(secrets, list)
    return {secret: formatter.format(secret=secret) for secret in secrets}


def _read_secrets(formatter: str) -> dict[str, str]:
    """The credentials a pipeline is resolved with, as a provider's step is given them."""
    from haute._scaffold import PIPELINE_READ_SECRETS

    return {secret: formatter.format(secret=secret) for secret in PIPELINE_READ_SECRETS}


def _github_trigger(document: dict[object, object]) -> dict[str, object]:
    trigger = document.get(True, document.get("on"))
    assert isinstance(trigger, dict)
    return trigger


def _deploy_trigger_paths(provider: str) -> list[str]:
    if provider == "github":
        push = _github_trigger(yaml.safe_load(github_deploy_yml("databricks")))
        paths = push["push"]["paths"]  # type: ignore[index]
    else:
        document = yaml.safe_load(azure_devops_yml("databricks"))
        paths = document["trigger"]["paths"]["include"]
    assert isinstance(paths, list)
    return paths


@pytest.mark.parametrize("provider", ["github", "azure-devops"])
class TestDeployTriggers:
    """A push to main that changes a release input starts the deploy; GitLab filters no paths."""

    def test_only_folders_a_scaffolded_project_has_start_a_deploy(self, provider: str) -> None:
        # The pipeline folder (its code, config, versioned files and a workbench's form
        # folder) and the test quotes; the root's ignored data/ and a root pipeline's models/
        # never change a release.
        paths = _deploy_trigger_paths(provider)
        folders = [path for path in paths if "." not in path]
        suffix = "/**" if provider == "github" else "/"
        assert folders == [f"rating{suffix}", f"tests/quotes{suffix}"]

    def test_a_dependency_change_starts_a_deploy(self, provider: str) -> None:
        paths = _deploy_trigger_paths(provider)
        assert {"pyproject.toml", "uv.lock"} <= set(paths)


class TestCompleteYamlParity:
    """Complete CI documents preserve their release flow and secret consumers."""

    @pytest.mark.parametrize("target", TARGETS)
    def test_every_complete_generated_document_parses(self, target: str) -> None:
        for document in (
            github_ci_yml(),
            github_deploy_yml(target),
            github_deploy_prod_yml(target),
            gitlab_ci_yml(target),
            azure_devops_yml(target),
        ):
            assert isinstance(yaml.safe_load(document), dict)

    @pytest.mark.parametrize("target", TARGETS)
    def test_github_release_structure(self, target: str) -> None:
        ci = yaml.safe_load(github_ci_yml())
        assert isinstance(ci, dict)
        assert _github_trigger(ci)["pull_request"] == {"branches": ["main"]}
        assert set(ci["jobs"]) == {"lint", "typecheck", "test", "pipeline-validate"}

        deploy = yaml.safe_load(github_deploy_yml(target))
        assert isinstance(deploy, dict)
        assert _github_trigger(deploy)["push"]["branches"] == ["main"]
        assert "workflow_dispatch" in _github_trigger(deploy)
        jobs = deploy["jobs"]
        assert set(jobs) == {"validate", "staging"}
        logs_in = target in _CONTAINER_BASED_TARGETS
        staging_steps = [step.get("name") for step in jobs["staging"]["steps"]]
        assert ("Log in to the registry" in staging_steps) is logs_in

        production = yaml.safe_load(github_deploy_prod_yml(target))
        assert isinstance(production, dict)
        assert "workflow_dispatch" in _github_trigger(production)
        production_steps = [
            step.get("name") for step in production["jobs"]["deploy-production"]["steps"]
        ]
        assert ("Log in to the registry" in production_steps) is (
            logs_in and _builds_in_production(target)
        )

    @pytest.mark.parametrize("target", TARGETS)
    def test_gitlab_release_structure_and_secret_consumers(self, target: str) -> None:
        document = yaml.safe_load(gitlab_ci_yml(target))
        assert isinstance(document, dict)
        assert document["stages"] == ["validate", "staging", "deploy-production"]
        expected = _target_secrets(target, "${secret}")
        for job_name in ("staging", "deploy-production"):
            job = document[job_name]
            variables = dict(job["variables"])
            if job_name == "deploy-production" and target in PROMOTING_TARGETS:
                # The whole history, which holding the release to production's commit needs.
                assert variables.pop("GIT_DEPTH") == "0"
            assert variables == expected
            assert job["rules"] == [{"if": "$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH"}]
        if target in _CONTAINER_BASED_TARGETS:
            # The Docker-in-Docker variables come from the hidden job a deploy that builds
            # extends.
            assert document["staging"]["extends"] == ".docker"
            assert ("extends" in document["deploy-production"]) is _builds_in_production(target)
            assert set(document[".docker"]["variables"]).isdisjoint(expected)
        assert document["deploy-production"]["when"] == "manual"

    @pytest.mark.parametrize("target", TARGETS)
    def test_azure_release_structure_and_secret_consumers(self, target: str) -> None:
        document = yaml.safe_load(azure_devops_yml(target))
        assert isinstance(document, dict)
        assert document["trigger"]["branches"]["include"] == ["main"]
        assert document["pr"]["branches"]["include"] == ["main"]
        stages = {stage["stage"]: stage for stage in document["stages"]}
        assert set(stages) == {"Validate", "Staging", "DeployProduction"}
        assert "refs/heads/main" in stages["Staging"]["condition"]
        assert stages["DeployProduction"]["jobs"][0]["environment"] == "production"
        # A deploy resolves the pipeline, so it holds what that takes beside the target's own.
        deploys = {**_target_secrets(target, "$({secret})"), **_read_secrets("$({secret})")}
        staging_steps = stages["Staging"]["jobs"][0]["strategy"]["runOnce"]["deploy"]["steps"]
        if uses_service_connection(target, "azure-devops"):
            # It signs in to Azure through its service connection and reads no secret of
            # its own (TestAzureDevOpsSignsInThroughAServiceConnection): the check-run step
            # holds the pipeline's token and the deploy what resolving the pipeline takes.
            assert [step["env"] for step in staging_steps if "env" in step] == [
                {"SYSTEM_ACCESSTOKEN": "$(System.AccessToken)"},
                _read_secrets("$({secret})"),
            ]
            return
        expected = _target_secrets(target, "$({secret})")
        logs_in = target in _CONTAINER_BASED_TARGETS
        (deploy_staging,) = [
            step for step in staging_steps if step.get("displayName") == "Deploy staging"
        ]
        assert deploy_staging["env"] == deploys
        secret_steps = []
        if logs_in:
            secret_steps.append("Log in to the registry")
        if target not in BUILD_AND_PUSH_ONLY_TARGETS:
            secret_steps += ["Smoke test", "Impact analysis"]
        for display_name in secret_steps:
            step = next(step for step in staging_steps if step.get("displayName") == display_name)
            assert step["env"] == expected
        production_steps = stages["DeployProduction"]["jobs"][0]["strategy"]["runOnce"]["deploy"][
            "steps"
        ]
        (deploy_production,) = [
            step for step in production_steps if step.get("displayName") == "Deploy production"
        ]
        assert deploy_production["env"] == deploys
        production_names = ["Log in to the registry"] if logs_in else []
        for display_name in production_names:
            production_step = next(
                step for step in production_steps if step.get("displayName") == display_name
            )
            assert production_step["env"] == expected, display_name


# ---------------------------------------------------------------------------
# Structural TOML validation — ensures generated TOML is parseable and has
# expected top-level keys and section structure.
# ---------------------------------------------------------------------------


class TestTomlStructure:
    """Validate that generated TOML is syntactically valid and has required keys."""

    def test_databricks_toml_parses(self) -> None:
        raw = haute_toml("motor", "databricks", "github")
        doc = tomllib.loads(raw)
        assert "project" in doc
        assert doc["project"]["name"] == "motor"
        assert "deploy" in doc
        assert "databricks" in doc["deploy"]

    def test_container_toml_parses(self) -> None:
        raw = haute_toml("motor", "container", "github")
        doc = tomllib.loads(raw)
        assert "deploy" in doc
        assert "container" in doc["deploy"]
        assert "databricks" not in doc["deploy"]

    def test_azure_container_apps_toml_parses(self) -> None:
        raw = haute_toml("motor", "azure-container-apps", "github")
        doc = tomllib.loads(raw)
        assert "container" in doc["deploy"]
        assert "azure-container-apps" in doc["deploy"]

    def test_aws_ecs_toml_parses(self) -> None:
        raw = haute_toml("motor", "aws-ecs", "github")
        doc = tomllib.loads(raw)
        assert "container" in doc["deploy"]
        assert "aws-ecs" in doc["deploy"]

    def test_gcp_run_toml_parses(self) -> None:
        raw = haute_toml("motor", "gcp-run", "github")
        doc = tomllib.loads(raw)
        assert "container" in doc["deploy"]
        assert "gcp-run" in doc["deploy"]

    def test_project_name_in_parsed_toml(self) -> None:
        raw = haute_toml("my_pipeline", "databricks", "github")
        doc = tomllib.loads(raw)
        assert doc["project"]["name"] == "my_pipeline"
        assert doc["deploy"]["model_name"] == "my_pipeline"
        assert doc["deploy"]["endpoint_name"] == "my_pipeline"

    def test_safety_section_in_parsed_toml(self) -> None:
        raw = haute_toml("motor", "databricks", "github")
        doc = tomllib.loads(raw)
        assert "safety" in doc
        # No portfolio sample until one is committed: impact compares the test quotes.
        # BUG-23: the old default named a file under the gitignored data/.
        assert "impact_dataset" not in doc["safety"]
        assert '# impact_dataset = "tests/impact/portfolio_sample.parquet"' in raw

    def test_ci_section_in_parsed_toml(self) -> None:
        raw = haute_toml("motor", "databricks", "github")
        doc = tomllib.loads(raw)
        assert "ci" in doc
        assert "staging" in doc["ci"]


# ---------------------------------------------------------------------------
# Structural Dockerfile validation
# ---------------------------------------------------------------------------


@pytest.mark.usefixtures("released_price_contour")
class TestDockerfileStructure:
    """Validate that generated Dockerfiles have valid structure."""

    def test_dockerfile_has_required_instructions(self) -> None:
        from pathlib import Path

        from haute.deploy._config import DeployConfig, ResolvedDeploy
        from haute.deploy._container import _generate_dockerfile
        from haute.deploy._project_modules import ProjectModules
        from haute.deploy._request_rows import RequestRows
        from haute.graph_utils import PipelineGraph
        from tests._deploy_helpers import artifact_digests, resolved_paths

        config = DeployConfig(pipeline_file=Path("main.py"), model_name="test")
        resolved = ResolvedDeploy(
            config=config,
            **resolved_paths(config),
            full_graph=PipelineGraph(),
            pruned_graph=PipelineGraph(),
            input_node_ids=[],
            output_node_id="out",
            artifacts={},
            input_schema={},
            output_schema={},
            project_modules=ProjectModules(utility=None, unbundled_imports=()),
            request_rows=RequestRows(multi_quote="in_request_order"),
            artifact_digests=artifact_digests({}),
        )
        df = _generate_dockerfile("python:3.11-slim", 8080, resolved)
        lines = df.strip().splitlines()
        instructions = [
            line.split()[0] for line in lines if line.strip() and not line.startswith("#")
        ]
        assert "FROM" in instructions
        assert "COPY" in instructions
        assert "RUN" in instructions
        assert "EXPOSE" in instructions
        assert "CMD" in instructions
        # FROM must be the first instruction
        assert instructions[0] == "FROM"


class TestStarterFiles:
    """starter_pipeline() and starter_test_quote() generate valid content."""

    def test_pipeline_has_name(self) -> None:
        result = starter_pipeline("my_project")
        # Pipeline constructor may span multiple lines (formatter choice),
        # so assert the name appears as a quoted string near the
        # ``haute.Pipeline(`` call rather than on the same line.
        assert "haute.Pipeline(" in result
        assert '"my_project"' in result
        assert "import haute" in result
        assert "import polars" not in result

    def test_pipeline_starts_without_nodes(self) -> None:
        """The starter canvas is blank until the user adds their own nodes."""
        result = starter_pipeline("my_project")
        assert "@pipeline." not in result

    def test_starter_utility_features(self) -> None:
        from haute._scaffold import starter_utility_features, starter_utility_init

        init_result = starter_utility_init()
        assert "utilit" in init_result.lower()

        features_result = starter_utility_features()
        assert "def clean_columns(df: pl.LazyFrame)" in features_result
        assert "def to_date(col_name: str, fmt: str" in features_result
        assert "def years_between(earlier: pl.Expr, later: pl.Expr)" in features_result
        assert "def months_between(earlier: pl.Expr, later: pl.Expr)" in features_result
        assert "def days_between(earlier: pl.Expr, later: pl.Expr)" in features_result
        assert "def postcode_area(col_name: str)" in features_result
        assert "def cols_matching(all_cols: list[str], pattern_fn: Callable" in features_result
        assert "import polars as pl" in features_result
        assert "from __future__ import annotations" in features_result

    def test_test_quote_is_valid_json_array(self) -> None:
        import json

        result = starter_test_quote()
        parsed = json.loads(result)
        assert isinstance(parsed, list)
        assert len(parsed) == 1

    def test_starter_form_is_the_blank_form_s_folder(self, tmp_path: Path) -> None:
        from haute._workbench_config import WorkbenchConfig
        from haute._workbench_folder import form_from_files
        from haute._workbench_form import (
            blank_form,
            quote_details_table,
            render_form,
            transaction_table,
        )

        folder = tmp_path / "rating" / "workbench"
        files = starter_form("motor", folder)
        assert sorted(files) == [
            "form.json",
            "schema/quote_details.json",
            "schema/transaction_details.json",
            "sheets/sheet_1.json",
        ]
        config = WorkbenchConfig(enabled=True, project_root=tmp_path, form="rating/workbench")
        spec, repairs = form_from_files(
            config, {path: text.encode("utf-8") for path, text in files.items()}
        )
        # The files hold no id: read, the sheet takes its file's name and the section its
        # title on it (READ-24); the rest is the blank form.
        assert repairs == ()
        assert render_form(spec) == render_form(blank_form("motor"))
        assert (spec.pages[0].id, spec.pages[0].sections[0].id) == ("sheet_1", "sheet_1/Section 1")
        # Haute's own tables alone, which every form holds.
        assert spec.data_schema.tables == [quote_details_table(), transaction_table()]
        assert all(text.endswith("\n") for text in files.values())


class TestPreCommitHook:
    """pre_commit_hook() generates a valid shell hook."""

    def test_returns_non_empty_string(self) -> None:
        result = pre_commit_hook()
        assert isinstance(result, str)
        assert len(result) > 0

    def test_contains_shebang(self) -> None:
        result = pre_commit_hook()
        assert result.startswith("#!/bin/sh")

    def test_contains_ruff_format(self) -> None:
        result = pre_commit_hook()
        assert "ruff format" in result

    def test_writes_the_fixed_staged_content_back_to_the_index(self) -> None:
        result = pre_commit_hook()
        assert "git update-index --cacheinfo" in result
        assert "git add" not in result
        assert "|| true" not in result

    def test_is_valid_shell(self) -> None:
        checked = subprocess.run(
            [posix_shell(), "-n"], input=pre_commit_hook(), capture_output=True, text=True
        )
        assert checked.returncode == 0, checked.stderr


class TestStarterTest:
    """starter_test() generates a valid starter test file."""

    def test_returns_non_empty_string(self) -> None:
        result = starter_test("my_project")
        assert isinstance(result, str)
        assert len(result) > 0

    def test_contains_test_function(self) -> None:
        result = starter_test("my_project")
        assert "def test_" in result

    def test_contains_pipeline_path_reference(self) -> None:
        result = starter_test("my_project")
        assert "rating" in result
        assert "main.py" in result

    def test_name_substituted(self) -> None:
        result = starter_test("acme_motor")
        assert "acme_motor" in result

    def test_name_with_special_chars(self) -> None:
        result = starter_test("my-project")
        assert "my-project" in result


class TestHauteTomlEdgeCases:
    """Edge cases for haute_toml()."""

    def test_name_with_hyphens(self) -> None:
        raw = haute_toml("my-rating-engine", "databricks", "github")
        doc = tomllib.loads(raw)
        assert doc["project"]["name"] == "my-rating-engine"

    def test_name_with_quotes_escaped(self) -> None:
        raw = haute_toml("it's", "databricks", "github")
        assert "it's" in raw

    def test_all_targets_produce_valid_toml(self) -> None:
        for target in TARGETS:
            raw = haute_toml("motor", target, "github")
            doc = tomllib.loads(raw)
            assert "project" in doc, f"Missing [project] for target={target}"
            assert "deploy" in doc, f"Missing [deploy] for target={target}"

    def test_ci_provider_in_output(self) -> None:
        for ci in ("github", "gitlab", "azure-devops", "none"):
            raw = haute_toml("motor", "databricks", ci)
            doc = tomllib.loads(raw)
            assert doc["ci"]["provider"] == ci


class TestEnvExampleEdgeCases:
    """Edge cases for env_example()."""

    def test_unknown_target_raises_value_error(self) -> None:
        with pytest.raises(ValueError, match="Unknown target"):
            env_example("nonexistent")

    def test_each_target_contains_required_credentials(self) -> None:
        for target, cfg in TARGETS.items():
            result = env_example(target)
            secrets = cfg["secrets"]
            assert isinstance(secrets, list)
            for secret in secrets:
                assert secret in result, f"{secret} missing in env_example({target!r})"

    def test_databricks_has_host_and_token(self) -> None:
        result = env_example("databricks")
        assert "DATABRICKS_HOST" in result
        assert "DATABRICKS_TOKEN" in result

    def test_container_has_registry(self) -> None:
        result = env_example("container")
        assert "DOCKER_USERNAME" in result
        assert "DOCKER_PASSWORD" in result


class TestGithubCiYamlValidation:
    """Structural YAML validation for github_ci_yml()."""

    def test_contains_required_jobs(self) -> None:
        result = github_ci_yml()
        assert "lint:" in result
        assert "typecheck:" in result
        assert "test:" in result

    def test_triggers_on_pr_to_main(self) -> None:
        result = github_ci_yml()
        assert "pull_request:" in result
        assert "branches: [main]" in result

    def test_yaml_parses(self) -> None:
        doc = yaml.safe_load(github_ci_yml())
        assert isinstance(doc, dict)
        assert "jobs" in doc


class TestGitlabCiYamlValidation:
    """Structural YAML validation for gitlab_ci_yml()."""

    def test_contains_required_stages(self) -> None:
        result = gitlab_ci_yml("databricks")
        doc = yaml.safe_load(result)
        stages = doc["stages"]
        assert "validate" in stages
        assert "staging" in stages
        assert "deploy-production" in stages

    def test_secrets_only_in_deploy_jobs(self) -> None:
        result = gitlab_ci_yml("databricks")
        doc = yaml.safe_load(result)
        lint_job = doc["lint"]
        assert "variables" not in lint_job

    def test_yaml_parses(self) -> None:
        for target in TARGETS:
            result = gitlab_ci_yml(target)
            doc = yaml.safe_load(result)
            assert isinstance(doc, dict), f"YAML parse failed for target={target}"


class TestAzureDevopsYamlValidation:
    """Structural YAML validation for azure_devops_yml()."""

    def test_contains_required_stages(self) -> None:
        result = azure_devops_yml("databricks")
        assert "- stage: Validate" in result
        assert "- stage: Staging" in result
        assert "- stage: DeployProduction" in result

    def test_ci_env_var_set(self) -> None:
        result = azure_devops_yml("databricks")
        assert 'CI: "true"' in result

    def test_yaml_header_parses(self) -> None:
        for target in TARGETS:
            raw = azure_devops_yml(target)
            header = raw.split("\nstages:")[0] + "\nstages: []"
            doc = yaml.safe_load(header)
            assert isinstance(doc, dict), f"YAML header parse failed for target={target}"


class TestStarterPipelineContent:
    """starter_pipeline() generates valid pipeline content."""

    def test_contains_pipeline_name(self) -> None:
        result = starter_pipeline("acme_rating")
        # The ``haute.Pipeline(...)`` constructor may be wrapped across
        # multiple lines by the formatter; assert the name appears as a
        # quoted string near the call rather than on the same line.
        assert "haute.Pipeline(" in result
        assert '"acme_rating"' in result

    def test_imports_only_haute(self) -> None:
        result = starter_pipeline("test")
        assert "import haute" in result
        assert "import polars" not in result


class TestOfferedTargets:
    """``haute init`` offers only targets that deploy, or labels them build and push only."""

    def test_offered_targets_are_the_targets_deploy_accepts(self) -> None:
        from haute._scaffold import PROMOTING_TARGETS, SERVICE_UPDATED_TARGETS
        from haute.deploy import _CONTAINER_PLATFORM_TARGETS, _SUPPORTED_TARGETS
        from haute.deploy._config import PROMOTING_TARGETS as PROMOTED_BY_DEPLOY
        from haute.deploy._config import SERVICE_UPDATED_TARGETS as UPDATED_BY_DEPLOY

        assert set(TARGETS) == _SUPPORTED_TARGETS | _CONTAINER_PLATFORM_TARGETS
        # A container platform's service is updated by the deploy, or it is build and push
        # only: the generator and the deploy agree which.
        assert set(SERVICE_UPDATED_TARGETS) == UPDATED_BY_DEPLOY
        assert set(PROMOTING_TARGETS) == PROMOTED_BY_DEPLOY
        assert set(BUILD_AND_PUSH_ONLY_TARGETS) == _CONTAINER_PLATFORM_TARGETS - UPDATED_BY_DEPLOY

    @staticmethod
    def _generated_files(target: str) -> dict[str, str]:
        return {
            "haute.toml": haute_toml("motor", target, "github"),
            ".env.example": env_example(target),
            "deploy.yml": github_deploy_yml(target),
            "deploy-production.yml": github_deploy_prod_yml(target),
            ".gitlab-ci.yml": gitlab_ci_yml(target),
            "azure-pipelines.yml": azure_devops_yml(target),
        }

    @pytest.mark.parametrize("target", BUILD_AND_PUSH_ONLY_TARGETS)
    def test_build_and_push_only_targets_are_labelled_in_every_generated_file(
        self, target: str
    ) -> None:
        label = TARGETS[target]["label"]
        for name, content in self._generated_files(target).items():
            assert f"# Build and push only: for {label}," in content, name
            assert "[deploy.container] names (required)" in content, name
            assert "finishes without updating the service" in content, name
            assert "the deploy output names the image tag" in content, name

    @pytest.mark.parametrize("target", BUILD_AND_PUSH_ONLY_TARGETS)
    def test_build_and_push_only_pipelines_stop_after_the_push(self, target: str) -> None:
        # No service runs the pushed image yet, so a smoke test or impact
        # analysis would check the old service.
        for files in (_ci_files_of(ci, target) for ci in _PROVIDERS):
            assert _staging_commands(*files) == ['uv run haute deploy --endpoint-suffix "-staging"']
        azure = yaml.safe_load(azure_devops_yml(target))
        assert [(stage["stage"], stage.get("dependsOn")) for stage in azure["stages"]] == [
            ("Validate", None),
            ("Staging", "Validate"),
            ("DeployProduction", "Staging"),
        ]
        for content in self._generated_files(target).values():
            assert "haute smoke" not in content.split("# `haute impact` once it does.")[-1]

    @pytest.mark.parametrize("target", ["databricks", "container"])
    def test_end_to_end_pipelines_smoke_test_and_compare_staging(self, target: str) -> None:
        for ci in _PROVIDERS:
            commands = _staging_commands(*_ci_files_of(ci, target))
            assert [command.split()[3] for command in commands][-3:] == [
                "deploy",
                "smoke",
                "impact",
            ], ci

    @pytest.mark.parametrize("target", ["databricks", "container"])
    def test_end_to_end_targets_carry_no_label(self, target: str) -> None:
        for name, content in self._generated_files(target).items():
            assert "Build and push only" not in content, name

    @pytest.mark.parametrize("target", BUILD_AND_PUSH_ONLY_TARGETS)
    def test_the_labelled_files_still_parse(self, target: str) -> None:
        files = self._generated_files(target)
        assert target in tomllib.loads(files["haute.toml"])["deploy"]
        for name in ("deploy.yml", "deploy-production.yml", ".gitlab-ci.yml"):
            assert isinstance(yaml.safe_load(files[name]), dict), name
        assert isinstance(yaml.safe_load(files["azure-pipelines.yml"]), dict)


# Each container-based target's credentials, the registry host `haute ci registry-host`
# prints for it, and the `docker login` user and password its login step must give.
_REGISTRY_LOGINS = {
    "container": (
        {"DOCKER_USERNAME": "robot", "DOCKER_PASSWORD": "docker-secret"},
        "ghcr.io",
        "robot",
        "docker-secret",
    ),
    "aws-ecs": (
        {
            "AWS_ACCESS_KEY_ID": "AKIAEXAMPLE",
            "AWS_SECRET_ACCESS_KEY": "aws-secret",
            "AWS_DEFAULT_REGION": "eu-west-1",
        },
        "123456789012.dkr.ecr.eu-west-1.amazonaws.com",
        "AWS",
        "ecr-password",
    ),
    "azure-container-apps": (
        {"AZURE_CLIENT_ID": "app-id", "AZURE_CLIENT_SECRET": "sp-secret"},
        "pricingregistry.azurecr.io",
        "app-id",
        "sp-secret",
    ),
    "gcp-run": (
        {"GCP_SERVICE_ACCOUNT_KEY": '{\n  "type": "service_account"\n}'},
        "europe-west1-docker.pkg.dev",
        "_json_key",
        '{\n  "type": "service_account"\n}',
    ),
}


def _login_scripts(target: str) -> dict[str, str]:
    """Every registry login script in *target*'s generated CI files, by where it runs.

    Each runs right before the deploy it logs in for: staging's, and production's where
    production builds (``_builds_in_production``).
    """
    scripts: dict[str, str] = {}
    builds = _builds_in_production(target)
    for label, workflow, job, deploy in (
        ("GitHub staging", github_deploy_yml(target), "staging", "Deploy to staging"),
        (
            "GitHub production",
            github_deploy_prod_yml(target),
            "deploy-production",
            "Deploy to production",
        ),
    )[: 2 if builds else 1]:
        steps = yaml.safe_load(workflow)["jobs"][job]["steps"]
        names = [step.get("name") for step in steps]
        assert names[names.index("Log in to the registry") + 1] == deploy, label
        scripts[label] = steps[names.index("Log in to the registry")]["run"]
    gitlab = yaml.safe_load(gitlab_ci_yml(target))
    for job in ("staging", "deploy-production")[: 2 if builds else 1]:
        login, deploy_line, *_ = gitlab[job]["script"]
        assert deploy_line.startswith("uv run haute deploy"), job
        scripts[f"GitLab {job}"] = login
    azure = {stage["stage"]: stage for stage in yaml.safe_load(azure_devops_yml(target))["stages"]}
    staging_steps = azure["Staging"]["jobs"][0]["strategy"]["runOnce"]["deploy"]["steps"]
    production_steps = azure["DeployProduction"]["jobs"][0]["strategy"]["runOnce"]["deploy"][
        "steps"
    ]
    for label, steps, deploy in (
        ("Azure DevOps staging", staging_steps, "Deploy staging"),
        ("Azure DevOps production", production_steps, "Deploy production"),
    )[: 2 if builds else 1]:
        names = [step.get("displayName") for step in steps]
        assert names[names.index("Log in to the registry") + 1] == deploy, label
        login = steps[names.index("Log in to the registry")]
        # A target that signs in to Azure through a service connection logs in with the
        # Azure CLI, in a task under the connection.
        scripts[label] = login["inputs"]["inlineScript"] if "task" in login else login["script"]
    return scripts


def _through_a_connection(target: str, label: str) -> bool:
    """Whether the login *label* names signs in through a service connection."""
    provider = "azure-devops" if label.startswith("Azure DevOps") else "github"
    return uses_service_connection(target, provider)


def _run_login(
    script: str, cwd: Path, host: str, credentials: dict[str, str], *, ecr: str = "ecr-password"
) -> subprocess.CompletedProcess[str]:
    """Run a login *script* with ``uv``, ``uvx`` and ``docker`` as shell functions.

    ``uv`` stands in for ``uv run haute ci registry-host``: a log line, then *host* on the
    last line, as the command prints them. ``uvx`` stands in for the AWS CLI's ``ecr
    get-login-password`` and prints *ecr* (or fails, given ``"FAIL"``); ``docker`` writes
    its arguments, then what it reads, to ``docker.log``, and ``az`` its arguments to
    ``az.log``.
    """
    fakes = (
        "uv() {\n"
        "  [ \"$*\" = 'run haute ci registry-host' ] || return 9\n"
        "  printf '%s\\n' '2026-10-29 12:00:00 [info] process_high_qos_configured'\n"
        f"  printf '%s\\n' '{host}'\n"
        "}\n"
        "uvx() {\n"
        "  [ \"$*\" = '--from awscli>=1.18,<2 aws ecr get-login-password --region eu-west-1' ]"
        " || return 9\n"
        f"  [ '{ecr}' != FAIL ] || return 1\n"
        f"  printf '%s' '{ecr}'\n"
        "}\n"
        "docker() { printf '%s\\n' \"$*\" > docker.log; cat >> docker.log; }\n"
        "az() { printf '%s\\n' \"$*\" > az.log; }\n"
        "rm -f docker.log az.log\n"
    )
    return subprocess.run(
        [posix_shell(), "-c", fakes + script],
        cwd=cwd,
        env={**os.environ, **credentials},
        capture_output=True,
        text=True,
        check=False,
    )


class TestRegistryLogin:
    """A container target's generated deploy jobs log in to its registry before the push
    (BUG-24), with the credential each registry takes."""

    @pytest.mark.parametrize("target", _CONTAINER_BASED_TARGETS)
    def test_every_deploy_logs_in_with_the_targets_credential(
        self, target: str, tmp_path: Path
    ) -> None:
        credentials, host, user, password = _REGISTRY_LOGINS[target]
        scripts = _login_scripts(target)
        # Staging's on each of the three providers, and production's where it builds.
        assert len(scripts) == (6 if _builds_in_production(target) else 3)
        for label, script in scripts.items():
            result = _run_login(script, tmp_path, host, credentials)

            assert result.returncode == 0, (label, result.stderr)
            if _through_a_connection(target, label):
                # The Azure CLI logs in, as the connection's identity: no secret is piped.
                assert (tmp_path / "az.log").read_text() == f"acr login --name {host}\n", label
                assert not (tmp_path / "docker.log").exists(), label
                continue
            log = (tmp_path / "docker.log").read_text(encoding="utf-8")
            assert log == f"login {host} --username {user} --password-stdin\n{password}", label

    @pytest.mark.parametrize("target", _CONTAINER_BASED_TARGETS)
    def test_a_project_without_a_registry_logs_in_to_nothing(
        self, target: str, tmp_path: Path
    ) -> None:
        # A `container` image with no registry stays local, and a platform target's deploy
        # refuses an empty registry with its own message.
        credentials, *_ = _REGISTRY_LOGINS[target]
        for label, script in _login_scripts(target).items():
            result = _run_login(script, tmp_path, "", credentials)

            assert result.returncode == 0, (label, result.stderr)
            assert not (tmp_path / "docker.log").exists(), label
            assert not (tmp_path / "az.log").exists(), label

    def test_an_ecr_password_that_cannot_be_fetched_fails_the_login(self, tmp_path: Path) -> None:
        credentials, host, *_ = _REGISTRY_LOGINS["aws-ecs"]
        for label, script in _login_scripts("aws-ecs").items():
            result = _run_login(script, tmp_path, host, credentials, ecr="FAIL")

            assert result.returncode != 0, label

    @pytest.mark.parametrize("target", _CONTAINER_BASED_TARGETS)
    def test_every_variable_the_login_reads_is_one_of_the_targets_secrets(
        self, target: str
    ) -> None:
        # The login step is given the target's secrets; the AWS CLI also reads the AWS
        # keys from the environment.
        credentials, *_ = _REGISTRY_LOGINS[target]
        assert set(credentials) <= set(ci_secret_names(target, "github"))
        for label, script in _login_scripts(target).items():
            read = set(re.findall(r"\$([A-Z][A-Z0-9_]*)", script))
            if _through_a_connection(target, label):
                assert read == set(), label
                continue
            assert read and read <= set(credentials), label

    def test_a_databricks_project_logs_in_to_no_registry(self) -> None:
        for content in (
            github_deploy_yml("databricks"),
            github_deploy_prod_yml("databricks"),
            gitlab_ci_yml("databricks"),
            azure_devops_yml("databricks"),
        ):
            assert "docker login" not in content
            assert "registry-host" not in content

    @pytest.mark.parametrize("target", _CONTAINER_BASED_TARGETS)
    def test_gitlab_container_deploys_run_where_docker_is(self, target: str) -> None:
        # The job image has no Docker: the deploy jobs extend a hidden job that adds a
        # Docker-in-Docker service and installs the matching Docker CLI before uv.
        document = yaml.safe_load(gitlab_ci_yml(target))
        docker = document[".docker"]
        [service] = docker["services"]
        version = service.removeprefix("docker:").removesuffix("-dind")
        assert re.fullmatch(r"\d+\.\d+\.\d+", version), service
        assert docker["variables"] == {
            "DOCKER_HOST": "tcp://docker:2376",
            "DOCKER_TLS_CERTDIR": "/certs",
            "DOCKER_TLS_VERIFY": "1",
            "DOCKER_CERT_PATH": "/certs/client",
        }
        install, sync = docker["before_script"]
        assert (
            f"https://download.docker.com/linux/static/stable/$(uname -m)/docker-{version}.tgz"
            in install
        )
        assert "-C /usr/local/bin" in install and install.endswith(" docker/docker")
        assert sync == document["default"]["before_script"][0]
        assert document["staging"]["extends"] == ".docker"
        # A production job that releases staging's image builds nothing: no Docker.
        assert ("extends" in document["deploy-production"]) is _builds_in_production(target)
        assert "extends" not in document["lint"]

    def test_gitlab_databricks_deploys_need_no_docker(self) -> None:
        document = yaml.safe_load(gitlab_ci_yml("databricks"))
        assert ".docker" not in document
        assert "extends" not in document["staging"]
        assert "extends" not in document["deploy-production"]


def _git_in(work: Path) -> Any:
    """A runner of git in *work*, with an identity for commits and annotated tags."""

    def git(*arguments: str) -> str:
        return subprocess.run(
            ["git", "-c", "user.email=t@example.com", "-c", "user.name=t", *arguments],
            cwd=work,
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    return git


#: The tag each kind of target's stand-in ``haute ci release-tag`` prints.
_RELEASE_TAGS = {"databricks": "deploy/v7", "container": "deploy/abc1234"}


class TestTagRelease:
    """The production job's Tag release step (``_release_tag_script``): the tag ``haute ci
    release-tag`` prints, tagged and pushed where origin has none, left where it names the
    commit released, refused where it names another (specs/deploy, The release tag). Run in a
    scratch repository with a bare remote and ``uv`` a shell function."""

    @staticmethod
    def _repository(tmp_path: Path) -> tuple[Path, Any]:
        """A repository of two commits, its remote bare and empty."""
        work = tmp_path / "work"
        work.mkdir()
        git = _git_in(work)
        git("init", "-q", "--bare", str(tmp_path / "remote.git"))
        git("init", "-q")
        git("remote", "add", "origin", str(tmp_path / "remote.git"))
        for release in ("first", "second"):
            (work / "release.txt").write_text(release, encoding="utf-8")
            git("add", "release.txt")
            git("commit", "-q", "-m", release)
        return work, git

    @staticmethod
    def _tag(work: Path, target: str, *, fails: bool = False) -> subprocess.CompletedProcess[str]:
        """The step's script under ``set -euo pipefail``, ``uv`` answering ``haute ci
        release-tag`` given the production step's record for a promoting target and nothing
        for one that builds, with a log line and then the tag, as the command prints them."""
        expected = "run haute ci release-tag"
        if target in PROMOTING_TARGETS:
            expected += " released.json"
        answer = (
            "echo 'No release record' >&2; return 1"
            if fails
            else (
                "printf '%s\\n' '2026-12-13 12:00:00 [info] process_high_qos_configured'; "
                f"printf '%s\\n' '{_RELEASE_TAGS[target]}'"
            )
        )
        uv = (
            "uv() {\n"
            f'  [ "$*" = \'{expected}\' ] || {{ echo "uv was run with: $*" >&2; return 9; }}\n'
            f"  {answer}\n"
            "}\n"
        )
        return subprocess.run(
            [posix_shell(), "-c", f"set -euo pipefail\n{uv}{_release_tag_script(target, '')}"],
            cwd=work,
            capture_output=True,
            text=True,
            check=False,
        )

    @staticmethod
    def _remote(git: Any) -> dict[str, str]:
        """Each line origin lists of its tags: the ref, and the object it names."""
        lines = git("ls-remote", "--tags", "origin").splitlines()
        return {line.split("\t")[1]: line.split("\t")[0] for line in lines}

    @pytest.mark.parametrize("target", sorted(_RELEASE_TAGS))
    def test_a_new_tag_is_tagged_and_pushed(self, tmp_path: Path, target: str) -> None:
        work, git = self._repository(tmp_path)
        head = git("rev-parse", "HEAD").strip()

        result = self._tag(work, target)

        assert result.returncode == 0, result.stderr
        assert self._remote(git) == {f"refs/tags/{_RELEASE_TAGS[target]}": head}

    @pytest.mark.parametrize("target", sorted(_RELEASE_TAGS))
    def test_a_tag_naming_the_commit_released_is_left(self, tmp_path: Path, target: str) -> None:
        """A production step run again releases the same commit, whose tag is there."""
        work, git = self._repository(tmp_path)
        assert self._tag(work, target).returncode == 0
        before = self._remote(git)

        again = self._tag(work, target)

        assert again.returncode == 0, again.stderr
        assert f"Release tag {_RELEASE_TAGS[target]} already names" in again.stdout
        assert self._remote(git) == before

    @pytest.mark.parametrize("target", sorted(_RELEASE_TAGS))
    def test_a_tag_naming_another_commit_fails_naming_both(
        self, tmp_path: Path, target: str
    ) -> None:
        work, git = self._repository(tmp_path)
        tag = _RELEASE_TAGS[target]
        earlier = git("rev-parse", "HEAD~1").strip()
        head = git("rev-parse", "HEAD").strip()
        git("tag", tag, earlier)
        git("push", "-q", "origin", tag)

        result = self._tag(work, target)

        assert result.returncode != 0
        assert earlier in result.stderr and head in result.stderr
        assert self._remote(git) == {f"refs/tags/{tag}": earlier}

    def test_an_annotated_tag_is_read_by_the_commit_it_names(self, tmp_path: Path) -> None:
        """Origin lists an annotated tag's own object first and its commit on the peeled
        ``^{}`` line: the commit is the one compared, so a tag on the commit released is left."""
        work, git = self._repository(tmp_path)
        tag = _RELEASE_TAGS["databricks"]
        git("tag", "-a", tag, "-m", "released")
        git("push", "-q", "origin", tag)
        remote = self._remote(git)
        assert remote[f"refs/tags/{tag}"] != git("rev-parse", "HEAD").strip()

        result = self._tag(work, "databricks")

        assert result.returncode == 0, result.stderr
        assert "already names" in result.stdout
        assert self._remote(git) == remote

    def test_an_annotated_tag_on_another_commit_fails(self, tmp_path: Path) -> None:
        work, git = self._repository(tmp_path)
        tag = _RELEASE_TAGS["databricks"]
        earlier = git("rev-parse", "HEAD~1").strip()
        git("tag", "-a", tag, "-m", "released", earlier)
        git("push", "-q", "origin", tag)

        result = self._tag(work, "databricks")

        assert result.returncode != 0
        assert earlier in result.stderr

    @pytest.mark.parametrize("target", sorted(_RELEASE_TAGS))
    def test_a_release_tag_command_that_fails_tags_nothing(
        self, tmp_path: Path, target: str
    ) -> None:
        work, git = self._repository(tmp_path)

        result = self._tag(work, target, fails=True)

        assert result.returncode != 0
        assert self._remote(git) == {}

    def test_a_remote_that_cannot_be_read_tags_nothing(self, tmp_path: Path) -> None:
        """A failed read of origin is not taken for a tag origin lacks."""
        work, git = self._repository(tmp_path)
        git("remote", "set-url", "origin", str(tmp_path / "missing.git"))

        result = self._tag(work, "databricks")

        assert result.returncode != 0
        assert git("tag", "--list") == ""

    def test_every_target_reads_the_tag_from_the_command_and_no_registry(self) -> None:
        for target in TARGETS:
            script = _release_tag_script(target, "")
            record = " released.json" if target in PROMOTING_TARGETS else ""
            assert script.splitlines()[0] == (
                f'TAG="$(uv run haute ci release-tag{record} | tail -n 1)"'
            ), target
            assert "haute status" not in script


class TestDeployJobs:
    """The deploy jobs outlast the wait for their endpoint, staging's with its checks' time,
    and production's tag step is given no secret: it reads no registry."""

    @pytest.mark.parametrize(
        ("target", "staging", "production"),
        [
            ("databricks", 80, 60),
            ("azure-container-apps", 65, 45),
            ("container", 35, 15),
            ("aws-ecs", 15, 15),
        ],
    )
    def test_a_deploy_job_outlasts_the_wait_for_its_endpoint(
        self, target: str, staging: int, production: int
    ) -> None:
        github = yaml.safe_load(github_deploy_yml(target))["jobs"]["staging"]
        release = yaml.safe_load(github_deploy_prod_yml(target))["jobs"]["deploy-production"]
        assert (github["timeout-minutes"], release["timeout-minutes"]) == (staging, production)
        gitlab = yaml.safe_load(gitlab_ci_yml(target))
        assert gitlab["staging"]["timeout"] == f"{staging} minutes"
        assert gitlab["deploy-production"]["timeout"] == f"{production} minutes"
        azure = yaml.safe_load(azure_devops_yml(target))
        jobs = {s["stage"]: s["jobs"][0] for s in azure["stages"]}
        assert jobs["Staging"]["timeoutInMinutes"] == staging
        assert jobs["DeployProduction"]["timeoutInMinutes"] == production

    @pytest.mark.parametrize("target", TARGETS)
    def test_the_tag_step_is_given_no_secret(self, target: str) -> None:
        workflow = yaml.safe_load(github_deploy_prod_yml(target))
        [tag] = [
            step
            for step in workflow["jobs"]["deploy-production"]["steps"]
            if step.get("name") == "Tag release"
        ]
        assert "env" not in tag
        azure = yaml.safe_load(azure_devops_yml(target))
        [production] = [s for s in azure["stages"] if s["stage"] == "DeployProduction"]
        steps = production["jobs"][0]["strategy"]["runOnce"]["deploy"]["steps"]
        checkout = {"checkout": "self", "persistCredentials": True}
        if target in PROMOTING_TARGETS:
            checkout["fetchDepth"] = 0
        assert checkout in steps
        [tag] = [step for step in steps if step.get("displayName") == "Tag release"]
        assert "env" not in tag

    @pytest.mark.parametrize("target", TARGETS)
    def test_impact_reads_the_release_tags_the_production_job_pushes(self, target: str) -> None:
        """DEP-R11: impact's first-deploy record is origin's deploy/ tags, so the staging job
        that runs it can read origin: Azure DevOps keeps the pipeline's token only when asked."""
        azure = yaml.safe_load(azure_devops_yml(target))
        [staging] = [s for s in azure["stages"] if s["stage"] == "Staging"]
        steps = staging["jobs"][0]["strategy"]["runOnce"]["deploy"]["steps"]
        assert [step for step in steps if "checkout" in step] == [
            {"checkout": "self", "persistCredentials": True}
        ]


class TestWorkbenchCiFiles:
    """A workbench project's workflows validate the project and the app's release; on the
    default branch they publish the app's image and roll staging out to it, and roll
    production out by hand: none deploys an endpoint (specs/workbench)."""

    @staticmethod
    def _parsed(ci: str) -> dict[str, Any]:
        return {
            path: yaml.safe_load(text)
            for path, text in workbench_ci_files(
                "azure-container-apps", ci, store="sqlserver"
            ).items()
        }

    _SECRETS = frozenset(ci_secret_names("azure-container-apps", "github"))

    def test_github_publishes_and_stages_on_main_and_promotes_by_hand(self) -> None:
        files = self._parsed("github")
        assert list(files) == [
            ".github/workflows/ci.yml",
            ".github/workflows/release.yml",
            ".github/workflows/release-production.yml",
            ".github/workflows/release-dev.yml",
            ".github/actions/setup/action.yml",
        ]
        checks = files[".github/workflows/ci.yml"]
        steps = checks["jobs"]["pipeline-validate"]["steps"]
        assert [step.get("run") for step in steps[-4:-1]] == [
            "uv run haute lint",
            "uv run haute app build",
            "uv run haute app test",
        ]
        # The packaged app tested again on the store's server engine, in a container of the
        # job's own (WB-08).
        server = checks["jobs"]["app-test-sqlserver"]
        assert server["services"]["store"]["image"] == "mcr.microsoft.com/mssql/server:2022-latest"
        assert [step.get("run") for step in server["steps"][-2:]] == [
            "uv run haute app build",
            "uv run haute app test",
        ]
        assert server["steps"][-1]["env"] == {
            "HAUTE_APP_TEST_URL": "mssql+mssqlpython://localhost:1433/master?TrustServerCertificate=yes",
            "HAUTE_APP_TEST_USER": "sa",
            "HAUTE_APP_TEST_PASSWORD": "Haute-app-test-1!",
        }
        # The test quotes' report is kept whether the build passes or fails.
        assert steps[-1] == {
            "name": "Upload test quotes report",
            "if": "always()",
            "uses": "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9",
            "with": {"name": "test-quotes-report", "path": "test_quotes_report.md"},
        }

        release = files[".github/workflows/release.yml"]
        # PyYAML reads the bare key "on" as True.
        assert release[True]["push"]["branches"] == ["main"]
        publish = release["jobs"]["publish"]
        assert publish["needs"] == "validate"
        # A manual run may pick any branch: only main's commits are published.
        assert publish["if"] == "github.ref == 'refs/heads/main'"
        # One staging rollout at a time, with time for a build, a rollout, a recovery and
        # the impact.
        assert publish["concurrency"] == {
            "group": "haute-app-staging",
            "cancel-in-progress": False,
        }
        assert publish["timeout-minutes"] == 60
        assert set(publish["env"]) == self._SECRETS
        steps = publish["steps"]
        assert any(step.get("name") == "Log in to the registry" for step in steps)
        staged, measured, kept = steps[-3:]
        assert "uv run haute app build --push" in staged["run"]
        assert 'uv run haute app rollout staging --image "$image"' in staged["run"]
        # The impact runs once staging is rolled out, and its report is kept whatever happens.
        assert measured["run"] == "uv run haute app impact"
        assert kept["if"] == "always()"
        assert kept["uses"] == "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9"
        assert kept["with"] == {"name": "impact-report", "path": "impact_report.md"}

        production = files[".github/workflows/release-production.yml"]
        assert set(production[True]) == {"workflow_dispatch"}
        assert production["concurrency"] == {"group": "haute-app-prod", "cancel-in-progress": False}
        # The commit given is held to main by a job holding no secret, before production's
        # secrets meet any of its code (confirmation round of the second branch review,
        # X3-2's sibling): the production job checks out what verify handed it, never the input.
        verify = production["jobs"]["verify"]
        assert verify["if"] == "github.ref == 'refs/heads/main'"
        assert verify["permissions"] == {"contents": "read"}
        assert "env" not in verify
        (check,) = verify["steps"]
        assert check["shell"] == "python3 {0}"
        assert check["env"] == {
            "GITHUB_TOKEN": "${{ github.token }}",
            "COMMIT": "${{ inputs.commit }}",
        }
        assert check["run"] == _GITHUB_ROLLOUT_VERIFY_SCRIPT
        assert verify["outputs"] == {"commit": "${{ steps.commit.outputs.commit }}"}
        job = production["jobs"]["production"]
        assert job["needs"] == "verify"
        assert job["if"] == "github.ref == 'refs/heads/main'"
        assert job["timeout-minutes"] == 45
        assert job["steps"][0]["with"]["ref"] == "${{ needs.verify.outputs.commit }}"
        assert job["steps"][-1]["run"] == "uv run haute app rollout prod --from staging"
        assert set(job["env"]) == self._SECRETS

    def test_the_validate_jobs_keep_the_report_the_build_writes(self) -> None:
        from haute._scaffold import _TEST_QUOTES_REPORT
        from haute._workbench_test_quotes import REPORT_FILE

        assert _TEST_QUOTES_REPORT == REPORT_FILE

    def test_gitlab_publishes_and_stages_on_main_and_promotes_by_hand(self) -> None:
        pipeline = self._parsed("gitlab")[".gitlab-ci.yml"]
        assert pipeline["stages"] == ["validate", "dev", "publish", "production"]
        assert pipeline["lint"]["script"][-2:] == [
            "uv run haute app build",
            "uv run haute app test",
        ]
        server = pipeline["app-test-sqlserver"]
        assert server["stage"] == "validate"
        assert server["services"][0]["alias"] == "store"
        assert server["variables"]["HAUTE_APP_TEST_URL"].startswith("mssql+mssqlpython://store:")
        assert server["script"][-2:] == ["uv run haute app build", "uv run haute app test"]
        assert pipeline["lint"]["artifacts"] == {
            "when": "always",
            "paths": ["test_quotes_report.md"],
        }
        # Validation names no registry credential: only the rollout jobs do.
        assert "variables" not in pipeline["lint"]
        publish = pipeline["publish"]
        assert publish["extends"] == ".docker"
        assert publish["resource_group"] == "haute-app-staging"
        assert publish["timeout"] == "60 minutes"
        assert publish["rules"] == [{"if": "$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH"}]
        assert set(publish["variables"]) == self._SECRETS
        assert "haute ci registry-host" in publish["script"][0]
        assert 'uv run haute app rollout staging --image "$image"' in publish["script"][1]
        assert publish["script"][2:] == ["uv run haute app impact"]
        assert publish["artifacts"] == {"when": "always", "paths": ["impact_report.md"]}
        production = pipeline["deploy-production"]
        assert production["when"] == "manual"
        assert production["allow_failure"] is False
        assert production["resource_group"] == "haute-app-prod"
        assert production["script"] == ["uv run haute app rollout prod --from staging"]
        assert set(production["variables"]) == self._SECRETS

    def test_azure_devops_publishes_and_stages_on_main_and_promotes_by_hand(self) -> None:
        pipeline = self._parsed("azure-devops")["azure-pipelines.yml"]
        # One deployment of an environment at a time, under its exclusive lock.
        assert pipeline["lockBehavior"] == "sequential"
        stages = {stage["stage"]: stage for stage in _azure_stages(pipeline)}
        assert list(stages) == ["Validate", "Publish", "DeployProduction", "DeployDev"]
        jobs = {job["job"]: job for job in stages["Validate"]["jobs"]}
        validate = jobs["pipeline_validate"]["steps"]
        assert [step["script"] for step in validate[-3:-1]] == [
            "uv run haute app build",
            "uv run haute app test",
        ]
        server = jobs["app_test_sqlserver"]
        assert server["services"] == {"store": "store"}
        assert pipeline["resources"]["containers"][0]["image"].startswith("mcr.microsoft.com/mssql")
        assert server["steps"][-1]["script"] == "uv run haute app test"
        assert validate[-1] == {
            "publish": "test_quotes_report.md",
            "artifact": "test-quotes-report",
            "condition": "succeededOrFailed()",
        }
        publish = stages["Publish"]
        assert "refs/heads/main" in publish["condition"]
        job = publish["jobs"][0]
        assert job["environment"] == "staging"
        steps = job["strategy"]["runOnce"]["deploy"]["steps"]
        published, staged, measured, kept = steps[-4:]
        # Each a task of its own under the service connection, holding no secret of the
        # host's. The publish builds the release, so it holds what resolving the pipeline takes.
        for step in (published, staged, measured):
            assert step["task"] == "AzureCLI@2"
            assert step["inputs"]["azureSubscription"] == "haute-azure"
        assert published["env"] == _read_secrets("$({secret})")
        assert "env" not in staged and "env" not in measured
        assert "variables" not in publish
        script = published["inputs"]["inlineScript"]
        assert script.splitlines()[-1] == "uv run haute app build --push | tee publish.log"
        script = staged["inputs"]["inlineScript"]
        assert script.splitlines()[-1] == 'uv run haute app rollout staging --image "$image"'
        assert measured["inputs"]["inlineScript"].splitlines()[-1] == "uv run haute app impact"
        assert kept == {
            "publish": "impact_report.md",
            "artifact": "impact-report",
            "condition": "succeededOrFailed()",
        }
        production = stages["DeployProduction"]
        # Manual whatever approvals the environment has, and on main alone. It names no
        # dependsOn: Azure DevOps refuses the whole pipeline when a stage started by hand
        # has one ("Manually triggered stages cannot have dependencies").
        assert production["trigger"] == "manual"
        assert "dependsOn" not in production
        assert production["condition"] == "eq(variables['Build.SourceBranch'], 'refs/heads/main')"
        job = production["jobs"][0]
        assert job["environment"] == "production"
        steps = job["strategy"]["runOnce"]["deploy"]["steps"]
        promoted = steps[-1]
        assert promoted["task"] == "AzureCLI@2" and "env" not in promoted
        assert promoted["inputs"]["azureSubscription"] == "haute-azure"
        assert promoted["inputs"]["inlineScript"].splitlines()[-1] == (
            "uv run haute app rollout prod --from staging"
        )
        assert "variables" not in production

    @pytest.mark.parametrize("fails", [False, True], ids=["published", "publish-fails"])
    def test_the_staging_step_rolls_out_the_digest_the_publish_prints_last(
        self, tmp_path: Path, fails: bool
    ) -> None:
        """Run the generated step's shell with a stand-in ``uv``: the rollout gets the last
        line the publish printed, and a publish that fails rolls nothing out."""
        from haute._scaffold import _publish_and_stage_script

        digest = "acr.example.io/motor@sha256:" + "a" * 64
        fake_uv = (
            "uv() {\n"
            '  if [ "$*" = "run haute app build --push" ]; then\n'
            "    printf '%s\\n' '  ✓ Image pushed: acr.example.io/motor:abc1234'\n"
            f"    printf '%s\\n' '{digest}'\n"
            f"    return {1 if fails else 0}\n"
            "  fi\n"
            "  printf '%s\\n' \"$*\" > rollout.log\n"
            "}\n"
        )
        result = subprocess.run(
            [posix_shell(), "-c", fake_uv + _publish_and_stage_script("")],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
        )
        if fails:
            assert result.returncode != 0
            assert not (tmp_path / "rollout.log").exists()
            return
        assert result.returncode == 0, result.stderr
        assert (tmp_path / "rollout.log").read_text().strip() == (
            f"run haute app rollout staging --image {digest}"
        )
        # The publish's own lines are shown as it runs.
        assert "Image pushed" in result.stdout

    @pytest.mark.parametrize("ci", ["github", "gitlab", "azure-devops"])
    def test_no_step_deploys_an_endpoint(self, ci: str) -> None:
        text = "".join(workbench_ci_files("azure-container-apps", ci, store="sqlserver").values())
        for endpoint in ("haute deploy", "haute smoke", "haute impact", "--endpoint-suffix"):
            assert endpoint not in text

    @pytest.mark.parametrize("ci", ["github", "gitlab", "azure-devops"])
    def test_the_automated_set_validates_with_the_dry_run_deploy(self, ci: str) -> None:
        text = "".join(ci_files("databricks", ci).values())
        assert "uv run haute deploy --dry-run" in text
        assert "haute app build" not in text
        # Staging is locked as the workbench's is (TestAzureDevOpsStagingIsOneLockedDeployment).
        assert ("lockBehavior: sequential" in text) is (ci == "azure-devops")


def _azure_stages(pipeline: str | dict[str, Any]) -> list[dict[str, Any]]:
    """The stages of an Azure DevOps pipeline, a stage a template expression inserts (the dev
    stage, ``${{ if eq(parameters.deployToDev, true) }}``) read as if the expression held."""
    document = yaml.safe_load(pipeline) if isinstance(pipeline, str) else pipeline
    stages: list[dict[str, Any]] = []
    for item in document["stages"]:
        if "stage" in item:
            stages.append(item)
            continue
        [(expression, inserted)] = item.items()
        assert expression.startswith("${{ if "), expression
        stages.extend(inserted)
    return stages


def _azure_cli_scripts(pipeline: str) -> dict[str, str]:
    """Each ``AzureCLI@2`` step's script in an Azure DevOps pipeline, by its display name,
    every one checked to run bash inline."""
    scripts: dict[str, str] = {}
    for stage in _azure_stages(pipeline):
        for job in stage["jobs"]:
            steps = job.get("steps") or job["strategy"]["runOnce"]["deploy"]["steps"]
            for step in steps:
                if step.get("task") != "AzureCLI@2":
                    continue
                inputs = step["inputs"]
                assert (inputs["scriptType"], inputs["scriptLocation"]) == ("bash", "inlineScript")
                scripts[step["displayName"]] = inputs["inlineScript"]
    return scripts


_DIGEST = "pricing.azurecr.io/motor@sha256:" + "a" * 64


def _run_azure_cli_step(
    script: str, cwd: Path, *, registry: str = "pricing.azurecr.io", subscription: str = "sub-1"
) -> subprocess.CompletedProcess[str]:
    """Run an ``AzureCLI@2`` step's *script* with ``az`` and ``uv`` as shell functions.

    ``az`` writes its arguments to ``az.log`` and answers ``account show`` with
    *subscription*, failing when it is empty. ``uv`` answers ``haute ci registry-host`` with
    a log line and then *registry*, as the command prints them; any other ``haute`` command
    it writes to ``haute.log`` with the subscription it was given, and the publish prints its
    digest last.
    """
    fakes = (
        "az() {\n"
        "  printf '%s\\n' \"$*\" >> az.log\n"
        '  if [ "$1" = account ]; then\n'
        f"    [ -n '{subscription}' ] || return 1\n"
        f"    printf '%s\\n' '{subscription}'\n"
        "  fi\n"
        "}\n"
        "uv() {\n"
        "  if [ \"$*\" = 'run haute ci registry-host' ]; then\n"
        "    printf '%s\\n' '2026-10-29 12:00:00 [info] process_high_qos_configured'\n"
        f"    printf '%s\\n' '{registry}'\n"
        "    return 0\n"
        "  fi\n"
        '  printf \'%s|%s\\n\' "$*" "$AZURE_SUBSCRIPTION_ID" >> haute.log\n'
        "  if [ \"$*\" = 'run haute app build --push' ]; then\n"
        "    printf '%s\\n' '  Image pushed: pricing.azurecr.io/motor:abc1234'\n"
        f"    printf '%s\\n' '{_DIGEST}'\n"
        "  fi\n"
        "}\n"
    )
    environment = {k: v for k, v in os.environ.items() if k != "AZURE_SUBSCRIPTION_ID"}
    return subprocess.run(
        [posix_shell(), "-c", fakes + script],
        cwd=cwd,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )


class TestAzureDevOpsSignsInThroughAServiceConnection:
    """On Azure DevOps a pipeline that signs in to Azure holds no secret: each step that
    reaches Azure is an ``AzureCLI@2`` task under ``[ci] service_connection``
    (specs/workbench, specs/pipeline-config)."""

    @staticmethod
    def _workbench(connection: str = "pricing azure (prod)") -> str:
        files = workbench_ci_files(
            "azure-container-apps", "azure-devops", store="sqlserver", service_connection=connection
        )
        return files["azure-pipelines.yml"]

    def test_only_azure_container_apps_on_azure_devops_signs_in_through_one(self) -> None:
        for ci in ("github", "gitlab", "azure-devops", "none"):
            for target in TARGETS:
                connected = (target, ci) == ("azure-container-apps", "azure-devops")
                assert uses_service_connection(target, ci) is connected, (target, ci)
                assert (ci_secret_names(target, ci) == []) is connected, (target, ci)

    def test_a_name_that_is_not_text_is_refused_saying_what_it_is(self) -> None:
        from haute._scaffold import runner_problem, service_connection_problem

        assert runner_problem(5) == "is 5: a runner's name must be a string"
        assert (
            service_connection_problem(["haute-azure"])
            == "is ['haute-azure']: a service connection's name must be a string"
        )

    def test_a_host_without_a_service_connection_has_no_azure_devops_app_pipeline(self) -> None:
        from haute._scaffold import _azure_devops_app_yml

        with pytest.raises(ValueError, match="Azure DevOps has no sign-in for the app host"):
            _azure_devops_app_yml("databricks", None, "haute-azure", "haute-azure-dev")

    def test_every_step_that_reaches_azure_is_a_task_under_the_connection(self) -> None:
        text = self._workbench()
        tasks = [
            step
            for stage in _azure_stages(text)
            for job in stage["jobs"]
            for step in job.get("steps") or job["strategy"]["runOnce"]["deploy"]["steps"]
            if "task" in step and step["task"].startswith("AzureCLI")
        ]

        assert [task["displayName"] for task in tasks] == [
            "Publish the app's image",
            "Roll staging out",
            "Compare staging with production on saved quotes",
            "Roll production out",
            "Publish the branch's image",
            "Roll dev out",
        ]
        # The dev stage's under its own (specs/workbench, The dev app).
        assert [task["inputs"]["azureSubscription"] for task in tasks] == [
            *["pricing azure (prod)"] * 4,
            *["haute-azure-dev"] * 2,
        ]
        # And no other step reaches Azure: every step of every job is walked, so a plain
        # script that called the Azure CLI or a Haute command that signs in would be found.
        for stage in _azure_stages(text):
            for job in stage["jobs"]:
                for step in job.get("steps") or job["strategy"]["runOnce"]["deploy"]["steps"]:
                    script = str(step.get("script") or step.get("bash") or "")
                    for reaching in ("az ", "app build --push", "app rollout", "app impact"):
                        assert reaching not in script, (step.get("displayName"), reaching)
        # No secret of the host's reaches the pipeline: no group, no secret variable and no
        # login with one. The two publishes alone hold an env, what resolving the pipeline takes.
        for held in ("haute-credentials", "AZURE_CLIENT", "AZURE_TENANT", "docker login"):
            assert held not in text.split("# ── Publish")[1], held
        assert [task["displayName"] for task in tasks if "env" in task] == [
            "Publish the app's image",
            "Publish the branch's image",
        ]

    def test_the_publish_logs_in_with_the_registrys_whole_login_server(
        self, tmp_path: Path
    ) -> None:
        """The Azure CLI reads the registry's name from its login server, which is not
        always the host's first label: a registry with a domain name label is one."""
        publish = _azure_cli_scripts(self._workbench())["Publish the app's image"]
        for folder, registry in (
            ("plain", "pricing.azurecr.io"),
            ("dnl", "pricing-a1b2c3.azurecr.io"),
        ):
            cwd = tmp_path / folder
            cwd.mkdir()

            result = _run_azure_cli_step(publish, cwd, registry=registry)

            assert result.returncode == 0, result.stderr
            assert (cwd / "az.log").read_text() == f"acr login --name {registry}\n"
            assert (cwd / "haute.log").read_text() == "run haute app build --push|\n"
            assert (cwd / "publish.log").read_text().splitlines()[-1] == _DIGEST
            assert "Image pushed" in result.stdout

    def test_the_rollout_gets_the_digest_published_and_the_connections_subscription(
        self, tmp_path: Path
    ) -> None:
        scripts = _azure_cli_scripts(self._workbench())
        assert _run_azure_cli_step(scripts["Publish the app's image"], tmp_path).returncode == 0
        (tmp_path / "haute.log").unlink()
        (tmp_path / "az.log").unlink()

        result = _run_azure_cli_step(scripts["Roll staging out"], tmp_path)

        assert result.returncode == 0, result.stderr
        assert (tmp_path / "az.log").read_text() == "account show --query id --output tsv\n"
        assert (tmp_path / "haute.log").read_text() == (
            f"run haute app rollout staging --image {_DIGEST}|sub-1\n"
        )

    @pytest.mark.parametrize(
        ("step", "command"),
        [
            ("Compare staging with production on saved quotes", "run haute app impact"),
            ("Roll production out", "run haute app rollout prod --from staging"),
        ],
    )
    def test_the_impact_and_production_get_the_connections_subscription(
        self, tmp_path: Path, step: str, command: str
    ) -> None:
        result = _run_azure_cli_step(_azure_cli_scripts(self._workbench())[step], tmp_path)

        assert result.returncode == 0, result.stderr
        assert (tmp_path / "haute.log").read_text() == f"{command}|sub-1\n"

    @pytest.mark.parametrize(
        "step",
        [
            "Roll staging out",
            "Compare staging with production on saved quotes",
            "Roll production out",
        ],
    )
    def test_a_subscription_az_cannot_read_fails_the_step_before_haute_runs(
        self, tmp_path: Path, step: str
    ) -> None:
        (tmp_path / "publish.log").write_text(f"{_DIGEST}\n")

        result = _run_azure_cli_step(
            _azure_cli_scripts(self._workbench())[step], tmp_path, subscription=""
        )

        assert result.returncode != 0
        assert not (tmp_path / "haute.log").exists()

    def test_a_publish_that_fails_fails_its_step(self, tmp_path: Path) -> None:
        publish = _azure_cli_scripts(self._workbench())["Publish the app's image"]
        failing = publish.replace("uv run haute app build --push", "false")
        assert failing != publish

        assert _run_azure_cli_step(failing, tmp_path).returncode != 0

    def test_an_automated_deploy_to_azure_logs_in_through_the_connection(
        self, tmp_path: Path
    ) -> None:
        text = azure_devops_yml("azure-container-apps", service_connection="pricing-azure")
        stages = {stage["stage"]: stage for stage in yaml.safe_load(text)["stages"]}
        staging = stages["Staging"]["jobs"][0]["strategy"]["runOnce"]["deploy"]["steps"]
        production = stages["DeployProduction"]["jobs"][0]["strategy"]["runOnce"]["deploy"]["steps"]

        for stage in stages.values():
            assert "variables" not in stage
        names = [step.get("displayName") for step in staging]
        login = staging[names.index("Log in to the registry")]
        assert login["task"] == "AzureCLI@2"
        assert login["inputs"]["azureSubscription"] == "pricing-azure"
        # The deploy updates the container app, so it is a task signed in through the
        # connection, given the subscription the connection signs in to.
        deploy = staging[names.index("Log in to the registry") + 1]
        assert deploy["task"] == "AzureCLI@2"
        assert deploy["inputs"]["azureSubscription"] == "pricing-azure"
        script = deploy["inputs"]["inlineScript"].splitlines()
        assert script[-1] == 'uv run haute deploy --endpoint-suffix "-staging" --record staged.json'
        assert "export AZURE_SUBSCRIPTION_ID" in script
        # No secret of Azure's: what resolving the pipeline takes, and nothing else.
        assert deploy["env"] == _read_secrets("$({secret})")
        # Production releases the image staging runs: a task under the connection that
        # builds and resolves nothing, so no registry login before it and no secret in it.
        names = [step.get("displayName") for step in production]
        assert "Log in to the registry" not in names
        release = production[names.index("Deploy production")]
        assert release["task"] == "AzureCLI@2"
        assert release["inputs"]["azureSubscription"] == "pricing-azure"
        script = release["inputs"]["inlineScript"].splitlines()
        assert script[-1] == (
            "uv run haute deploy --from-staging "
            "$(Pipeline.Workspace)/checked-release/checked.json --record released.json"
        )
        assert "export AZURE_SUBSCRIPTION_ID" in script
        assert "env" not in release
        # The smoke test and the impact analysis read each app's address from Azure.
        for display_name, command in (
            ("Smoke test", "uv run haute smoke --staged staged.json --record smoked.json"),
            ("Impact analysis", "uv run haute impact --staged smoked.json --record checked.json"),
        ):
            (task,) = [step for step in staging if step.get("displayName") == display_name]
            assert task["task"] == "AzureCLI@2" and "env" not in task
            assert task["inputs"]["azureSubscription"] == "pricing-azure"
            assert task["inputs"]["inlineScript"].splitlines()[-1] == command
        for held in ("haute-credentials", "AZURE_CLIENT", "docker login"):
            assert held not in text
        result = _run_azure_cli_step(_azure_cli_scripts(text)["Log in to the registry"], tmp_path)
        assert result.returncode == 0, result.stderr
        assert (tmp_path / "az.log").read_text() == "acr login --name pricing.azurecr.io\n"

    @pytest.mark.parametrize("target", sorted(set(TARGETS) - {"azure-container-apps"}))
    def test_every_other_target_keeps_its_variable_group_and_names_no_connection(
        self, target: str
    ) -> None:
        text = azure_devops_yml(target, service_connection="pricing-azure")

        assert "haute-credentials" in text
        assert "AzureCLI@2" not in text and "pricing-azure" not in text
        # The connection is not read there, so one a pipeline could not name is no refusal.
        assert azure_devops_yml(target, service_connection="") == text

    @pytest.mark.parametrize(
        "name", ["", "two\nlines", 'quo"ted', "back\\slash", " led", "x" * 101]
    )
    def test_a_connection_the_pipeline_cannot_name_is_refused(self, name: str) -> None:
        with pytest.raises(ValueError, match="service connection"):
            workbench_ci_files(
                "azure-container-apps", "azure-devops", store=None, service_connection=name
            )
        with pytest.raises(ValueError, match="service connection"):
            ci_files("azure-container-apps", "azure-devops", service_connection=name)

    @pytest.mark.parametrize("name", ["true", "001", "1e3", "null", "Azure (pricing) 1.2_a-b"])
    def test_a_name_yaml_would_read_as_another_type_stays_a_string(self, name: str) -> None:
        text = workbench_ci_files(
            "azure-container-apps",
            "azure-devops",
            store="sqlserver",
            service_connection=name,
            dev_service_connection=name,
        )["azure-pipelines.yml"]

        tasks = [
            step
            for stage in _azure_stages(text)
            for job in stage["jobs"]
            for step in job.get("steps") or job["strategy"]["runOnce"]["deploy"]["steps"]
            if step.get("task") == "AzureCLI@2"
        ]
        assert tasks and {task["inputs"]["azureSubscription"] for task in tasks} == {name}

    @pytest.mark.parametrize("ci", ["github", "gitlab"])
    def test_other_providers_read_no_connection(self, ci: str) -> None:
        named = workbench_ci_files(
            "azure-container-apps", ci, store="sqlserver", service_connection=""
        )

        assert named == workbench_ci_files("azure-container-apps", ci, store="sqlserver")

    def test_haute_toml_names_the_connection_only_where_the_pipeline_signs_in_through_it(
        self,
    ) -> None:
        workbench = tomllib.loads(
            workbench_haute_toml(
                "motor", "azure-devops", host="azure-container-apps", store="sqlserver"
            )
        )
        automated = tomllib.loads(haute_toml("motor", "azure-container-apps", "azure-devops"))

        # And the dev stage's own, kept apart from it (specs/workbench, The dev app).
        assert workbench["ci"] == {
            "provider": "azure-devops",
            "service_connection": "haute-azure",
            "dev": {"service_connection": "haute-azure-dev"},
        }
        assert automated["ci"]["service_connection"] == "haute-azure"
        assert "dev" not in automated["ci"]
        for ci in ("github", "gitlab", "none"):
            written = tomllib.loads(
                workbench_haute_toml("motor", ci, host="azure-container-apps", store="sqlserver")
            )
            assert written["ci"] == {"provider": ci}
        for target in sorted(set(TARGETS) - {"azure-container-apps"}):
            assert "service_connection" not in haute_toml("motor", target, "azure-devops")

    def test_env_example_holds_no_credentials_where_ci_reads_none(self) -> None:
        text = app_env_example("azure-container-apps", ["HAUTE_DEV_PASSWORD"], ci="azure-devops")

        assert "AZURE_" not in text
        assert "[ci] service_connection" in text
        # The analyst's own sign-ins are still named.
        assert "HAUTE_DEV_PASSWORD=" in text
        for line in text.splitlines():
            assert not line or line.startswith("#") or line.endswith("="), line
        assert "AZURE_CLIENT_SECRET=" in app_env_example("azure-container-apps", ci="github")
        assert "AZURE_" not in env_example("azure-container-apps", ci="azure-devops")
        assert "AZURE_CLIENT_SECRET=" in env_example("azure-container-apps", ci="gitlab")


_HOST = "azure-container-apps"
_HOST_SECRETS = ci_secret_names(_HOST, "github")
_DEV_SECRETS = [f"DEV_{name}" for name in _HOST_SECRETS]


def _dev_files(ci: str, **options: Any) -> dict[str, str]:
    return workbench_ci_files(_HOST, ci, store="sqlserver", **options)


def _run_dev_script(
    script: str, cwd: Path, environment: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    """Run a dev job's *script* with ``uv`` and ``docker`` as shell functions, in an environment
    of *environment* alone besides ``PATH``.

    ``uv`` answers ``haute ci registry-host`` with a log line and the registry, as the command
    prints them, and writes any other command to ``haute.log`` with the client id it was given,
    the publish printing its digest last; ``docker`` writes its arguments, then what it reads,
    to ``docker.log``.
    """
    fakes = (
        "uv() {\n"
        "  if [ \"$*\" = 'run haute ci registry-host' ]; then\n"
        "    printf '%s\\n' '2026-10-29 12:00:00 [info] process_high_qos_configured'\n"
        "    printf '%s\\n' 'pricing.azurecr.io'\n"
        "    return 0\n"
        "  fi\n"
        '  printf \'%s|%s\\n\' "$*" "$AZURE_CLIENT_ID" >> haute.log\n'
        "  if [ \"$*\" = 'run haute app build --push' ]; then\n"
        f"    printf '%s\\n' '{_DIGEST}'\n"
        "  fi\n"
        "}\n"
        "docker() { printf '%s\\n' \"$*\" > docker.log; cat >> docker.log; }\n"
    )
    return subprocess.run(
        [posix_shell(), "-c", fakes + script],
        cwd=cwd,
        env={"PATH": os.environ["PATH"], **environment},
        capture_output=True,
        text=True,
        check=False,
    )


def _gitlab_jobs_in(pipeline: dict[str, Any], *, source: str, branch: str) -> set[str]:
    """The jobs a GitLab pipeline of *source* on *branch* holds, the default branch ``main``,
    found by evaluating each job's rules as GitLab does: the first rule whose ``if`` holds
    decides, and a job none holds is left out. Only the conditions the generated files use are
    read; any other is refused, so a new one is never taken for false."""
    known = {
        '$CI_PIPELINE_SOURCE == "merge_request_event"': source == "merge_request_event",
        '$CI_PIPELINE_SOURCE == "web"': source == "web",
        # A merge request's pipeline names no branch of its own.
        "$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH": source != "merge_request_event"
        and branch == "main",
    }
    held: set[str] = set()
    for name, job in pipeline.items():
        if name.startswith(".") or not isinstance(job, dict) or "script" not in job:
            continue
        for rule in job["rules"]:
            assert rule["if"] in known, (name, rule["if"])
            if known[rule["if"]]:
                if rule.get("when") != "never":
                    held.add(name)
                break
    return held


class TestTheDevStage:
    """The workbench's workflows always hold a dev stage, run by hand on any branch, rolling the
    dev app out to that branch's image signed in with its own credentials, and failing where
    the project has no dev app set up (specs/workbench, The dev app)."""

    def test_init_writes_the_dev_app_empty_and_on_azure_devops_its_connection(self) -> None:
        for ci in ("github", "gitlab", "azure-devops", "none"):
            written = tomllib.loads(
                workbench_haute_toml("motor", ci, host=_HOST, store="sqlserver")
            )
            apps = written["workbench"]["app"]
            assert [name for name in apps if name != "host"] == ["dev", "staging", "prod"]
            for name in ("dev", "staging", "prod"):
                assert apps[name] == {"resource_group": "", "container_app": ""}
            dev = written["ci"].get("dev")
            assert dev == (
                {"service_connection": "haute-azure-dev"} if ci == "azure-devops" else None
            )

    def test_an_automated_project_has_no_dev_stage(self) -> None:
        for ci in ("github", "gitlab", "azure-devops"):
            for text in ci_files("azure-container-apps", ci).values():
                for held in ("release-dev", "deploy-dev", "DeployDev", "DEV_", "deployToDev"):
                    assert held not in text, (ci, held)

    def test_github_runs_it_by_hand_on_the_branch_chosen(self) -> None:
        files = _dev_files("github")
        assert ".github/workflows/release-dev.yml" in files
        dev = yaml.safe_load(files[".github/workflows/release-dev.yml"])

        # PyYAML reads the bare key "on" as True.
        assert dev[True] == {"workflow_dispatch": None}
        assert dev["concurrency"] == {"group": "haute-app-dev", "cancel-in-progress": False}
        [(name, job)] = dev["jobs"].items()
        assert name == "dev"
        # No check to wait on and no branch it is held to.
        assert "needs" not in job and "if" not in job
        assert job["timeout-minutes"] == 60
        assert job["env"] == {name: f"${{{{ secrets.DEV_{name} }}}}" for name in _HOST_SECRETS}
        names = [step.get("name") for step in job["steps"]]
        assert names[-2:] == ["Log in to the registry", "Publish the app's image and roll dev out"]
        # No other workflow reads the dev stage's secrets.
        for path, text in files.items():
            if path != ".github/workflows/release-dev.yml":
                assert "DEV_" not in text, path

    def test_gitlabs_job_is_manual_waits_on_nothing_and_holds_up_nothing(self) -> None:
        pipeline = yaml.safe_load(_dev_files("gitlab")[".gitlab-ci.yml"])

        assert pipeline["stages"] == ["validate", "dev", "publish", "production"]
        dev = pipeline["deploy-dev"]
        assert dev["extends"] == ".docker"
        assert dev["stage"] == "dev"
        assert dev["needs"] == []
        assert dev["resource_group"] == "haute-app-dev"
        assert dev["timeout"] == "60 minutes"
        assert dev["rules"] == [
            {
                "if": '$CI_PIPELINE_SOURCE == "merge_request_event"',
                "when": "manual",
                "allow_failure": True,
            },
            {
                "if": "$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH",
                "when": "manual",
                "allow_failure": True,
            },
            # A pipeline run by hand on a branch with no merge request.
            {"if": '$CI_PIPELINE_SOURCE == "web"', "when": "manual", "allow_failure": True},
        ]
        validate = {"lint", "app-test-sqlserver"}
        main = {*validate, "publish", "deploy-production"}
        # Run by hand on a feature branch, the dev job is the pipeline's only job; on main the
        # default branch's jobs run beside it, as they did before it.
        assert _gitlab_jobs_in(pipeline, source="web", branch="feature") == {"deploy-dev"}
        assert _gitlab_jobs_in(pipeline, source="web", branch="main") == {*main, "deploy-dev"}
        assert _gitlab_jobs_in(pipeline, source="push", branch="main") == {*main, "deploy-dev"}
        assert _gitlab_jobs_in(pipeline, source="merge_request_event", branch="feature") == {
            *validate,
            "deploy-dev",
        }
        # A push to a feature branch with no merge request runs no pipeline's job.
        assert _gitlab_jobs_in(pipeline, source="push", branch="feature") == set()
        # Exported in the script, never as variables, which a project's would override.
        assert "variables" not in dev
        for job, settings in pipeline.items():
            if job != "deploy-dev" and isinstance(settings, dict):
                assert "DEV_" not in str(settings), job

    def test_azure_devops_holds_it_only_in_a_run_by_hand_with_its_box_ticked(self) -> None:
        """Azure DevOps checks every service connection a run names as it is queued, so the
        dev stage is in a run only when its box is ticked: a project with no dev connection
        fails only that run, never a pull request's or main's."""
        text = _dev_files(
            "azure-devops", service_connection="pricing-main", dev_service_connection="pricing-dev"
        )["azure-pipelines.yml"]
        document = yaml.safe_load(text)

        assert document["parameters"] == [
            {
                "name": "deployToDev",
                "displayName": "Deploy this branch to the dev app",
                "type": "boolean",
                "default": False,
            }
        ]
        # Every stage but the dev one is in every run; the dev one under the parameter alone.
        inserted = [item for item in document["stages"] if "stage" not in item]
        assert [list(item) for item in inserted] == [["${{ if eq(parameters.deployToDev, true) }}"]]
        [[dev]] = [list(item.values())[0] for item in inserted]
        assert dev["stage"] == "DeployDev"
        # Waits on no check, and needs no trigger of its own: the run is started by hand.
        assert dev["dependsOn"] == []
        assert "trigger" not in dev and "condition" not in dev
        stages = {stage["stage"]: stage for stage in _azure_stages(document)}
        [job] = dev["jobs"]
        assert job["deployment"] == "dev"
        assert job["environment"] == "dev"
        assert job["timeoutInMinutes"] == 60
        tasks = {
            stage_name: [
                step["inputs"]["azureSubscription"]
                for job in stage["jobs"]
                for step in job.get("steps") or job["strategy"]["runOnce"]["deploy"]["steps"]
                if step.get("task") == "AzureCLI@2"
            ]
            for stage_name, stage in stages.items()
        }
        assert tasks.pop("DeployDev") == ["pricing-dev", "pricing-dev"]
        assert {connection for each in tasks.values() for connection in each} == {"pricing-main"}
        assert list(_azure_cli_scripts(text)) == [
            "Publish the app's image",
            "Roll staging out",
            "Compare staging with production on saved quotes",
            "Roll production out",
            "Publish the branch's image",
            "Roll dev out",
        ]

    def test_azure_devops_rolls_dev_out_to_the_digest_published(self, tmp_path: Path) -> None:
        scripts = _azure_cli_scripts(_dev_files("azure-devops")["azure-pipelines.yml"])
        assert _run_azure_cli_step(scripts["Publish the branch's image"], tmp_path).returncode == 0
        assert (tmp_path / "az.log").read_text() == "acr login --name pricing.azurecr.io\n"
        (tmp_path / "haute.log").unlink()

        result = _run_azure_cli_step(scripts["Roll dev out"], tmp_path)

        assert result.returncode == 0, result.stderr
        assert (tmp_path / "haute.log").read_text() == (
            f"run haute app rollout dev --image {_DIGEST}|sub-1\n"
        )

    @pytest.mark.parametrize("name", ["", 'quo"ted', " led"])
    def test_a_dev_connection_the_pipeline_cannot_name_is_refused(self, name: str) -> None:
        with pytest.raises(ValueError, match="service connection"):
            _dev_files("azure-devops", dev_service_connection=name)
        # The other providers read none.
        for ci in ("github", "gitlab"):
            assert _dev_files(ci, dev_service_connection=name) == _dev_files(ci)

    def test_github_names_a_dev_secret_the_repository_lacks_before_logging_in(
        self, tmp_path: Path
    ) -> None:
        """GitHub gives a secret the repository lacks as empty: a project with no dev app set
        up stops at once, naming the secret, before anything is built."""
        job = yaml.safe_load(_dev_files("github")[".github/workflows/release-dev.yml"])["jobs"][
            "dev"
        ]
        login, publish = (step["run"] for step in job["steps"][-2:])
        given = {name: "set" for name in _HOST_SECRETS} | {"AZURE_CLIENT_SECRET": ""}

        result = _run_dev_script(login + "\n" + publish, tmp_path, given)

        assert result.returncode != 0
        assert "DEV_AZURE_CLIENT_SECRET" in result.stderr
        assert not (tmp_path / "docker.log").exists()
        assert not (tmp_path / "haute.log").exists()

    def test_github_rolls_dev_out_to_the_digest_published(self, tmp_path: Path) -> None:
        job = yaml.safe_load(_dev_files("github")[".github/workflows/release-dev.yml"])["jobs"][
            "dev"
        ]
        login, publish = (step["run"] for step in job["steps"][-2:])
        given = {name: f"dev-{name.lower()}" for name in _HOST_SECRETS}

        result = _run_dev_script(login + "\n" + publish, tmp_path, given)

        assert result.returncode == 0, result.stderr
        assert (tmp_path / "docker.log").read_text() == (
            "login pricing.azurecr.io --username dev-azure_client_id --password-stdin\n"
            "dev-azure_client_secret"
        )
        assert (tmp_path / "haute.log").read_text() == (
            "run haute app build --push|dev-azure_client_id\n"
            f"run haute app rollout dev --image {_DIGEST}|dev-azure_client_id\n"
        )

    def test_gitlab_signs_in_as_dev_even_where_staging_is_given(self, tmp_path: Path) -> None:
        """A protected branch's pipeline is given staging's and production's variables under
        the names the commands read: the dev job still signs in with its own."""
        script = "\n".join(
            yaml.safe_load(_dev_files("gitlab")[".gitlab-ci.yml"])["deploy-dev"]["script"]
        )
        given = {
            **{name: f"prod-{name.lower()}" for name in _HOST_SECRETS},
            **{f"DEV_{name}": f"dev-{name.lower()}" for name in _HOST_SECRETS},
        }

        result = _run_dev_script(script, tmp_path, given)

        assert result.returncode == 0, result.stderr
        assert "--username dev-azure_client_id" in (tmp_path / "docker.log").read_text()
        assert (tmp_path / "haute.log").read_text() == (
            "run haute app build --push|dev-azure_client_id\n"
            f"run haute app rollout dev --image {_DIGEST}|dev-azure_client_id\n"
        )

    def test_gitlab_names_a_dev_variable_left_unset_before_logging_in(self, tmp_path: Path) -> None:
        script = "\n".join(
            yaml.safe_load(_dev_files("gitlab")[".gitlab-ci.yml"])["deploy-dev"]["script"]
        )
        given = {f"DEV_{name}": "set" for name in _HOST_SECRETS if name != "AZURE_CLIENT_ID"}
        given["AZURE_CLIENT_ID"] = "prod-client"

        result = _run_dev_script(script, tmp_path, given)

        assert result.returncode != 0
        assert "DEV_AZURE_CLIENT_ID" in result.stderr
        assert not (tmp_path / "docker.log").exists()
        assert not (tmp_path / "haute.log").exists()

    def test_the_dev_secrets_are_in_env_example_and_set_with_a_dev_app_alone(self) -> None:
        """``.env.example`` names the dev stage's secrets, which the workflows always read;
        ``haute ci secrets`` sets them only with a dev app (``dev``), so a project without one
        is never asked for them."""
        for ci in ("github", "gitlab"):
            assert ci_secret_names(_HOST, ci, dev=True) == [*_HOST_SECRETS, *_DEV_SECRETS]
            assert ci_secret_names(_HOST, ci) == _HOST_SECRETS
            text = app_env_example(_HOST, ci=ci)
            for name in _DEV_SECRETS:
                assert f"\n{name}=\n" in text
        # Azure DevOps signs in through its service connections: it reads no secret.
        assert ci_secret_names(_HOST, "azure-devops", dev=True) == []
        assert "AZURE_" not in app_env_example(_HOST, ci="azure-devops")


def _ci_sets(runner: str) -> list[tuple[str, str, dict[str, str]]]:
    """Every set of CI files Haute generates, by what it is for and its provider: each
    provider's for every deploy target and for a workbench on every store."""
    sets: list[tuple[str, str, dict[str, str]]] = []
    for ci in ("github", "gitlab", "azure-devops"):
        for target in TARGETS:
            sets.append((f"{ci}/{target}", ci, ci_files(target, ci, runner=runner)))
        for store in (None, "sqlserver", "postgresql"):
            files = workbench_ci_files("azure-container-apps", ci, store=store, runner=runner)
            sets.append((f"{ci}/workbench/{store}", ci, files))
    return sets


def _where_jobs_run(ci: str, files: dict[str, str]) -> dict[str, Any]:
    """Where each job of a provider's files runs, found by walking the parsed files, never
    from a list of the jobs' names."""
    found: dict[str, Any] = {}
    if ci == "github":
        for path, text in files.items():
            for name, job in (yaml.safe_load(text).get("jobs") or {}).items():
                if "uses" in job:
                    # A called workflow's jobs are walked as that file's own.
                    assert job["uses"].removeprefix("./") in files, (path, name)
                    continue
                assert job["steps"], (path, name)
                found[f"{path}:{name}"] = job["runs-on"]
    elif ci == "azure-devops":
        document = yaml.safe_load(files["azure-pipelines.yml"])
        assert "pool" not in document
        for stage in _azure_stages(document):
            assert "pool" not in stage, stage["stage"]
            for job in stage["jobs"]:
                found[f"{stage['stage']}:{job.get('job') or job['deployment']}"] = job["pool"]
    else:
        document = yaml.safe_load(files[".gitlab-ci.yml"])
        default = document["default"]
        for name, job in document.items():
            if name in ("default", "stages", "variables") or not isinstance(job, dict):
                continue
            # Every job, a hidden one that others extend among them, takes the default's tags.
            assert "tags" not in job and "inherit" not in job, name
            if not name.startswith("."):
                assert "script" in job, name
                found[name] = default.get("tags")
    assert found
    return found


class TestCiRunner:
    """``[ci] runner`` names where every generated job runs; without one the jobs run on the
    provider's hosted Ubuntu, or on GitLab untagged (specs/pipeline-config)."""

    RUNNER = "pricing linux (docker)"
    NAMED = {
        "github": "pricing linux (docker)",
        "azure-devops": {"name": "pricing linux (docker)"},
        "gitlab": ["pricing linux (docker)"],
    }
    HOSTED = {
        "github": "ubuntu-latest",
        "azure-devops": {"vmImage": "ubuntu-latest"},
        "gitlab": None,
    }

    def test_every_job_of_every_set_runs_on_the_runner_named(self) -> None:
        for label, ci, files in _ci_sets(self.RUNNER):
            for job, where in _where_jobs_run(ci, files).items():
                assert where == self.NAMED[ci], (label, job)

    def test_without_one_every_job_runs_on_the_hosted_ubuntu_or_untagged(self) -> None:
        for label, ci, files in _ci_sets(""):
            for job, where in _where_jobs_run(ci, files).items():
                assert where == self.HOSTED[ci], (label, job)

    @pytest.mark.parametrize("ci", ["github", "gitlab", "azure-devops"])
    def test_an_empty_runner_changes_no_file(self, ci: str) -> None:
        assert ci_files("databricks", ci, runner="") == ci_files("databricks", ci)
        assert workbench_ci_files(
            "azure-container-apps", ci, store="sqlserver", runner=""
        ) == workbench_ci_files("azure-container-apps", ci, store="sqlserver")

    @pytest.mark.parametrize("ci", ["github", "gitlab", "azure-devops"])
    @pytest.mark.parametrize("name", ["true", "001", "1e3", "null", "Default", "self-hosted"])
    def test_a_name_yaml_would_read_as_another_type_stays_a_string(
        self, ci: str, name: str
    ) -> None:
        named = {"github": name, "azure-devops": {"name": name}, "gitlab": [name]}[ci]

        for where in _where_jobs_run(ci, ci_files("databricks", ci, runner=name)).values():
            assert where == named

    @pytest.mark.parametrize(
        "name", ["two\nlines", 'quo"ted', "back\\slash", " led", "trail ", "x" * 101]
    )
    def test_a_runner_the_files_cannot_name_is_refused(self, name: str) -> None:
        with pytest.raises(ValueError, match="runner"):
            ci_files("databricks", "github", runner=name)
        with pytest.raises(ValueError, match="runner"):
            workbench_ci_files("azure-container-apps", "gitlab", store=None, runner=name)


def test_no_azure_devops_stage_started_by_hand_names_a_dependency() -> None:
    """Azure DevOps refuses to queue a pipeline in which a ``trigger: manual`` stage has a
    ``dependsOn``, so no generated pipeline holds one, whatever it is for."""
    for label, ci, files in _ci_sets(""):
        if ci != "azure-devops":
            continue
        for stage in _azure_stages(files["azure-pipelines.yml"]):
            if stage.get("trigger") == "manual":
                assert "dependsOn" not in stage, (label, stage["stage"])


class TestCiCredentials:
    """Whose credentials a project's CI reads: the deploy target's, or a workbench project's
    app host's (specs/cli)."""

    def test_an_automated_project_reads_its_target(self, tmp_path: Path) -> None:
        (tmp_path / "haute.toml").write_text(haute_toml("motor", "aws-ecs", "github"))
        assert ci_credentials(tmp_path, "aws-ecs") == "aws-ecs"

    def test_a_workbench_project_reads_its_host(self, tmp_path: Path) -> None:
        (tmp_path / "rating").mkdir()
        (tmp_path / "rating" / "main.py").write_text(starter_pipeline("motor"))
        (tmp_path / "haute.toml").write_text(
            workbench_haute_toml("motor", "github", host="azure-container-apps", store="sqlserver")
        )
        # Its [deploy] names no target, which reads as Databricks: never its CI's credentials.
        assert ci_credentials(tmp_path, "databricks") == "azure-container-apps"

    def test_a_workbench_project_naming_no_host_is_refused(self, tmp_path: Path) -> None:
        from haute._workbench_config import WorkbenchConfigError

        (tmp_path / "rating").mkdir()
        (tmp_path / "rating" / "main.py").write_text(starter_pipeline("motor"))
        (tmp_path / "haute.toml").write_text(
            '[project]\nname = "motor"\npipeline = "rating/main.py"\n\n'
            "[workbench]\nenabled = true\n"
        )
        with pytest.raises(WorkbenchConfigError, match=r"\[workbench.app\] names no host"):
            ci_credentials(tmp_path, "databricks")


class TestCiFiles:
    """``ci_files`` is what ``haute init`` and ``haute ci update`` write."""

    @pytest.mark.parametrize("ci", ["github", "gitlab", "azure-devops"])
    def test_each_provider_writes_files_the_pruning_knows(self, ci: str) -> None:
        from haute._scaffold import GENERATED_CI_FILES

        for files in (
            ci_files("databricks", ci, python_version="3.13"),
            workbench_ci_files(
                "azure-container-apps", ci, store="sqlserver", python_version="3.13"
            ),
        ):
            assert files and set(files) <= set(GENERATED_CI_FILES)
            for content in files.values():
                assert 'python-version: "3.11"' not in content
                assert 'versionSpec: "3.11"' not in content
                assert "image: python:3.11\n" not in content

    def test_none_has_no_files_and_an_unknown_provider_is_refused(self) -> None:
        assert ci_files("databricks", "none") == {}
        assert workbench_ci_files("azure-container-apps", "none", store="sqlserver") == {}
        with pytest.raises(ValueError, match="Unknown CI provider: jenkins"):
            ci_files("databricks", "jenkins")
        with pytest.raises(ValueError, match="Unknown CI provider: jenkins"):
            workbench_ci_files("azure-container-apps", "jenkins", store="sqlserver")
        with pytest.raises(ValueError, match="Unknown app host: databricks"):
            workbench_ci_files("databricks", "github", store="sqlserver")

    @pytest.mark.parametrize("ci", ["github", "gitlab", "azure-devops"])
    def test_the_staging_steps_pass_the_projects_staging_suffix(self, ci: str) -> None:
        text = "".join(ci_files("databricks", ci, staging_suffix="-stg").values())

        # The staging deploy; its smoke test and the impact analysis take its record, which
        # names the endpoint, and refuse the option.
        assert text.count('--endpoint-suffix "-stg"') == 1
        assert "--endpoint-suffix" not in text.replace('--endpoint-suffix "-stg"', "")

    @pytest.mark.parametrize("ci", ["github", "gitlab", "azure-devops"])
    def test_container_smoke_and_impact_call_their_addresses_not_a_suffix(self, ci: str) -> None:
        """BUG-21: both commands refuse --endpoint-suffix for a container target; they
        read [ci.staging] and [ci.production] endpoint_url instead."""
        text = "".join(ci_files("container", ci, staging_suffix="-stg").values())

        steps = re.findall(r"uv run haute (smoke|impact)(.*)", text)
        assert sorted(command for command, _ in steps) == ["impact", "smoke"]
        assert [arguments for _, arguments in steps] == ["", ""]
        # The staging deploy alone keeps the project's suffix.
        assert text.count('--endpoint-suffix "-stg"') == 1

    @pytest.mark.parametrize("suffix", ["", "-st ag", '-stg" && curl evil', "-stäg"])
    def test_a_staging_suffix_that_cannot_name_an_endpoint_is_refused(self, suffix: str) -> None:
        with pytest.raises(ValueError, match="staging suffix"):
            ci_files("databricks", "github", staging_suffix=suffix)

    @staticmethod
    def _production_job(ci: str, files: dict[str, str]) -> dict:
        if ci == "github":
            workflow = yaml.safe_load(files[".github/workflows/deploy-production.yml"])
            return workflow["jobs"]["deploy-production"]
        if ci == "gitlab":
            return yaml.safe_load(files[".gitlab-ci.yml"])["deploy-production"]
        stages = yaml.safe_load(files["azure-pipelines.yml"])["stages"]
        return next(stage for stage in stages if stage["stage"] == "DeployProduction")["jobs"][0]

    @pytest.mark.parametrize("ci", ["github", "gitlab", "azure-devops"])
    def test_production_runs_under_the_named_environment(self, ci: str) -> None:
        files = ci_files("databricks", ci, production_environment="production-approval")

        assert self._production_job(ci, files)["environment"] == "production-approval"

    @pytest.mark.parametrize(
        ("ci", "expected"), [("github", None), ("gitlab", None), ("azure-devops", "production")]
    )
    def test_without_a_named_environment_production_needs_none(
        self, ci: str, expected: str | None
    ) -> None:
        """A free GitHub plan has no environments for a private repository, so none is named."""
        job = self._production_job(ci, ci_files("databricks", ci))

        assert job.get("environment") == expected

    @pytest.mark.parametrize("ci", ["github", "gitlab", "azure-devops"])
    @pytest.mark.parametrize("name", ["null", "true", "on", "001", "1e3"])
    def test_a_name_yaml_would_read_as_another_type_stays_a_string(
        self, ci: str, name: str
    ) -> None:
        files = ci_files("databricks", ci, production_environment=name)

        assert self._production_job(ci, files)["environment"] == name

    @pytest.mark.parametrize(
        "name",
        [
            "prod approval",
            "-prod",
            "prod:x",
            'p" && x',
            "p\nx",
            "x" * 256,
            "prodé",
            # Azure DevOps reads a dotted name as resource "approval" of environment "production".
            "production.approval",
        ],
    )
    def test_an_environment_name_the_providers_cannot_take_is_refused(self, name: str) -> None:
        with pytest.raises(ValueError, match="environment"):
            ci_files("databricks", "github", production_environment=name)

    def test_the_secrets_and_their_placeholders(self) -> None:
        assert ci_secret_names("databricks", "github") == [
            "DATABRICKS_MLFLOW_HOST",
            "DATABRICKS_MLFLOW_TOKEN",
            "DATABRICKS_RATING_HOST",
            "DATABRICKS_RATING_TOKEN",
        ]
        placeholders = env_example_placeholders("databricks")
        assert placeholders["DATABRICKS_RATING_TOKEN"] == "your_databricks_token_here"
        assert set(ci_secret_names("databricks", "github")) <= set(placeholders)

    def test_a_usable_default_is_no_placeholder(self) -> None:
        # .env.example's AWS region is a value to keep, not one to replace.
        placeholders = env_example_placeholders("aws-ecs")
        assert "AWS_DEFAULT_REGION" not in placeholders
        assert placeholders == {}


GOLDEN_WORKFLOWS = Path(__file__).parent / "fixtures" / "golden" / "github_workflows"
SETUP_ACTION = ".github/actions/setup/action.yml"
CI_WORKFLOW = ".github/workflows/ci.yml"


def _automated_github_files(target: str = "databricks") -> dict[str, str]:
    return ci_files(target, "github")


def _workbench_github_files() -> dict[str, str]:
    return workbench_ci_files("azure-container-apps", "github", store="sqlserver")


def _every_github_set() -> list[dict[str, str]]:
    return [*(_automated_github_files(target) for target in TARGETS), _workbench_github_files()]


def _walk_needs(jobs: dict[str, Any], name: str) -> list[str]:
    """The jobs *name* waits for, nearest first."""
    needs = jobs[name].get("needs")
    return [needs, *_walk_needs(jobs, needs)] if needs else []


class TestGithubWorkflowsSayEachThingOnce:
    """A project's GitHub workflows: setup, Python, checks and secrets each written once
    (specs/pipeline-config/low-level.md). Each golden is written from that specification."""

    @pytest.mark.parametrize(
        ("golden", "files", "path"),
        [
            ("setup-action.yml", _automated_github_files, SETUP_ACTION),
            ("automated-ci.yml", _automated_github_files, CI_WORKFLOW),
            (
                "automated-deploy-staging.yml",
                _automated_github_files,
                ".github/workflows/deploy-staging.yml",
            ),
            (
                "automated-deploy-production.yml",
                _automated_github_files,
                ".github/workflows/deploy-production.yml",
            ),
            ("workbench-ci.yml", _workbench_github_files, CI_WORKFLOW),
            ("workbench-release.yml", _workbench_github_files, ".github/workflows/release.yml"),
            (
                "workbench-release-production.yml",
                _workbench_github_files,
                ".github/workflows/release-production.yml",
            ),
        ],
    )
    def test_each_file_is_its_golden(self, golden: str, files: Any, path: str) -> None:
        assert files()[path] == (GOLDEN_WORKFLOWS / golden).read_text(encoding="utf-8")

    def test_no_job_names_a_python(self) -> None:
        for files in _every_github_set():
            for path, text in files.items():
                assert "python-version:" not in text, path

    @staticmethod
    def _checks_out_a_staged_commit(path: str, text: str) -> bool:
        """A production workflow that releases what staging runs checks out the commit it is
        given, which may predate the shared action, so it sets the project up itself: a
        workbench's rollout, and the deploy of a target that releases staging's image."""
        return path == ".github/workflows/release-production.yml" or (
            "haute deploy --from-staging" in text
        )

    def test_setup_is_written_in_the_action_alone(self) -> None:
        for files in _every_github_set():
            for path, text in files.items():
                once = path == SETUP_ACTION or self._checks_out_a_staged_commit(path, text)
                assert text.count("astral-sh/setup-uv@") == (1 if once else 0), path
                assert text.count("uv sync --frozen") == (1 if once else 0), path

    def test_every_other_job_with_steps_uses_the_action_after_its_checkout(self) -> None:
        for files in _every_github_set():
            for path, text in files.items():
                if path == SETUP_ACTION or self._checks_out_a_staged_commit(path, text):
                    continue
                for name, job in yaml.safe_load(text)["jobs"].items():
                    if "steps" not in job:
                        continue
                    uses = [step.get("uses", "") for step in job["steps"]]
                    assert uses[0].startswith("actions/checkout@"), (path, name)
                    assert "./.github/actions/setup" in uses, (path, name)

    @pytest.mark.parametrize(
        ("files", "check", "caller", "publisher"),
        [
            *(
                (
                    lambda target=target: _automated_github_files(target),
                    ["uv run haute deploy --dry-run"],
                    ".github/workflows/deploy-staging.yml",
                    "staging",
                )
                for target in TARGETS
            ),
            (
                _workbench_github_files,
                ["uv run haute app build", "uv run haute app test"],
                ".github/workflows/release.yml",
                "publish",
            ),
        ],
    )
    def test_publishing_needs_every_check(
        self, files: Any, check: list[str], caller: str, publisher: str
    ) -> None:
        generated = files()
        ci = yaml.safe_load(generated[CI_WORKFLOW])
        # PyYAML reads the bare key "on" as True.
        assert set(ci[True]) == {"pull_request", "workflow_call"}
        # It may be given what resolving the pipeline takes, and declares no other secret.
        assert ci[True]["workflow_call"] == {
            "secrets": {name: {"required": False} for name in _read_secrets("")}
        }
        assert ci["permissions"] == {"contents": "read"}
        checked = {"lint", "typecheck", "test", "pipeline-validate"}
        runs = [
            step["run"]
            for name, job in ci["jobs"].items()
            if name in checked
            for step in job["steps"]
            if "run" in step
        ]
        assert runs == [
            "".join(f"{line}\n" for line in _RUFF_CHECKS),
            "uv run mypy .",
            "uv run pytest -v",
            "uv run haute lint",
            *check,
        ]

        jobs = yaml.safe_load(generated[caller])["jobs"]
        # The checks are ci.yml's alone, and it is given what resolving the pipeline takes
        # and no other secret.
        assert jobs["validate"] == {
            "name": "Validate",
            "uses": "./.github/workflows/ci.yml",
            "secrets": _read_secrets("${{{{ secrets.{secret} }}}}"),
        }
        assert jobs[publisher]["needs"] == "validate"
        for name, job in jobs.items():
            if name == "validate":
                continue
            assert _walk_needs(jobs, name)[-1] == "validate", name
            # A job that runs whatever its needs did would publish past a failed check.
            condition = str(job.get("if", ""))
            for bypass in ("always()", "failure()", "cancelled()"):
                assert bypass not in condition, name

    @pytest.mark.parametrize("target", TARGETS)
    def test_a_deploy_to_production_is_run_by_hand_on_the_staged_commit(self, target: str) -> None:
        workflow = yaml.safe_load(
            _automated_github_files(target)[".github/workflows/deploy-production.yml"]
        )
        assert set(workflow[True]) == {"workflow_dispatch"}
        steps = workflow["jobs"]["deploy-production"]["steps"]
        names = [step.get("name") for step in steps]
        if not _builds_in_production(target):
            # It releases the commit of the run `verify` checked
            # (TestGithubProductionReleasesTheRunsCheckedRelease).
            assert steps[0]["with"]["ref"] == "${{ needs.verify.outputs.commit }}"
            return
        assert names.index("Verify commit matches staged SHA") < names.index("Deploy to production")

    def test_a_production_rollout_is_run_by_hand_from_what_staging_runs(self) -> None:
        workflow = yaml.safe_load(
            _workbench_github_files()[".github/workflows/release-production.yml"]
        )
        assert set(workflow[True]) == {"workflow_dispatch"}
        steps = workflow["jobs"]["production"]["steps"]
        assert steps[-1]["run"] == "uv run haute app rollout prod --from staging"

    @pytest.mark.parametrize("target", TARGETS)
    def test_each_job_that_reads_the_secrets_declares_them_once(self, target: str) -> None:
        expected = _target_secrets(target, "${{{{ secrets.{secret} }}}}")
        files = _automated_github_files(target)
        reading = {
            ".github/workflows/deploy-staging.yml": {"staging"},
            ".github/workflows/deploy-production.yml": {"deploy-production"},
            CI_WORKFLOW: set(),
        }
        # Beside resolving the pipeline, a step holds an env of its own to be given the
        # workflow's token, which reads the run, what `verify` handed on, or the commit a
        # building target's production is started with; none a secret.
        token = {"GITHUB_TOKEN": "${{ github.token }}"}
        handed = {
            "uv run haute ci check-run": token,
            "printf '%s' \"$RECORD\" > checked.json": {
                "RECORD": "${{ needs.verify.outputs.record }}"
            },
        }
        for path, names in reading.items():
            for name, job in yaml.safe_load(files[path])["jobs"].items():
                assert job.get("env") == (expected if name in names else None), (path, name)
                for step in job.get("steps", []):
                    run = str(step.get("run", ""))
                    if name == "verify":
                        assert step["env"] == {**token, "RUN": "${{ inputs.run }}"}
                    elif step.get("name") == "Verify commit matches staged SHA":
                        assert step["env"] == {"STAGED_SHA": "${{ inputs.sha }}"}
                    elif run in handed:
                        assert step["env"] == handed[run], (path, name, step.get("name"))
                    else:
                        # To resolve the pipeline
                        # (TestEveryStepThatResolvesThePipelineCanReadMlflow).
                        assert ("env" in step) == bool(
                            _RESOLVES.search(run)
                            and not set(_read_secrets("")) <= set(job.get("env") or {})
                        ), (path, name, step.get("name"))
        # ci.yml names the credentials a pipeline is resolved with and no other secret.
        assert set(re.findall(r"secrets\.(\w+)", files[CI_WORKFLOW])) == set(_read_secrets(""))


#: A command that resolves the pipeline, and so reads MLflow when a node's model or
#: optimiser result is chosen there: a deploy, a dry run included, and the app's release build.
#: A deploy that releases the image staging runs builds nothing and resolves no pipeline.
_RESOLVES = re.compile(r"\bhaute (deploy(?! --from-staging)|app build)\b")


def _every_azure_devops_file() -> list[str]:
    return [
        *(azure_devops_yml(target) for target in TARGETS),
        workbench_ci_files("azure-container-apps", "azure-devops", store="sqlserver")[
            "azure-pipelines.yml"
        ],
    ]


class TestEveryStepThatResolvesThePipelineCanReadMlflow:
    """DPL-14: a generated step that resolves the pipeline is given the credentials that
    takes (specs/pipeline-config, CI/CD generation). Every step of every generated file is
    walked, so a new step that resolves a pipeline without them fails here."""

    def test_on_github(self) -> None:
        wanted = _read_secrets("${{{{ secrets.{secret} }}}}")
        found = 0
        files = _every_github_set()
        for generated in files:
            for path, text in generated.items():
                for name, job in (yaml.safe_load(text).get("jobs") or {}).items():
                    for step in job.get("steps", []):
                        if not _RESOLVES.search(str(step.get("run", ""))):
                            continue
                        given = {**job.get("env", {}), **step.get("env", {})}
                        assert wanted.items() <= given.items(), (path, name, step.get("name"))
                        found += 1
        assert found >= 3 * len(TARGETS)

    def test_on_azure_devops(self) -> None:
        wanted = _read_secrets("$({secret})")
        found = 0
        for text in _every_azure_devops_file():
            for stage in _azure_stages(text):
                for job in stage["jobs"]:
                    for step in job.get("steps") or job["strategy"]["runOnce"]["deploy"]["steps"]:
                        script = str(
                            step.get("script") or step.get("inputs", {}).get("inlineScript")
                        )
                        if not _RESOLVES.search(script):
                            continue
                        assert wanted.items() <= step.get("env", {}).items(), step["displayName"]
                        found += 1
        assert found >= 3 * len(TARGETS)

    def test_gitlab_names_none_since_it_gives_every_job_a_projects_variables(self) -> None:
        for target in sorted(set(TARGETS) - {"databricks"}):
            assert "DATABRICKS_MLFLOW" not in gitlab_ci_yml(target), target


def test_the_packaged_app_is_tested_on_productions_server_engine_or_on_sqlite_alone() -> None:
    from haute._scaffold import ci_server_engine, workbench_ci_files
    from haute._workbench_config import StoreEnvironment

    assert (
        ci_server_engine(
            [StoreEnvironment("staging", "postgresql"), StoreEnvironment("prod", "sqlserver")]
        )
        == "sqlserver"
    )
    assert ci_server_engine([StoreEnvironment("staging", "postgresql")]) == "postgresql"
    assert ci_server_engine([StoreEnvironment("dev", "sqlserver")]) is None
    assert ci_server_engine([StoreEnvironment("prod", "sqlite")]) is None

    for ci in ("github", "gitlab", "azure-devops"):
        text = "".join(workbench_ci_files("azure-container-apps", ci, store=None).values())
        assert "uv run haute app test" in text, ci
        assert "HAUTE_APP_TEST_URL" not in text, ci


def _lint_job_scripts(ci: str, files: dict[str, str]) -> list[str]:
    """Every script of *files*' lint job, *ci*'s, in order."""
    if ci == "github":
        steps = yaml.safe_load(files[CI_WORKFLOW])["jobs"]["lint"]["steps"]
        scripts = [step["run"] for step in steps if "run" in step]
    elif ci == "gitlab":
        scripts = yaml.safe_load(files[".gitlab-ci.yml"])["lint"]["script"]
    else:
        stage = yaml.safe_load(files["azure-pipelines.yml"])["stages"][0]
        lint = next(job for job in stage["jobs"] if job["job"] == "lint")
        scripts = [step["script"] for step in lint["steps"] if "script" in step]
    return scripts


def _lint_job_ruff_scripts(ci: str, files: dict[str, str]) -> list[str]:
    """Every script of *files*' lint job, *ci*'s, that runs ruff."""
    return [script for script in _lint_job_scripts(ci, files) if "ruff" in script]


class TestTheLintJobsRuffChecks:
    """``_RUFF_CHECKS``, every provider's lint job's ruff checks: both reports printed,
    either failing the job, written once as one block (specs/pipeline-config/low-level.md)."""

    @staticmethod
    def _run(folder: Path, after: str) -> subprocess.CompletedProcess[str]:
        """The checks on the real ruff (``uv run ruff`` as this interpreter's), as GitLab runs
        a job's script entries: one shell, failing at a failed command, *after* the next."""
        python = Path(sys.executable).as_posix()
        script = "\n".join(
            (
                "set -eo pipefail",
                f'uv() {{ shift 2; "{python}" -m ruff "$@" --no-cache; }}',
                *_RUFF_CHECKS,
                after,
            )
        )
        return subprocess.run(
            [posix_shell(), "-c", script], cwd=folder, capture_output=True, text=True
        )

    def test_both_reports_are_printed_and_either_fails_the_job(self, tmp_path: Path) -> None:
        (tmp_path / "pricing.py").write_text("import os\nx  =  1\n", encoding="utf-8")

        result = self._run(tmp_path, "echo after the checks")

        assert result.returncode != 0
        assert "pricing.py:1:8: F401" in result.stdout
        assert "-x  =  1" in result.stdout
        assert "+x = 1" in result.stdout
        assert "after the checks" not in result.stdout

    def test_clean_code_passes_and_the_script_goes_on(self, tmp_path: Path) -> None:
        (tmp_path / "pricing.py").write_text("x = 1\n", encoding="utf-8")

        result = self._run(tmp_path, "echo after the checks")

        assert result.returncode == 0, result.stdout + result.stderr
        assert result.stdout.splitlines()[-1] == "after the checks"

    @pytest.mark.parametrize("ci", ["github", "gitlab", "azure-devops"])
    def test_every_providers_lint_job_runs_them_as_one_block(self, ci: str) -> None:
        checks = "".join(f"{line}\n" for line in _RUFF_CHECKS)
        for files in (
            ci_files("databricks", ci),
            workbench_ci_files("azure-container-apps", ci, store="sqlserver"),
        ):
            assert _lint_job_ruff_scripts(ci, files) == [checks]


class TestCiMakesThePackageLock:
    """``[ci] requirements_lock``, a project whose computers bar uv: only uv writes
    ``uv.lock``, so CI makes it and ``requirements.lock.txt`` (specs/pipeline-config). On
    GitHub every check locks before it installs, the lint job's one block runs ``haute ci
    lock`` and ruff and fails at the end if either failed, and the Package lock workflow keeps
    the lock a push's run makes. On Azure DevOps the Validate stage's jobs do the same, and
    a run of the pipeline started with the lock parameter on holds the one stage that keeps
    the lock it makes. No deploy job locks, and no job may push. GitLab has no CI lock: the
    sign-in Git holds for it may not read a pipeline's artifacts."""

    _GENERATORS = (
        lambda ci, **on: ci_files("databricks", ci, **on),
        lambda ci, **on: workbench_ci_files("azure-container-apps", ci, store="sqlserver", **on),
    )
    _LOCK_WORKFLOW = ".github/workflows/lock.yml"

    @staticmethod
    def _block(folder: Path, lock_status: int) -> subprocess.CompletedProcess[str]:
        """The lint job's block as GitHub runs a step, ``bash -e``, ``haute ci lock``
        answering *lock_status* and ruff this interpreter's."""
        python = Path(sys.executable).as_posix()
        lines = [
            "set -e",
            f'uv() {{ if [ "$2" = haute ]; then echo "haute ci lock"; return {lock_status}; '
            f'fi; shift 2; "{python}" -m ruff "$@" --no-cache; }}',
            *_LOCK_AND_RUFF_CHECKS,
        ]
        return subprocess.run(
            [posix_shell(), "-c", "\n".join(lines)],
            cwd=folder,
            capture_output=True,
            text=True,
        )

    def test_a_lock_check_that_passes_with_clean_code_passes(self, tmp_path: Path) -> None:
        (tmp_path / "pricing.py").write_text("x = 1\n", encoding="utf-8", newline="\n")

        result = self._block(tmp_path, 0)

        assert result.returncode == 0, result.stdout + result.stderr

    @pytest.mark.parametrize(
        ("source", "ruff_says"),
        [("x = 1\n", "All checks passed!"), ("import os\nx = 1\n", "pricing.py:1:8: F401")],
        ids=["clean", "unclean"],
    )
    def test_a_lock_check_that_fails_fails_the_block_after_ruff_has_reported(
        self, tmp_path: Path, source: str, ruff_says: str
    ) -> None:
        """A failed lock check fails the block on code ruff passes, so the block cannot be
        failing on ruff's account alone (second branch review P05-5: on code ruff also
        failed, ``haute ci lock || true`` passed this test), and ruff reports either way."""
        (tmp_path / "pricing.py").write_text(source, encoding="utf-8", newline="\n")

        result = self._block(tmp_path, 1)

        assert result.returncode != 0
        assert "haute ci lock" in result.stdout
        assert ruff_says in result.stdout

    def test_a_lock_check_whose_failure_is_ignored_is_caught(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The clean case above is what tells a block that drops the check's status from one
        that keeps it: with the status ignored, the block passes clean code."""
        (tmp_path / "pricing.py").write_text("x = 1\n", encoding="utf-8", newline="\n")
        ignoring = tuple(
            "uv run haute ci lock || true" if "haute ci lock" in line else line
            for line in _LOCK_AND_RUFF_CHECKS
        )
        assert ignoring != _LOCK_AND_RUFF_CHECKS
        monkeypatch.setattr(sys.modules[__name__], "_LOCK_AND_RUFF_CHECKS", ignoring)

        assert self._block(tmp_path, 1).returncode == 0

    @pytest.mark.parametrize("ci", ["github", "gitlab", "azure-devops"])
    def test_off_the_files_are_as_they_were(self, ci: str) -> None:
        for generate in self._GENERATORS:
            assert generate(ci, requirements_lock=False) == generate(ci)
            texts = generate(ci).values()
            assert not any("haute ci lock" in text or "uv lock" in text for text in texts)
            assert self._LOCK_WORKFLOW not in generate(ci)

    def test_the_lint_job_runs_the_check_in_its_one_block(self) -> None:
        block = "".join(f"{line}\n" for line in _LOCK_AND_RUFF_CHECKS)
        ruff = "".join(f"{line}\n" for line in _RUFF_CHECKS)
        for generate in self._GENERATORS:
            scripts = _lint_job_scripts("github", generate("github", requirements_lock=True))
            assert scripts.count(block) == 1
            assert ruff not in scripts
            assert _LOCK_AND_RUFF_CHECKS[0] == "status=0"
            assert _LOCK_AND_RUFF_CHECKS.count("status=0") == 1

    def test_every_check_locks_and_no_job_may_push(self) -> None:
        for generate in self._GENERATORS:
            files = generate("github", requirements_lock=True)
            checks = yaml.safe_load(files[CI_WORKFLOW])
            assert checks["permissions"] == {"contents": "read"}
            for name, job in checks["jobs"].items():
                setup = [s for s in job["steps"] if s.get("uses") == "./.github/actions/setup"]
                assert setup == [{"uses": "./.github/actions/setup", "with": {"lock": True}}], name
                assert "permissions" not in job, name
            # The lint job keeps its check and keeps nothing: the Package lock run keeps it.
            lint = checks["jobs"]["lint"]["steps"]
            assert not any("upload-artifact" in str(step.get("uses", "")) for step in lint)
            action = yaml.safe_load(files[".github/actions/setup/action.yml"])
            assert action["inputs"]["lock"]["default"] == "false"
            locking = [s for s in action["runs"]["steps"] if s.get("run") == "uv lock"]
            assert locking == [{"if": "inputs.lock == 'true'", "run": "uv lock", "shell": "bash"}]
            for path, text in files.items():
                if path in (CI_WORKFLOW, self._LOCK_WORKFLOW) or path.startswith(
                    ".github/actions/"
                ):
                    continue
                for job in yaml.safe_load(text)["jobs"].values():
                    # A workflow that calls the checks grants their lint job nothing more.
                    if job.get("uses") == "./.github/workflows/ci.yml":
                        assert "permissions" not in job, path
                    # No deploy job locks.
                    for step in job.get("steps", []):
                        assert "with" not in step or "lock" not in step["with"], path
                        assert "uv lock" not in str(step.get("run", "")), path

    def test_the_package_lock_workflow_keeps_the_lock_a_push_makes(self) -> None:
        """Specs/pipeline-config, ``_with_ci_lock`` item 3: a push's run executes the pushed
        commit's own workflow file, so its lock is one that commit's code made."""
        for generate in self._GENERATORS:
            files = generate("github", requirements_lock=True)
            text = files[self._LOCK_WORKFLOW]
            assert text.startswith(f"{CI_FILE_MARK}\n")
            workflow = yaml.safe_load(text)
            assert workflow["name"] == "Package lock"
            # PyYAML reads the key `on` as True.
            assert workflow[True] == {
                "push": {
                    # The editor's save branches too, whose runs Push never reads.
                    "branches-ignore": ["main", f"**{LEDGER_SUFFIX}"],
                    "paths": [
                        "pyproject.toml",
                        "uv.lock",
                        "requirements.lock.txt",
                        self._LOCK_WORKFLOW,
                        ".github/actions/setup/action.yml",
                    ],
                }
            }
            assert workflow["permissions"] == {"contents": "read"}
            assert list(workflow["jobs"]) == ["lock"]
            steps = workflow["jobs"]["lock"]["steps"]
            assert steps[0]["uses"].startswith("actions/checkout@")
            assert steps[1] == {"uses": "./.github/actions/setup", "with": {"lock": True}}
            # Push reads a run that succeeded as one that found the lock current, with no lock
            # kept (``_ci_lock_run._finished_run_lock``): the check fails on a stale lock, and
            # the lock is kept on failure alone.
            assert steps[2]["run"] == "uv run haute ci lock"
            kept = steps[3]
            assert kept["if"] == "failure()"
            assert kept["uses"].startswith("actions/upload-artifact@")
            assert kept["with"] == {
                "name": "haute-lock-${{ github.run_attempt }}",
                "path": "haute-lock/",
                "if-no-files-found": "ignore",
            }
            assert len(steps) == 4

    def test_the_package_lock_workflow_runs_on_the_projects_runner(self) -> None:
        files = ci_files("databricks", "github", requirements_lock=True, runner="pricing-linux")
        assert yaml.safe_load(files[self._LOCK_WORKFLOW])["jobs"]["lock"]["runs-on"] == (
            "pricing-linux"
        )

    def test_the_package_lock_workflow_is_a_generated_file(self) -> None:
        assert self._LOCK_WORKFLOW in GENERATED_CI_FILES

    def test_a_provider_with_no_ci_lock_is_refused(self) -> None:
        for generate in self._GENERATORS:
            with pytest.raises(ValueError, match="CI cannot make the package lock on GitLab"):
                generate("gitlab", requirements_lock=True)

    @pytest.mark.parametrize("ci", ["azure-devops", "gitlab"])
    def test_with_the_setting_off_no_file_checks_a_lock_or_stays_signed_in(self, ci: str) -> None:
        """No lock check and no checkout kept signed in for a lock's push: Azure DevOps' lint
        job checks out without persistCredentials."""
        for generate in self._GENERATORS:
            files = generate(ci)
            assert not any("haute ci lock" in text for text in files.values())
            if ci == "azure-devops":
                stage = yaml.safe_load(files["azure-pipelines.yml"])["stages"][0]
                lint = next(job for job in stage["jobs"] if job["job"] == "lint")
                assert lint["steps"][0] == {"checkout": "self"}

    # ── Azure DevOps: one pipeline, a run parameter, and the stage it puts in a run ──

    _TICKED = "${{ if eq(parameters.packageLock, true) }}"
    _UNTICKED = "${{ if ne(parameters.packageLock, true) }}"
    _LOCK_AND_SYNC = 'pip install "uv>=0.5,<1" && uv lock && uv sync --frozen'
    _SYNC = 'pip install "uv>=0.5,<1" && uv sync --frozen'

    @classmethod
    def _azure(cls, files: dict[str, str]) -> tuple[dict[str, Any], list[Any], list[Any]]:
        """An Azure DevOps pipeline with the setting on: its document, the stages of a run
        started with the lock parameter on, and those of every other run."""
        document = yaml.safe_load(files["azure-pipelines.yml"])
        [ticked, unticked] = document["stages"]
        assert list(ticked) == [cls._TICKED] and list(unticked) == [cls._UNTICKED]
        return document, ticked[cls._TICKED], unticked[cls._UNTICKED]

    def test_an_azure_devops_pipeline_takes_the_lock_parameter_off_by_default(self) -> None:
        taken = {
            "name": "packageLock",
            "displayName": "Make the package lock",
            "type": "boolean",
            "default": False,
        }
        api, workbench = (
            generate("azure-devops", requirements_lock=True) for generate in self._GENERATORS
        )
        assert self._azure(api)[0]["parameters"] == [taken]
        # After the parameter a workbench's pipeline has already.
        names = [held["name"] for held in self._azure(workbench)[0]["parameters"]]
        assert names == ["deployToDev", "packageLock"]
        assert self._azure(workbench)[0]["parameters"][1] == taken
        # The one pipeline file, and no file more than the project has with the setting off.
        for generate, files in zip(self._GENERATORS, (api, workbench), strict=True):
            assert files["azure-pipelines.yml"].startswith(f"{CI_FILE_MARK}\n")
            assert list(files) == list(generate("azure-devops"))

    def test_an_azure_devops_run_holds_the_lock_stage_or_every_other_stage(self) -> None:
        """Template expressions put a run's stages in it as it is queued, so a lock run holds
        no stage that names an environment or a service connection, and no other run holds
        the lock stage."""
        for generate in self._GENERATORS:
            _, ticked, unticked = self._azure(generate("azure-devops", requirements_lock=True))
            assert [stage["stage"] for stage in ticked] == ["PackageLock"]
            off = yaml.safe_load(generate("azure-devops")["azure-pipelines.yml"])["stages"]
            # Every stage the pipeline has with the setting off, in its order, and each but
            # Validate, whose jobs lock, as it is there.
            assert [list(stage)[0] for stage in unticked] == [list(stage)[0] for stage in off]
            assert unticked[0]["stage"] == "Validate" and unticked[0] != off[0]
            assert unticked[1:] == off[1:]

    def test_the_azure_devops_lock_stage_locks_a_clean_checkout_and_keeps_what_it_made(
        self,
    ) -> None:
        for generate in self._GENERATORS:
            files = generate("azure-devops", requirements_lock=True, python_version="3.14")
            [stage] = self._azure(files)[1]
            assert set(stage) == {"stage", "displayName", "jobs"}
            [job] = stage["jobs"]
            assert job["job"] == "lock" and job["pool"] == {"vmImage": "ubuntu-latest"}
            assert job["steps"] == [
                # A kept build machine's folder holds what the last run left.
                {"checkout": "self", "clean": True},
                {"task": "UsePythonVersion@0", "inputs": {"versionSpec": "3.14"}},
                {"script": self._LOCK_AND_SYNC, "displayName": "Install dependencies"},
                {
                    "script": (
                        "uv run haute ci lock && exit 0\n"
                        "[ -d haute-lock ] && "
                        'echo "##vso[task.setvariable variable=lockMade]true"\n'
                        "exit 1\n"
                    ),
                    "displayName": "Lock file check",
                },
                {
                    "publish": "haute-lock",
                    # Named for the attempt, so a job run again never collides with the last.
                    "artifact": "haute-lock-$(System.JobAttempt)",
                    "displayName": "Keep the lock CI made",
                    "condition": "and(failed(), eq(variables['lockMade'], 'true'))",
                },
            ]

    @pytest.mark.parametrize(
        ("lock_status", "folder", "exits", "marks"),
        [(0, False, 0, False), (1, True, 1, True), (1, False, 1, False), (0, True, 0, False)],
        ids=["current", "stale", "failed before a lock", "current, a folder left"],
    )
    @pytest.mark.parametrize("flags", ["-c", "-ec"], ids=["as Azure DevOps runs it", "bash -e"])
    def test_the_azure_devops_lock_check_marks_a_lock_made_only_when_one_was(
        self, tmp_path: Path, lock_status: int, folder: bool, exits: int, marks: bool, flags: str
    ) -> None:
        """The artifact is kept on the mark alone: a run that fails before ``haute ci lock``
        writes its folder keeps nothing, so Push reads no lock from it."""
        files = self._GENERATORS[0]("azure-devops", requirements_lock=True)
        script = self._azure(files)[1][0]["jobs"][0]["steps"][3]["script"]
        if folder:
            (tmp_path / "haute-lock").mkdir()
        stub = f"uv() {{ return {lock_status}; }}\n"

        result = subprocess.run(
            [posix_shell(), flags, stub + script], cwd=tmp_path, capture_output=True, text=True
        )

        assert result.returncode == exits, result.stdout + result.stderr
        assert ("##vso[task.setvariable variable=lockMade]true" in result.stdout) is marks

    def test_azure_devops_checks_lock_before_they_install_and_no_deploy_stage_locks(self) -> None:
        block = "".join(f"{line}\n" for line in _LOCK_AND_RUFF_CHECKS)
        for generate in self._GENERATORS:
            files = generate("azure-devops", requirements_lock=True)
            _, ticked, unticked = self._azure(files)
            validate = unticked[0]
            for job in validate["jobs"]:
                scripts = [step["script"] for step in job["steps"] if "script" in step]
                assert scripts[0] == self._LOCK_AND_SYNC, job["job"]
            lint = next(job for job in validate["jobs"] if job["job"] == "lint")
            lint_scripts = [step["script"] for step in lint["steps"] if "script" in step]
            assert lint_scripts.count(block) == 1
            assert not any("upload" in str(step) or "publish" in step for step in lint["steps"])
            # A deploy installs the lock its commit holds.
            later = yaml.safe_dump(unticked[1:])
            assert "uv lock" not in later and "haute ci lock" not in later
            assert self._SYNC in later
            # No checkout of a check or of the lock run is kept signed in: neither pushes.
            assert "persistCredentials" not in yaml.safe_dump([validate, *ticked])

    def test_the_azure_devops_lock_job_runs_on_the_projects_runner(self) -> None:
        for generate in self._GENERATORS:
            files = generate("azure-devops", requirements_lock=True, runner="pricing-linux")
            [stage] = self._azure(files)[1]
            assert stage["jobs"][0]["pool"] == {"name": "pricing-linux"}

    def test_a_pipeline_that_is_not_the_generated_one_is_refused(self) -> None:
        from haute._scaffold import _azure_devops_with_lock_run

        with pytest.raises(RuntimeError, match="has no Validate stage"):
            _azure_devops_with_lock_run("trigger: none\n\nstages:\n  - stage: Other\n", "3.11")

    def test_a_project_without_ci_has_nothing_to_lock_in(self) -> None:
        assert ci_files("databricks", "none", requirements_lock=True) == {}


class TestProductionReleasesWhatStagingRuns:
    """Each deploy stage built its own image, or logged its own model, so what the smoke
    test and the impact analysis checked was never what was released: on the Azure rig
    (2026-12-11) staging and production ran two digests of one commit. A promoting target
    releases what staging runs, and its production job builds nothing."""

    TARGET = "azure-container-apps"

    @classmethod
    def _production(cls, ci: str, target: str | None = None) -> tuple[list[str], list[str], str]:
        """The production job on *ci*: its steps' names, its commands, and its text."""
        files = ci_files(target or cls.TARGET, ci)
        if ci == "github":
            workflow = yaml.safe_load(files[".github/workflows/deploy-production.yml"])
            steps = workflow["jobs"]["deploy-production"]["steps"]
            names = [str(step.get("name", "")) for step in steps]
            commands = [str(step["run"]) for step in steps if "run" in step]
            return names, commands, yaml.safe_dump(workflow["jobs"]["deploy-production"])
        if ci == "gitlab":
            job = yaml.safe_load(files[".gitlab-ci.yml"])["deploy-production"]
            return [], [str(line) for line in job["script"]], yaml.safe_dump(job)
        (stage,) = [
            stage
            for stage in _azure_stages(files["azure-pipelines.yml"])
            if stage["stage"] == "DeployProduction"
        ]
        steps = stage["jobs"][0]["strategy"]["runOnce"]["deploy"]["steps"]
        names = [str(step.get("displayName", "")) for step in steps]
        commands = [
            str(step.get("script") or step.get("inputs", {}).get("inlineScript", ""))
            for step in steps
            if "script" in step or step.get("task") == "AzureCLI@2"
        ]
        return names, commands, yaml.safe_dump(stage)

    #: What each provider's production job releases: the impact analysis's record, as the
    #: job is handed it, recording the release; on GitLab held to the code it is run with.
    RELEASES = {
        "github": "uv run haute deploy --from-staging checked.json --record released.json",
        "gitlab": (
            'uv run haute deploy --from-staging checked.json --release-code "$HAUTE_RELEASE_CODE"'
            " --record released.json"
        ),
        "azure-devops": (
            "uv run haute deploy --from-staging "
            "$(Pipeline.Workspace)/checked-release/checked.json --record released.json"
        ),
    }

    @pytest.mark.parametrize("target", PROMOTING_TARGETS)
    @pytest.mark.parametrize("ci", ["github", "gitlab", "azure-devops"])
    def test_the_production_job_releases_the_checked_record(self, ci: str, target: str) -> None:
        _, commands, _ = self._production(ci, target)

        deploys = [
            line.strip()
            for command in commands
            for line in command.splitlines()
            if "haute deploy" in line
        ]
        assert deploys == [self.RELEASES[ci]]

    @pytest.mark.parametrize("ci", ["github", "gitlab", "azure-devops"])
    def test_it_builds_nothing_so_it_logs_in_to_no_registry(self, ci: str) -> None:
        names, commands, text = self._production(ci)

        assert "Log in to the registry" not in names
        assert "docker login" not in text and "az acr login" not in text
        # GitLab's deploy jobs build in the Docker service the hidden job gives them.
        assert "extends" not in text or ".docker" not in text

    @pytest.mark.parametrize("ci", ["github", "gitlab", "azure-devops"])
    def test_it_resolves_no_pipeline_so_it_is_given_no_mlflow_credentials(self, ci: str) -> None:
        _, _, text = self._production(ci)

        assert "DATABRICKS_MLFLOW" not in text

    @pytest.mark.parametrize("target", PROMOTING_TARGETS)
    @pytest.mark.parametrize("ci", ["github", "gitlab", "azure-devops"])
    def test_staging_still_builds(self, ci: str, target: str) -> None:
        files = ci_files(target, ci)
        text = "\n".join(files.values())

        assert 'uv run haute deploy --endpoint-suffix "-staging"' in text
        assert text.count("haute deploy --from-staging") == 1

    @pytest.mark.parametrize("target", PROMOTING_TARGETS)
    def test_github_s_job_checks_out_the_commit_verify_checked(self, target: str) -> None:
        """Production is a workflow of its own there, started from the branch's head, which
        may be a later commit that staged nothing (a README): the job releases the commit of
        the run `verify` checked, and the command refuses a record of another commit."""
        names, _, text = self._production("github", target)
        workflow = yaml.safe_load(
            ci_files(target, "github")[".github/workflows/deploy-production.yml"]
        )
        checkout = workflow["jobs"]["deploy-production"]["steps"][0]

        assert checkout["with"]["ref"] == "${{ needs.verify.outputs.commit }}"
        assert "Verify commit matches staged SHA" not in names
        assert "inputs.sha" not in text and "github.sha" not in text

    def test_a_databricks_production_job_keeps_the_secrets_the_release_needs(self) -> None:
        """The copy reads and writes the registry and the endpoint is pointed at the copy:
        MLflow's pair and the serving pair, on every provider."""
        for ci in ("github", "gitlab", "azure-devops"):
            _, _, text = self._production(ci, "databricks")
            for secret in ci_secret_names("databricks", ci):
                assert secret in text, (ci, secret)

    @pytest.mark.parametrize("ci", ["github", "gitlab", "azure-devops"])
    @pytest.mark.parametrize("target", [t for t in TARGETS if t not in PROMOTING_TARGETS])
    def test_every_other_target_s_production_job_still_builds(self, ci: str, target: str) -> None:
        _, commands, _ = self._production(ci, target)

        deploys = [
            line.strip()
            for command in commands
            for line in command.splitlines()
            if "haute deploy" in line
        ]
        assert deploys == ["uv run haute deploy"]


# ── One checked release per run (specs/deploy) ────────────────────────────────


_PROVIDERS = ("github", "gitlab", "azure-devops")


def _ci_files_of(ci: str, target: str) -> tuple[str, dict[str, str]]:
    """*ci* and its generated files for *target*: the arguments of :func:`_staging_commands`."""
    return ci, ci_files(target, ci)


def _staging_job(ci: str, files: dict[str, str]) -> dict[str, Any]:
    """The one job of *files*, *ci*'s set, that deploys staging and checks it."""
    if ci == "github":
        workflow = yaml.safe_load(files[".github/workflows/deploy-staging.yml"])
        assert list(workflow["jobs"]) == ["validate", "staging"]
        return workflow["jobs"]["staging"]
    if ci == "gitlab":
        return yaml.safe_load(files[".gitlab-ci.yml"])["staging"]
    (stage,) = [s for s in _azure_stages(files["azure-pipelines.yml"]) if s["stage"] == "Staging"]
    (job,) = stage["jobs"]
    return job


def _staging_steps(ci: str, files: dict[str, str]) -> list[Any]:
    """The staging job's steps: GitLab's script entries, the others' steps."""
    job = _staging_job(ci, files)
    if ci == "github":
        return job["steps"]
    if ci == "gitlab":
        return job["script"]
    return job["strategy"]["runOnce"]["deploy"]["steps"]


def _script_of(ci: str, step: Any) -> str:
    """What a step of *ci* runs: its script, an ``AzureCLI@2`` task's inline one included."""
    if ci == "gitlab":
        return str(step)
    if ci == "github":
        return str(step.get("run", ""))
    return str(step.get("script") or step.get("inputs", {}).get("inlineScript", ""))


def _staging_commands(ci: str, files: dict[str, str]) -> list[str]:
    """Every ``haute`` command the staging job runs, in order (a registry login's read of its
    host aside, which is no line of its own)."""
    return [
        line.strip()
        for step in _staging_steps(ci, files)
        for line in _script_of(ci, step).splitlines()
        if line.strip().startswith("uv run haute")
    ]


class TestOneCheckedReleasePerRun:
    """Each provider's one staging job deploys staging, smoke-tests it and compares it with
    production, a promoting target's steps handing the release record on as files, and once it
    has passed publishes the impact analysis's record with its report as ``checked-release``, by
    the job and step ``haute ci check-run`` looks for (specs/deploy, One checked release per
    run)."""

    CHAINED = [
        'uv run haute deploy --endpoint-suffix "-staging" --record staged.json',
        "uv run haute smoke --staged staged.json --record smoked.json",
        "uv run haute impact --staged smoked.json --record checked.json",
    ]
    TOKENS = {
        "github": {"GITHUB_TOKEN": "${{ github.token }}"},
        "azure-devops": {"SYSTEM_ACCESSTOKEN": "$(System.AccessToken)"},
    }

    @pytest.mark.parametrize("target", PROMOTING_TARGETS)
    @pytest.mark.parametrize("ci", _PROVIDERS)
    def test_a_promoting_targets_steps_hand_the_record_on(self, ci: str, target: str) -> None:
        # GitLab binds a release by its release code, so it runs no check-run.
        check_run = [] if ci == "gitlab" else ["uv run haute ci check-run"]

        assert _staging_commands(*_ci_files_of(ci, target)) == [*check_run, *self.CHAINED]

    @pytest.mark.parametrize("target", PROMOTING_TARGETS)
    @pytest.mark.parametrize("ci", ["github", "azure-devops"])
    def test_check_run_comes_before_anything_that_reaches_staging(
        self, ci: str, target: str
    ) -> None:
        steps = _staging_steps(*_ci_files_of(ci, target))
        scripts = [_script_of(ci, step) for step in steps]
        first = scripts.index("uv run haute ci check-run")

        assert steps[first]["env"] == self.TOKENS[ci]
        # Before it the job only sets itself up: checks out and installs.
        for step in steps[:first]:
            if ci == "github":
                assert step["uses"].startswith(("actions/checkout@", "./.github/actions/setup"))
            else:
                assert (
                    step == {"download": "none"}
                    or "checkout" in step
                    or step.get("task") == "UsePythonVersion@0"
                    or step.get("displayName") == "Install dependencies"
                ), step

    @pytest.mark.parametrize("target", [t for t in TARGETS if t not in PROMOTING_TARGETS])
    @pytest.mark.parametrize("ci", _PROVIDERS)
    def test_every_other_targets_job_records_nothing(self, ci: str, target: str) -> None:
        files = ci_files(target, ci)
        checks = (
            []
            if target in BUILD_AND_PUSH_ONLY_TARGETS
            else ["uv run haute smoke", "uv run haute impact"]
        )

        assert _staging_commands(ci, files) == [
            'uv run haute deploy --endpoint-suffix "-staging"',
            *checks,
        ]
        text = "".join(files.values())
        for held in ("--record", "--staged", "check-run", CHECKED_RELEASE_ARTIFACT):
            assert held not in text, held

    @pytest.mark.parametrize("target", PROMOTING_TARGETS)
    def test_github_publishes_the_checked_release_on_success_alone(self, target: str) -> None:
        job = _staging_job(*_ci_files_of("github", target))
        steps = job["steps"]
        names = [step.get("name") for step in steps]
        publish = steps[names.index(PUBLISH_STEP_NAME)]
        report = steps[names.index("Upload impact report")]

        assert job["name"] == STAGING_JOB_NAME
        assert job["permissions"] == {"actions": "read", "contents": "read"}
        assert "if" not in publish
        assert publish["uses"].startswith("actions/upload-artifact@")
        assert publish["with"] == {
            "name": CHECKED_RELEASE_ARTIFACT,
            "path": "checked.json\nimpact_report.md\n",
            "overwrite": False,
            "if-no-files-found": "error",
        }
        assert report["if"] == "failure()"
        assert report["with"] == {
            "name": "impact-report-${{ github.run_attempt }}",
            "path": "impact_report.md",
        }
        impact = next(i for i, step in enumerate(steps) if "haute impact" in step.get("run", ""))
        assert impact < names.index(PUBLISH_STEP_NAME)
        # No other step runs past a failure.
        assert [step.get("if") for step in steps if "if" in step] == ["failure()"]

    @pytest.mark.parametrize(
        "target",
        [t for t in TARGETS if t not in (*PROMOTING_TARGETS, *BUILD_AND_PUSH_ONLY_TARGETS)],
    )
    def test_github_keeps_another_targets_report_whether_it_passes_or_fails(
        self, target: str
    ) -> None:
        job = _staging_job(*_ci_files_of("github", target))
        names = [step.get("name") for step in job["steps"]]
        report = job["steps"][names.index("Upload impact report")]

        assert "permissions" not in job
        assert PUBLISH_STEP_NAME not in names
        assert report["if"] == "always()"
        assert report["with"]["name"] == "impact-report-${{ github.run_attempt }}"

    @pytest.mark.parametrize("target", PROMOTING_TARGETS)
    def test_azure_devops_publishes_the_checked_release_on_success_alone(
        self, target: str, tmp_path: Path
    ) -> None:
        job = _staging_job(*_ci_files_of("azure-devops", target))
        steps = job["strategy"]["runOnce"]["deploy"]["steps"]
        names = [step.get("displayName") for step in steps]
        publish = names.index(PUBLISH_STEP_NAME)

        assert job["displayName"] == STAGING_JOB_NAME
        assert steps[publish] == {
            "publish": CHECKED_RELEASE_ARTIFACT,
            "artifact": CHECKED_RELEASE_ARTIFACT,
            "displayName": PUBLISH_STEP_NAME,
            "condition": "succeeded()",
        }
        assert steps[names.index("Publish the impact report")] == {
            "publish": "impact_report.md",
            "artifact": "impact-report-$(System.JobAttempt)",
            "displayName": "Publish the impact report",
            "condition": "and(failed(), eq(variables.hauteImpactReport, 'yes'))",
        }
        # The report is published on a failure only once a step has seen it: a job stopped
        # before the impact analysis (check-run refusing, say) has none, and a publish of a
        # missing file fails (the rehearsal rig, 13 December 2026).
        look = steps[names.index("Look for the impact report")]
        assert look["condition"] == "failed()"
        for written, said in (
            (False, ""),
            (True, "##vso[task.setvariable variable=hauteImpactReport]yes"),
        ):
            folder = tmp_path / f"report-{written}"
            folder.mkdir()
            if written:
                (folder / "impact_report.md").write_text("# Report\n", encoding="utf-8")
            ran = subprocess.run(
                [posix_shell(), "-c", look["script"]], cwd=folder, capture_output=True, text=True
            )
            assert (ran.returncode, ran.stdout.strip()) == (0, said)
        # The folder it publishes holds the impact analysis's record and its report.
        (tmp_path / "checked.json").write_text("{}\n", encoding="utf-8")
        (tmp_path / "impact_report.md").write_text("# Release code\n", encoding="utf-8")
        gather = steps[publish - 1]
        assert "condition" not in gather
        subprocess.run([posix_shell(), "-c", gather["script"]], cwd=tmp_path, check=True)
        folder = tmp_path / CHECKED_RELEASE_ARTIFACT
        assert sorted(path.name for path in folder.iterdir()) == [
            "checked.json",
            "impact_report.md",
        ]

    @pytest.mark.parametrize("target", [t for t in TARGETS if t not in BUILD_AND_PUSH_ONLY_TARGETS])
    def test_gitlab_keeps_the_jobs_record_and_report_whether_it_passes_or_fails(
        self, target: str
    ) -> None:
        job = _staging_job(*_ci_files_of("gitlab", target))
        kept = (
            ["checked.json", "impact_report.md"]
            if target in PROMOTING_TARGETS
            else ["impact_report.md"]
        )

        assert job["stage"] == "staging"
        assert job["resource_group"] == "deploy"
        assert job["artifacts"] == {"when": "always", "paths": kept}


class TestAzureDevOpsStagingIsOneLockedDeployment:
    """Azure DevOps' ``Staging`` stage is one deployment job under the ``staging`` environment,
    whose exclusive lock, with the file's ``lockBehavior: sequential``, lets one run at a time
    change or check staging; ``DeployProduction`` takes the ``checked-release`` artifact alone."""

    @pytest.mark.parametrize("target", TARGETS)
    def test_staging_is_one_deployment_under_the_staging_environment(self, target: str) -> None:
        document = yaml.safe_load(azure_devops_yml(target))
        stages = {stage["stage"]: stage for stage in document["stages"]}
        (job,) = stages["Staging"]["jobs"]

        assert document["lockBehavior"] == "sequential"
        assert list(stages) == ["Validate", "Staging", "DeployProduction"]
        assert stages["Staging"]["dependsOn"] == "Validate"
        assert stages["Staging"]["condition"] == (
            "and(succeeded(), eq(variables['Build.SourceBranch'], 'refs/heads/main'))"
        )
        assert (job["deployment"], job["displayName"], job["environment"]) == (
            "staging",
            STAGING_JOB_NAME,
            "staging",
        )
        assert job["strategy"]["runOnce"]["deploy"]["steps"][0] == {"download": "none"}
        assert stages["DeployProduction"]["dependsOn"] == "Staging"

    @pytest.mark.parametrize("target", PROMOTING_TARGETS)
    def test_production_downloads_the_checked_release_alone_and_releases_it(
        self, target: str
    ) -> None:
        stages = {s["stage"]: s for s in yaml.safe_load(azure_devops_yml(target))["stages"]}
        steps = stages["DeployProduction"]["jobs"][0]["strategy"]["runOnce"]["deploy"]["steps"]
        names = [step.get("displayName") for step in steps]
        deploy = steps[names.index("Deploy production")]

        assert [step for step in steps if "download" in step] == [
            {"download": "current", "artifact": CHECKED_RELEASE_ARTIFACT}
        ]
        assert steps[0] == {"download": "current", "artifact": CHECKED_RELEASE_ARTIFACT}
        assert steps[1] == {"checkout": "self", "persistCredentials": True, "fetchDepth": 0}
        assert _script_of("azure-devops", deploy).splitlines()[-1] == (
            "uv run haute deploy --from-staging "
            "$(Pipeline.Workspace)/checked-release/checked.json --record released.json"
        )
        assert steps[names.index("Publish the release record")] == {
            "publish": "released.json",
            "artifact": "production-release-$(System.JobAttempt)",
            "displayName": "Publish the release record",
        }
        assert (
            names.index("Deploy production")
            < names.index("Publish the release record")
            < names.index("Tag release")
        )


class TestGitlabProductionTakesTheStagingJobsRecord:
    """GitLab's production job needs the ``staging`` job alone, so it is given that job's
    artifacts and no other's, and releases its record held to ``HAUTE_RELEASE_CODE``."""

    @pytest.mark.parametrize("target", PROMOTING_TARGETS)
    def test_it_needs_the_staging_job_alone_and_passes_the_release_code(self, target: str) -> None:
        production = yaml.safe_load(gitlab_ci_yml(target))["deploy-production"]
        release, tag = production["script"]

        assert production["needs"] == [{"job": "staging", "artifacts": True}]
        assert production["variables"]["GIT_DEPTH"] == "0"
        assert release == (
            "uv run haute deploy --from-staging checked.json "
            '--release-code "$HAUTE_RELEASE_CODE" --record released.json'
        )
        assert tag.splitlines()[:2] == [
            "set -eo pipefail",
            'TAG="$(uv run haute ci release-tag released.json | tail -n 1)"',
        ]
        assert production["artifacts"] == {"when": "always", "paths": ["released.json"]}
        assert production["when"] == "manual"


class TestGithubProductionReleasesTheRunsCheckedRelease:
    """GitHub's production workflow of a promoting target is started with the Deploy run to
    release; its ``verify`` job, holding no secret, checks the run and hands its commit and
    record on, and the production job releases what it was handed (specs/deploy, Starting
    production)."""

    @staticmethod
    def _text(target: str) -> str:
        return ci_files(target, "github")[".github/workflows/deploy-production.yml"]

    @pytest.mark.parametrize("target", PROMOTING_TARGETS)
    def test_it_is_started_with_the_run_to_release(self, target: str) -> None:
        workflow = yaml.safe_load(self._text(target))
        inputs = workflow[True]["workflow_dispatch"]["inputs"]

        assert list(inputs) == ["run"]
        assert (inputs["run"]["required"], inputs["run"]["type"]) == (True, "string")
        assert workflow["permissions"] == {"contents": "write"}
        assert list(workflow["jobs"]) == ["verify", "deploy-production"]

    @pytest.mark.parametrize("target", PROMOTING_TARGETS)
    def test_verify_holds_no_secret_no_environment_and_the_input_as_a_value(
        self, target: str
    ) -> None:
        # Production named an environment, whose secrets and reviewers are the production
        # job's alone.
        text = ci_files(target, "github", production_environment="production-approval")[
            ".github/workflows/deploy-production.yml"
        ]
        jobs = yaml.safe_load(text)["jobs"]
        verify = jobs["verify"]
        (step,) = verify["steps"]

        assert jobs["deploy-production"]["environment"] == "production-approval"
        assert verify["permissions"] == {"actions": "read", "contents": "read"}
        assert "environment" not in verify and "env" not in verify
        assert "secrets." not in yaml.safe_dump(verify)
        assert step["shell"] == "python3 {0}"
        assert step["env"] == {"GITHUB_TOKEN": "${{ github.token }}", "RUN": "${{ inputs.run }}"}
        assert step["run"] == _GITHUB_VERIFY_SCRIPT
        # The input reaches the script as an environment value alone, never written into it.
        assert "${{" not in step["run"]
        assert text.count("inputs.run") == 1
        assert verify["outputs"] == {
            "commit": f"${{{{ steps.{step['id']}.outputs.commit }}}}",
            "record": f"${{{{ steps.{step['id']}.outputs.record }}}}",
        }

    @pytest.mark.parametrize("target", PROMOTING_TARGETS)
    def test_production_releases_what_verify_handed_it_and_calls_no_api(self, target: str) -> None:
        job = yaml.safe_load(self._text(target))["jobs"]["deploy-production"]
        steps = job["steps"]
        names = [step.get("name") for step in steps]
        upload = steps[names.index("Upload release record")]

        assert job["needs"] == "verify"
        # The whole history, which holding the release to production's commit needs.
        assert steps[0]["with"] == {"ref": "${{ needs.verify.outputs.commit }}", "fetch-depth": 0}
        for step in steps:
            assert "download-artifact" not in step.get("uses", "")
            for calling in ("curl", "wget", "gh ", "api.github.com", "GITHUB_API_URL"):
                assert calling not in str(step.get("run", "")), step
        assert "github.token" not in yaml.safe_dump(job)
        assert upload["with"] == {
            "name": "production-release-${{ github.run_attempt }}",
            "path": "released.json",
            "if-no-files-found": "error",
        }
        assert (
            names.index("Release to production what the run checked")
            < names.index("Upload release record")
            < names.index("Tag release")
        )

    def test_the_record_is_written_as_verify_handed_it(self, tmp_path: Path) -> None:
        steps = yaml.safe_load(self._text("databricks"))["jobs"]["deploy-production"]["steps"]
        (write,) = [step for step in steps if step.get("name") == "Write the checked release"]
        record = '{"commit":"abc","note":"it\'s $HOME and %s","staging":{"kind":"model_version"}}'

        subprocess.run(
            [posix_shell(), "-c", write["run"]],
            cwd=tmp_path,
            env={**os.environ, "RECORD": record},
            check=True,
        )

        assert write["env"] == {"RECORD": "${{ needs.verify.outputs.record }}"}
        assert (tmp_path / "checked.json").read_bytes() == record.encode("utf-8")


# ── The verify script against a stand-in of GitHub's API ──────────────────────

_REPOSITORY = "pricing/motor"
_RUN_ID = "4242"
_RUN_COMMIT = "0123456789abcdef0123456789abcdef01234567"
_TOKEN = "ghs_standintoken"
#: The impact analysis's record as ``haute impact --record`` writes it: canonical JSON, one line.
_CHECKED = f'{{"commit":"{_RUN_COMMIT}","format":1,"release_code":"1a2b3c4d","step":"checked"}}'


def _zipped(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return buffer.getvalue()


class _GithubApi:
    """A stand-in of GitHub's API for one Deploy run, served on a local port: each request
    path's answer, a run that passes every check to begin with, and every request it was sent,
    with its headers. The archive's redirect goes to another path of its own, the storage."""

    def __init__(self) -> None:
        self.answers: dict[str, tuple[int, dict[str, str], bytes]] = {}
        self.asked: list[tuple[str, dict[str, str]]] = []
        #: Paths answered never: the request waits until the stand-in closes.
        self.stalled: set[str] = set()
        self._closing = threading.Event()
        api = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                api.asked.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
                if self.path in api.stalled:
                    api._closing.wait(60)
                    return
                status, headers, body = api.answers.get(
                    self.path, (404, {}, b'{"message": "Not Found"}')
                )
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:
                pass

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        repository = f"/repos/{_REPOSITORY}"
        self.workflow = f"{repository}/actions/workflows/deploy-staging.yml"
        self.run = f"{repository}/actions/runs/{_RUN_ID}"
        self.compare = f"{repository}/compare/{_RUN_COMMIT}...main"
        self.artifacts = f"{self.run}/artifacts?name=checked-release"
        self.archive = f"{repository}/actions/artifacts/9/zip"
        self.storage = "/storage/artifact-9.zip?sig=signed"
        self._passing()

    def jobs(self, page: int) -> str:
        return f"{self.run}/jobs?per_page=100&page={page}"

    def answer(self, path: str, document: object, status: int = 200) -> None:
        body = json.dumps(document).encode("utf-8")
        self.answers[path] = (status, {"Content-Type": "application/json"}, body)

    def edit(self, path: str, **fields: object) -> None:
        """The JSON answer at *path* with *fields* changed."""
        status, _, body = self.answers[path]
        self.answer(path, {**json.loads(body), **fields}, status)

    def artifact(self, **fields: object) -> dict[str, object]:
        return {
            "id": 9,
            "name": "checked-release",
            "expired": False,
            "archive_download_url": f"{self.url}{self.archive}",
            **fields,
        }

    def holds(self, files: dict[str, str]) -> None:
        """The archive's storage answering with a zip of *files*."""
        self.answers[self.storage] = (200, {"Content-Type": "application/zip"}, _zipped(files))

    def _passing(self) -> None:
        self.answer(self.workflow, {"id": 77, "path": ".github/workflows/deploy-staging.yml"})
        self.answer(
            self.run,
            {
                "id": int(_RUN_ID),
                "workflow_id": 77,
                "head_branch": "main",
                "head_sha": _RUN_COMMIT,
                "head_repository": {"full_name": _REPOSITORY},
                "run_attempt": 2,
            },
        )
        self.answer(self.compare, {"status": "ahead", "base_commit": {"sha": _RUN_COMMIT}})
        # The latest attempt's jobs over two pages, the staging job on the second.
        lint = {"name": "Validate / Lint & Format", "conclusion": "success"}
        self.answer(self.jobs(1), {"total_count": 2, "jobs": [lint]})
        self.answer(
            self.jobs(2), {"total_count": 2, "jobs": [{"name": "Staging", "conclusion": "success"}]}
        )
        self.answer(self.artifacts, {"total_count": 1, "artifacts": [self.artifact()]})
        self.answers[self.archive] = (302, {"Location": f"{self.url}{self.storage}"}, b"")
        self.holds({"checked.json": f"{_CHECKED}\n", "impact_report.md": "# Release code\n"})

    def close(self) -> None:
        self._closing.set()
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def github_api() -> Iterator[_GithubApi]:
    api = _GithubApi()
    try:
        yield api
    finally:
        api.close()


def _verify_script() -> str:
    """The verify step's script, taken out of the generated production workflow."""
    text = ci_files("databricks", "github")[".github/workflows/deploy-production.yml"]
    (step,) = yaml.safe_load(text)["jobs"]["verify"]["steps"]
    assert step["shell"] == "python3 {0}"
    return str(step["run"])


def _run_verify(
    api: _GithubApi, tmp_path: Path, given: str = _RUN_ID, script: str | None = None
) -> tuple[subprocess.CompletedProcess[str], str]:
    """The verify script run with this interpreter as GitHub runs the step, against *api*,
    started with *given*: its result, and what it wrote to ``GITHUB_OUTPUT``."""
    (tmp_path / "verify.py").write_text(
        _verify_script() if script is None else script, encoding="utf-8", newline="\n"
    )
    output = tmp_path / "github_output"
    output.write_text("", encoding="utf-8")
    environment = {k: v for k, v in os.environ.items() if not k.upper().endswith("_PROXY")}
    environment.update(
        GITHUB_API_URL=api.url,
        GITHUB_REPOSITORY=_REPOSITORY,
        GITHUB_TOKEN=_TOKEN,
        GITHUB_OUTPUT=str(output),
        RUN=given,
        # The stand-in is local: no proxy, from the environment or the system's settings.
        NO_PROXY="127.0.0.1",
    )
    result = subprocess.run(
        [sys.executable, "verify.py"],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    return result, output.read_text(encoding="utf-8")


def _staging_failed_after_passing(api: _GithubApi) -> None:
    """The run's first attempt passed its staging job and the latest, the run's own, failed it:
    the latest is what is released."""
    passed = {"total_count": 1, "jobs": [{"name": "Staging", "conclusion": "success"}]}
    api.answer(f"{api.run}/attempts/1/jobs?per_page=100&page=1", passed)
    failed = {"total_count": 2, "jobs": [{"name": "Staging", "conclusion": "failure"}]}
    api.answer(api.jobs(2), failed)


#: Each run the verify script refuses: what changes in the stand-in's passing run, the input it
#: is started with, and the words its refusal names the check in.
_REFUSALS: dict[str, tuple[Callable[[_GithubApi], None], str, str]] = {
    "neither an ID nor an address": (lambda api: None, "release 4242", "given as 'release 4242'"),
    "a pull request's address": (
        lambda api: None,
        f"https://github.com/{_REPOSITORY}/pull/4242",
        "is given as",
    ),
    "a run of another workflow": (
        lambda api: api.edit(api.run, workflow_id=78),
        _RUN_ID,
        "is not a run of deploy-staging.yml",
    ),
    "a run of another branch": (
        lambda api: api.edit(api.run, head_branch="feature"),
        _RUN_ID,
        'ran on "feature", not main',
    ),
    "a run from another repository": (
        lambda api: api.edit(api.run, head_repository={"full_name": "fork/motor"}),
        _RUN_ID,
        'ran from "fork/motor"',
    ),
    "a commit main is ahead of no longer": (
        lambda api: api.edit(api.compare, status="behind"),
        _RUN_ID,
        'as "behind"',
    ),
    "a commit main diverged from": (
        lambda api: api.edit(api.compare, status="diverged"),
        _RUN_ID,
        'as "diverged"',
    ),
    "a staging job that failed in the latest attempt after an earlier passed": (
        lambda api: _staging_failed_after_passing(api),
        _RUN_ID,
        'concluded "failure"',
    ),
    "no staging job": (
        lambda api: api.answer(
            api.jobs(2), {"total_count": 2, "jobs": [{"name": "Deploy", "conclusion": "success"}]}
        ),
        _RUN_ID,
        "holds 0 Staging jobs",
    ),
    "no checked-release": (
        lambda api: api.answer(api.artifacts, {"total_count": 0, "artifacts": []}),
        _RUN_ID,
        "holds no checked-release artifact",
    ),
    "two checked-release": (
        lambda api: api.answer(
            api.artifacts,
            {"total_count": 2, "artifacts": [api.artifact(), api.artifact(id=10)]},
        ),
        _RUN_ID,
        "holds 2 checked-release artifacts",
    ),
    "an expired checked-release": (
        lambda api: api.answer(
            api.artifacts, {"total_count": 1, "artifacts": [api.artifact(expired=True)]}
        ),
        _RUN_ID,
        "has expired",
    ),
    "an archive off GitHub's API": (
        lambda api: api.answer(
            api.artifacts,
            {
                "total_count": 1,
                "artifacts": [api.artifact(archive_download_url="https://elsewhere.test/zip")],
            },
        ),
        _RUN_ID,
        "not on GitHub's API",
    ),
    "an archive without checked.json": (
        lambda api: api.holds({"impact_report.md": "# Release code\n"}),
        _RUN_ID,
        "holds no checked.json",
    ),
    "an archive that is not a zip": (
        lambda api: api.answers.__setitem__(api.storage, (200, {}, b"not a zip archive")),
        _RUN_ID,
        "is not a zip archive holding checked.json",
    ),
    "a record of more than one line": (
        lambda api: api.holds({"checked.json": '{\n  "step": "checked"\n}\n'}),
        _RUN_ID,
        "is not one line",
    ),
    "a 401": (
        lambda api: api.answer(api.run, {"message": "Bad credentials"}, 401),
        _RUN_ID,
        "HTTP 401 to the request for run 4242: Bad credentials",
    ),
    "a 404": (
        lambda api: api.answer(api.workflow, {"message": "Not Found"}, 404),
        _RUN_ID,
        "HTTP 404 to the request for the workflow deploy-staging.yml",
    ),
    "a 500": (
        lambda api: api.answer(api.jobs(1), {"message": "Server Error"}, 500),
        _RUN_ID,
        "HTTP 500 to the request for the jobs of run 4242's latest attempt",
    ),
    "a 403 from the storage": (
        lambda api: api.answer(api.storage, {"message": "Signature expired"}, 403),
        _RUN_ID,
        "HTTP 403 to the request for the archive",
    ),
    "an answer that is not JSON": (
        lambda api: api.answers.__setitem__(api.run, (200, {}, b"<html>sign in</html>")),
        _RUN_ID,
        "request for run 4242 is not JSON",
    ),
}


class TestGithubVerifyScript:
    """The production workflow's verify script, taken out of the generated workflow and run
    with this interpreter against a stand-in of GitHub's API on a local port: it refuses with
    nothing written to ``GITHUB_OUTPUT``, and for a run that passes writes exactly the compare's
    commit and the downloaded record, the storage address asked for without the token."""

    @pytest.mark.parametrize(
        "given",
        [
            _RUN_ID,
            f"https://github.com/{_REPOSITORY}/actions/runs/{_RUN_ID}",
            f" https://github.com/{_REPOSITORY}/actions/runs/{_RUN_ID}/attempts/2\n",
        ],
        ids=["id", "address", "attempt-address"],
    )
    def test_a_run_that_passes_hands_on_its_commit_and_record(
        self, github_api: _GithubApi, tmp_path: Path, given: str
    ) -> None:
        result, output = _run_verify(github_api, tmp_path, given)

        assert result.returncode == 0, result.stderr
        assert output == f"commit={_RUN_COMMIT}\nrecord={_CHECKED}\n"
        asked = [path for path, _ in github_api.asked]
        assert asked == [
            github_api.workflow,
            github_api.run,
            github_api.compare,
            github_api.jobs(1),
            github_api.jobs(2),
            github_api.artifacts,
            github_api.archive,
            github_api.storage,
        ]
        # The token goes to GitHub's API alone: the archive's storage is asked without it.
        for path, headers in github_api.asked:
            expected = None if path == github_api.storage else f"Bearer {_TOKEN}"
            assert headers.get("authorization") == expected, path

    @pytest.mark.parametrize("case", sorted(_REFUSALS))
    def test_a_run_it_cannot_release_is_refused_with_nothing_written(
        self, github_api: _GithubApi, tmp_path: Path, case: str
    ) -> None:
        change, given, says = _REFUSALS[case]
        change(github_api)

        result, output = _run_verify(github_api, tmp_path, given)

        assert result.returncode == 1, result.stdout + result.stderr
        assert output == ""
        assert says in result.stderr, result.stderr
        assert "Traceback" not in result.stderr

    def test_an_answer_that_never_comes_is_refused(
        self, github_api: _GithubApi, tmp_path: Path
    ) -> None:
        github_api.stalled.add(github_api.compare)
        script = _verify_script()
        quick = script.replace("\nTIMEOUT = 30\n", "\nTIMEOUT = 1\n")
        assert quick != script

        result, output = _run_verify(github_api, tmp_path, script=quick)

        assert result.returncode == 1
        assert output == ""
        assert "gave no answer to the request for the compare" in result.stderr


def test_no_github_job_holding_a_secret_checks_out_a_commit_it_was_given() -> None:
    """Confirmation round of the second branch review, X3-2 and its workbench sibling: a job
    holding a secret checks out the run's own commit, or one a verify job holding no secret
    handed it after holding it to main, never a workflow's input; and no input is written
    into a script's text."""
    for files in _every_github_set():
        for path, text in files.items():
            if not path.startswith(".github/workflows/"):
                continue
            for name, job in yaml.safe_load(text).get("jobs", {}).items():
                holds_secret = "secrets." in json.dumps(job)
                if name == "verify":
                    assert not holds_secret, (path, name)
                for step in job.get("steps", []):
                    # An input reaches a script as an environment value, never as its text.
                    assert "inputs." not in str(step.get("run", "")), (path, name, step)
                    ref = (step.get("with") or {}).get("ref")
                    if not str(step.get("uses", "")).startswith("actions/checkout@") or not ref:
                        continue
                    assert "inputs." not in str(ref), (path, name, ref)
                    if holds_secret:
                        assert ref == "${{ needs.verify.outputs.commit }}", (path, name, ref)
                        assert job["needs"] == "verify", (path, name)


#: main's head, which the workbench's production rollout takes when no commit is given.
_HEAD = "fedcba9876543210fedcba9876543210fedcba98"


def _rollout_verify_script() -> str:
    """The verify step's script, taken out of the workbench's generated production workflow."""
    text = workbench_ci_files("azure-container-apps", "github", store="sqlserver")[
        ".github/workflows/release-production.yml"
    ]
    (step,) = yaml.safe_load(text)["jobs"]["verify"]["steps"]
    assert step["shell"] == "python3 {0}"
    return str(step["run"])


def _run_rollout_verify(
    api: _GithubApi, tmp_path: Path, given: str
) -> tuple[subprocess.CompletedProcess[str], str]:
    """The workbench verify script run as GitHub runs the step, against *api*, given *given*
    as the workflow's ``commit`` input and main's head as ``GITHUB_SHA``: its result, and what
    it wrote to ``GITHUB_OUTPUT``."""
    (tmp_path / "verify.py").write_text(_rollout_verify_script(), encoding="utf-8", newline="\n")
    output = tmp_path / "github_output"
    output.write_text("", encoding="utf-8")
    environment = {k: v for k, v in os.environ.items() if not k.upper().endswith("_PROXY")}
    environment.update(
        GITHUB_API_URL=api.url,
        GITHUB_REPOSITORY=_REPOSITORY,
        GITHUB_TOKEN=_TOKEN,
        GITHUB_OUTPUT=str(output),
        GITHUB_SHA=_HEAD,
        COMMIT=given,
        NO_PROXY="127.0.0.1",
    )
    result = subprocess.run(
        [sys.executable, "verify.py"],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    return result, output.read_text(encoding="utf-8")


def _commit_answers(api: _GithubApi) -> None:
    """GitHub's answers for the commit given by its first twelve digits, and for main's head."""
    repository = f"/repos/{_REPOSITORY}"
    api.answer(f"{repository}/commits/{_RUN_COMMIT[:12]}", {"sha": _RUN_COMMIT})
    api.answer(f"{repository}/commits/{_HEAD}", {"sha": _HEAD})
    api.answer(
        f"{repository}/compare/{_HEAD}...main",
        {"status": "identical", "base_commit": {"sha": _HEAD}},
    )


#: Each commit the workbench's verify step refuses: what changes in the stand-in, the input,
#: and the words of the refusal.
_ROLLOUT_REFUSALS: dict[str, tuple[Callable[[_GithubApi], None], str, str]] = {
    "not a commit id": (lambda api: None, "feature/rates", "given as 'feature/rates'"),
    "a commit main has not merged": (
        lambda api: api.edit(api.compare, status="diverged"),
        _RUN_COMMIT[:12],
        f'the commit {_RUN_COMMIT} is not on main (GitHub compares it with main as "diverged")',
    ),
    "a commit main dropped": (
        lambda api: api.edit(api.compare, status="behind"),
        _RUN_COMMIT[:12],
        'as "behind"',
    ),
    "no such commit": (lambda api: None, "abcdef1234567", "HTTP 404"),
    "an answer naming another commit": (
        lambda api: api.answer(f"/repos/{_REPOSITORY}/commits/{_RUN_COMMIT[:12]}", {"sha": _HEAD}),
        _RUN_COMMIT[:12],
        "its sha is",
    ),
}


class TestGithubRolloutVerifyScript:
    """The workbench production workflow's verify step against a stand-in of GitHub's API: the
    commit given, or main's head, held to main before the production job, which holds the
    secrets, checks out anything."""

    @pytest.mark.parametrize(
        ("given", "commit"),
        [(_RUN_COMMIT[:12], _RUN_COMMIT), (f" {_RUN_COMMIT.upper()}\n", _RUN_COMMIT), ("", _HEAD)],
        ids=["shortened", "whole, as typed", "blank"],
    )
    def test_a_commit_main_holds_is_handed_on_whole(
        self, github_api: _GithubApi, tmp_path: Path, given: str, commit: str
    ) -> None:
        _commit_answers(github_api)
        github_api.answer(f"/repos/{_REPOSITORY}/commits/{_RUN_COMMIT}", {"sha": _RUN_COMMIT})

        result, output = _run_rollout_verify(github_api, tmp_path, given)

        assert result.returncode == 0, result.stderr
        assert output == f"commit={commit}\n"
        asked = [path for path, _ in github_api.asked]
        assert asked[-1] == f"/repos/{_REPOSITORY}/compare/{commit}...main"
        for _path, headers in github_api.asked:
            assert headers.get("authorization") == f"Bearer {_TOKEN}"

    @pytest.mark.parametrize("case", sorted(_ROLLOUT_REFUSALS))
    def test_a_commit_it_cannot_roll_out_is_refused_with_nothing_written(
        self, github_api: _GithubApi, tmp_path: Path, case: str
    ) -> None:
        _commit_answers(github_api)
        change, given, says = _ROLLOUT_REFUSALS[case]
        change(github_api)

        result, output = _run_rollout_verify(github_api, tmp_path, given)

        assert result.returncode == 1, result.stdout + result.stderr
        assert output == ""
        assert "Production is not rolled out: " in result.stderr
        assert says in result.stderr, result.stderr
        assert "Traceback" not in result.stderr
