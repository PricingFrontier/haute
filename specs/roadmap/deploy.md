# Deploy roadmap

## Scope

Bundling a pipeline, serving it and releasing it through the CI files Haute generates, as
[the deploy specification](../deploy/high-level.md) and [the pipeline and configuration
specification](../pipeline-config/high-level.md) describe them. The packages below come
from the owner's answers, on 11 December 2026, to the documentation review's questions about
the API Deployment pages: each started as a sentence a page could not say truthfully.

`DPL-13` changes what a user sees and relies on, and its entry says what and the date it
was decided. The owner asked for it on the branch that holds the review's other changes,
`docs-undoing-a-release`.

`DPL-15` waits for somewhere to run it: nobody here has an AWS or a Google Cloud account to
try a service update against. `DPL-17` is what the MLflow credentials' package left, and
waits for a project that needs it.

## Priorities

**Start with:** `DPL-13`

| Package | State | Priority | Outcome |
|---|---|---:|---|
| DPL-13 | Planned | P2 | A merge to `main` on an Azure Container Apps project updates the staging app, then smoke-tests it and compares it with production, with nobody running a command. |
| DPL-15 | Deferred | P3 | AWS ECS and GCP Cloud Run projects are released as an Azure Container Apps project is. |
| DPL-17 | Deferred | P3 | A project whose model comes from an MLflow server that needs a sign-in passes its pull-request check and deploys. |

## Planned improvements

### DPL-13 — CI updates the Azure container app, then checks it
**Why:** Decided by the owner on 11 December 2026: "Haute smoke and haute impact should not
be run by users. These should be part of CI automatically", and CI may update the service
itself. Today `haute deploy` builds and pushes an Azure Container Apps project's image and
stops (`deploy_to_platform_container`), someone points the app at the image by hand, and the
generated CI has no smoke-test or impact-analysis job for the target, because either would
test the app before it runs the new image. The target's page then tells the reader to run
`haute smoke` and `haute impact` themselves. Nothing checks the release before production.
A run on 11 December 2026 shows what that costs: a pipeline whose imports name a package
the image does not hold deploys green, starts, and answers every quote 422
`preamble_failed`, which a smoke test of the new image is the first thing to catch.

**Plan:** `haute deploy` updates the container app `[deploy.azure-container-apps]` names
once the image is pushed, naming the image by digest, and returns when Azure serves the new
revision and the revision answers `/health`; a revision that does not is replaced by the
one before it and the deploy fails. Staging is the app whose name carries the staging
suffix, as a Databricks staging endpoint's does. The host is reached through what a
workbench project's rollout already uses (`haute._workbench_rollout`: the
`ContainerAppHost` protocol, `AzureContainerApps` and `azure_sign_in`, with the `azure`
extra), not through that module's `rollout`, whose checks are the underwriter app's. The
target leaves `BUILD_AND_PUSH_ONLY_TARGETS`, so its generated CI gains the smoke-test and
impact-analysis jobs on all three providers, signing in as a workbench project's jobs do:
the four `AZURE_` secrets on GitHub and GitLab, the service connection on Azure DevOps. The
specification settles, before code: where the smoke test and the impact analysis read each
app's address from, what a deploy does to an app that is not there yet, and which roles
CI's identity needs. This changes what a user sees: the hand-over to IT after each merge
goes, and IT instead gives CI's identity the right to change both apps once.

**Acceptance:** On an Azure Container Apps project, a merge to `main` ends with the
staging app running the merged commit's image, a smoke-test job and an impact-analysis job
that ran against it, and a production job that updates the production app. A revision that
never answers `/health` leaves the app on its earlier revision and fails the job. The
generated files of each provider parse and hold those jobs, asserted by the scaffold's
structural tests; the update is tested against a fake of the host. No page tells a reader
to run `haute smoke` or `haute impact`. Before release it is run once against Azure itself,
on the rehearsal rig, with the owner's agreement to use it.

**Dependencies:** None.

**Evidence:** `src/haute/deploy/_container.py::deploy_to_platform_container`;
`src/haute/_scaffold.py::BUILD_AND_PUSH_ONLY_TARGETS` and `_build_only_notice`;
`src/haute/_workbench_rollout.py`; `docs/deployment/targets/azure.md`, Step 3. The
11 December run served `minimal_live_quote` with `from scipy.stats import norm` among its
imports through the harness of
`tests/test_container_smoke_script.py::TestScoringRuntime`.

### DPL-15 — AWS ECS and GCP Cloud Run are released as Azure Container Apps is
**Why:** Both targets stop at the pushed image as Azure Container Apps does today, and
their pages hand the service update, the smoke test and the impact analysis to people. The
owner's decision of 11 December 2026 covers them, Azure first.

**Plan:** Give each target a service update beside the one `DPL-13` builds: on ECS, a
task-definition revision with the new image and a service update that waits for the
service to settle; on Cloud Run, a new revision of the service. Each then leaves
`BUILD_AND_PUSH_ONLY_TARGETS` and its generated CI gains the smoke-test and
impact-analysis jobs.

**Acceptance:** As `DPL-13`'s, for each target, with one run against the platform itself.

**Dependencies:** `DPL-13`. Deferred until there is an AWS or a Google Cloud account to
run it against.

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
