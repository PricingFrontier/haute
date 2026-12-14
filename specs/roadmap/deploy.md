# Deploy roadmap

## Scope

Bundling a pipeline, serving it and releasing it through the CI files Haute generates, as
[the deploy specification](../deploy/high-level.md) and [the pipeline and configuration
specification](../pipeline-config/high-level.md) describe them. The packages below come
from the owner's answers, on 11 December 2026, to the documentation review's questions about
the API Deployment pages: each started as a sentence a page could not say truthfully.

`DPL-15` waits for somewhere to run it: nobody here has an AWS or a Google Cloud account to
try a service update against. `DPL-17` is what the MLflow credentials' package left, and
waits for a project that needs it. `DPL-18` waits for the Databricks workspace the owner is
setting up (12 December 2026), and goes in a pull request of its own.

## Priorities

**Start with:** —

| Package | State | Priority | Outcome |
|---|---|---:|---|
| DPL-15 | Deferred | P3 | AWS ECS and GCP Cloud Run projects are released as an Azure Container Apps project is. |
| DPL-17 | Deferred | P3 | A project whose model comes from an MLflow server that needs a sign-in passes its pull-request check and deploys. |
| DPL-18 | Deferred | P2 | A Databricks project's release, staging then production from staging, has run from generated CI against a real workspace. |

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
`BUILD_AND_PUSH_ONLY_TARGETS` and its generated staging job gains the smoke-test and
impact-analysis steps.

**Acceptance:** For each target, a merge to `main` ends with the staging service running
the merged commit's image, a smoke test and an impact analysis that ran against it in the
staging job, and a production job that updates the production service; a service that never serves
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

### DPL-18 — The Databricks release runs against a workspace
**Why:** `haute deploy --from-staging` on Databricks (production serves the model version
staging serves) was built on 11 December 2026 and has met only stand-ins for the Databricks
SDK and MLflow. A stand-in cannot show what the SDK does behind a call: the first real
release would have failed on MLflow's process-global registry address, found only by
reading MLflow's source (`5568f8584`). The privileges the Databricks page names for a token
whose user does not own the registered models (`EXECUTE` on the staging model, `CREATE MODEL
VERSION` on the production one, `APPLY TAG` on both) are read from Databricks'
documentation, not tried. The owner confirmed the release's refusals on 12 December 2026: a
project naming no endpoint is refused; `--from-staging` refuses
`--model-name`, `--keep-build` and a pipeline file; a commit staging does not run is refused
in the Azure release's words; and a staging deploy now records the commit on the version,
so a token whose user does not own the model needs `APPLY TAG`. The branch's review
(12 December 2026) added pass tags the smoke and impact jobs wrote on the staging version,
which the production step required (codebase audit A10-1). The owner chose on 13 December
2026, after the second review (X4-2, X3-3), that one run of the pipeline hands a release record
from step to step and production releases exactly the version the run's impact analysis
checked, from that record, making a new copy on every run: a copy's tags, `source` and
`run_id` are written by whoever makes the version, so none can show a re-run its own copy, and
the pass tags are gone. The record names the staging version by the `id` and
`metastore_id` Unity Catalog gives it, read through the MLflow destination's workspace, and
the production step refuses to copy a version that no longer carries them; GitLab binds the
approval by the release code the impact report shows (the design review of 13 December
2026). The owner chose on
13 December 2026 that the model takes a request as its quotes, `{"inputs": [quote, ...]}`, and
answers with a list of rows, so MLflow builds no pandas frame (the second branch review's
X4-1: a frame refused a batch whose quotes left out different sections or whole numbers,
dropped quotes that gave no field, and answered an empty number as `NaN`). That has run only
in MLflow's own scoring server on Windows, not behind Model Serving, and Unity Catalog has not
yet registered a model whose signature is one object per quote.

**Plan:** On the owner's workspace, set up a project from the Databricks page as a reader
would, with tokens holding only the scopes it names, whose user does not own the registered
models and holds only the privileges it names, and run its generated CI on one provider: a
merge to `main`, then the production workflow. Then run the refusals from a terminal
against the same workspace. Fix what fails at its cause, and correct the page
where Databricks behaves otherwise.

**Acceptance:** From a generated CI job, with the page's scopes and privileges and no more:
a staging deploy registers a version tagged `haute_commit` and the staging endpoint serves
it; the production job copies that version into the production model with both MLflow
addresses set, tags the copy `haute_commit` and `haute_source`, and the production endpoint
serves it with nothing registered from a build; a second run of the production job makes a
second copy and serves it with the serving settings the job then holds; the production job
releases the version its run's impact analysis recorded, after another run has deployed
staging again; the production workflow refuses a run whose staging job did not pass and a run
of another workflow or branch; the staging record's version `id` and `metastore_id`, read with
the MLflow destination's token, are the ones the serving workspace reads for the version its
endpoint serves, with the privileges the page names and a serving token whose scopes are
`model-serving` and `unity-catalog:read`; a production run after the staging model
was renamed and a model made again under its name is refused before any copy; a token whose
user lacks `APPLY TAG` fails the staging
deploy with Databricks' reason; Unity Catalog registers the model with its signature of one
object per quote; and the staging endpoint, sent `inputs` from the page's own example,
answers a batch in which one quote leaves out a section and another a whole number with a
row per quote, as a container answers it, and answers two quotes that give no field as a
container does. Read what Unity Catalog keeps in a copy's `user_id`, `source` and `run_id`, and
whether any is written by Databricks alone, so a re-run could reuse its own copy.

**Dependencies:** The owner's Databricks workspace. This branch's Databricks release on
`main` (`docs-undoing-a-release`), since a package's branch is cut from `main`.

**Evidence:** `src/haute/deploy/_databricks_promotion.py::promote_to_endpoint`, `_copy` and
`tag_commit`; `src/haute/deploy/_promotion.py`; `tests/test_deploy_databricks_promotion.py`,
whose clients are stand-ins; `docs/deployment/targets/databricks.md`, Step 3, Step 8 and
"PERMISSION_DENIED" on deploy.
