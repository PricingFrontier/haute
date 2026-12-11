# Deploy roadmap

## Scope

Bundling a pipeline, serving it and releasing it through the CI files Haute generates, as
[the deploy specification](../deploy/high-level.md) and [the pipeline and configuration
specification](../pipeline-config/high-level.md) describe them. The packages below come
from the owner's answers, on 11 December 2026, to the documentation review's questions about
the API Deployment pages: each started as a sentence a page could not say truthfully.

`DPL-15` waits for somewhere to run it: nobody here has an AWS or a Google Cloud account to
try a service update against. `DPL-17` is what the MLflow credentials' package left, and
waits for a project that needs it.

## Priorities

**Start with:** —

| Package | State | Priority | Outcome |
|---|---|---:|---|
| DPL-15 | Deferred | P3 | AWS ECS and GCP Cloud Run projects are released as an Azure Container Apps project is. |
| DPL-17 | Deferred | P3 | A project whose model comes from an MLflow server that needs a sign-in passes its pull-request check and deploys. |

## Planned improvements

### DPL-15 — AWS ECS and GCP Cloud Run are released as Azure Container Apps is
**Why:** Both targets stop at the pushed image, as Azure Container Apps did until its
deploy updated the container app, and their pages hand the service update, the smoke test
and the impact analysis to people. The
owner's decision of 11 December 2026 covers them, Azure first.

**Plan:** Give each target a service update beside Azure Container Apps'
(`src/haute/deploy/_azure_container_apps.py`): on ECS, a
task-definition revision with the new image and a service update that waits for the
service to settle; on Cloud Run, a new revision of the service. Each then leaves
`BUILD_AND_PUSH_ONLY_TARGETS` and its generated CI gains the smoke-test and
impact-analysis jobs.

**Acceptance:** For each target, a merge to `main` ends with the staging service running
the merged commit's image, a smoke-test job and an impact-analysis job that ran against
it, and a production job that updates the production service; a service that never serves
the new image is put back and fails the job; with one run against the platform itself.

**Dependencies:** None. Deferred until there is an AWS or a Google Cloud account to run
it against.

**Evidence:** `src/haute/deploy/_container.py::deploy_to_platform_container`;
`docs/deployment/targets/aws.md`, Step 3.

### DPL-17 — The jobs that resolve a pipeline can sign in to an MLflow server
**Why:** Read from the source. Every generated step that resolves a pipeline is given the
credentials MLflow on Databricks takes (`PIPELINE_READ_SECRETS`). A pipeline whose model or
optimiser result is chosen from an MLflow server reads the server's address from
`[mlflow] tracking_uri` in `haute.toml`, and haute reads no sign-in for it: one that needs a
user name and password or a token takes them from MLflow's own variables, which no generated
step is given. Such a project deploys from an analyst's machine and fails its checks in CI.

**Plan:** Decide which of MLflow's sign-in variables haute supports for a server, say so
where the editor's MLflow settings are specified, and add them to `PIPELINE_READ_SECRETS`,
which every generated step that resolves a pipeline already reads.

**Acceptance:** A pipeline whose model is chosen by run from an MLflow server behind a
sign-in passes `haute deploy --dry-run` in the generated validation job on each provider,
run against such a server.

**Dependencies:** None. Deferred until a project reads a server that needs a sign-in, which
gives something to run it against.

**Evidence:** `src/haute/_scaffold.py::PIPELINE_READ_SECRETS`;
`src/haute/modelling/_mlflow_settings.py`, which names no sign-in variable for a server.
