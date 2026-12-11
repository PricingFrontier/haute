# Deploy roadmap

## Scope

Bundling a pipeline, serving it and releasing it through the CI files Haute generates, as
[the deploy specification](../deploy/high-level.md) and [the pipeline and configuration
specification](../pipeline-config/high-level.md) describe them. The packages below come
from the owner's answers, on 11 December 2026, to the documentation review's questions about
the API Deployment pages: each started as a sentence a page could not say truthfully.

`DPL-13`, `DPL-14` and `DPL-16` change what a user sees and relies on, and each entry says
what and the date it was decided. The owner asked for all three on the branch that holds
the review's other changes, `docs-undoing-a-release`.

`DPL-15` waits for somewhere to run it: nobody here has an AWS or a Google Cloud account to
try a service update against.

## Priorities

**Start with:** `DPL-16`

| Package | State | Priority | Outcome |
|---|---|---:|---|
| DPL-13 | Planned | P2 | A merge to `main` on an Azure Container Apps project updates the staging app, then smoke-tests it and compares it with production, with nobody running a command. |
| DPL-14 | Planned | P2 | A project whose model or optimiser result is chosen from MLflow passes its pull-request check and deploys, on every target and CI provider. |
| DPL-15 | Deferred | P3 | AWS ECS and GCP Cloud Run projects are released as an Azure Container Apps project is. |
| DPL-16 | Planned | P2 | A deployment holds every package the pipeline's imports and utility files import, at the version the project has. |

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

### DPL-14 — The jobs that run `haute deploy` can read MLflow
**Why:** Decided by the owner on 11 December 2026: the generated files pass the MLflow
credentials to the jobs that need them. `haute deploy`, a dry run included, fetches a model
or an optimiser result chosen by run or by registered model
(`collect_artifacts`, through `resolve_backend`). The generated validation job is given no
credentials on GitHub or Azure DevOps, and on a container target the deploy jobs are given
only the registry's. Reproduced on 11 December 2026: `haute deploy --dry-run` on a project
whose Model Scoring node is chosen by registered model on Databricks, with no MLflow
variable set, ends "Resolution failed: Databricks is not configured for MLflow". Such a
project cannot pass its pull-request check on those providers, and on a container target
cannot deploy. The specification gives the validation job no secrets on purpose
(`specs/pipeline-config/low-level.md`, **Checks**), so this decision reverses that for one
step, and the specification says so when it changes.

**Plan:** Every step that runs `haute deploy` (the validation job's dry run, the staging
deploy and the production deploy) is given the MLflow credentials, on every target and
provider, and no other step of the validation job is. An MLflow server that needs a sign-in
is the same cause and is covered with it. How the generated files learn that a project
reads MLflow must not ask an analyst to run `haute ci update` after choosing a registered
model in the editor; the specification settles the way, and if none meets that the choice
goes to the owner. `haute ci secrets`, the editor's Push and `.env.example` name the
credentials wherever the jobs read them. This changes what a user relies on: a pull
request's check holds the MLflow token while its dry run runs.

**Acceptance:** A project whose model is chosen by registered model on Databricks passes
`haute deploy --dry-run` in the generated validation job and deploys from the generated
deploy jobs, on GitHub, GitLab and Azure DevOps and on the Databricks and container
targets, asserted over the generated files. A project that reads no MLflow is asked for no
new secret. A dry run that has no credentials says which variables the job was not given.

**Dependencies:** None.

**Evidence:** `src/haute/deploy/_bundler.py::collect_artifacts`;
`src/haute/_mlflow_utils.py::resolve_backend`; `src/haute/_scaffold.py::_GITHUB_VALIDATE_JOB`,
`_github_secrets_env` and `ci_secret_names`. The 11 December run used a copy of
`minimal_live_quote` with a Model Scoring node whose source is a registered model on
Databricks.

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

### DPL-16 — A deployment installs what the pipeline imports
**Why:** Decided by the owner on 11 December 2026: "if a package is imported in utility, it
should be installed in the repo, and the deployment should be in line with that". A scoring
image installs Haute's scoring runtime and the engines its model files need, and a
Databricks model's environment adds Haute's own requirements. Neither installs a package the
pipeline's own code imports. Run on 11 December 2026: `minimal_live_quote` with
`from scipy.stats import norm` among its imports passes the deploy's checks, where the
package is installed, and the served app answers every quote 422 `preamble_failed`.

**Plan:** Read the third-party packages the pipeline's imports and its bundled utility
files import, find the installed distribution each comes from, and make those distributions
roots of the deployment's lock beside the model engines, pinned to the versions installed
where the deploy runs: one list, which the container image, a Databricks model's
environment and the release's recorded runtime all read. A module that imports here and
that no installed distribution provides cannot be installed by a deployment, so the deploy
refuses it by name; one that does not import here is left to the dry run, which runs the
same code. This changes what a user relies on: a package added to the project and imported
by the pipeline is in the deployment without a setting.

**Acceptance:** A pipeline whose imports name a package outside the scoring runtime is
served, by an app in which nothing outside the image's lock can be imported, with a 200.
The same package is among a Databricks model's locked requirements. A utility file's
import counts as the pipeline's own. An import no distribution provides is refused naming
the module and where it is imported.

**Dependencies:** None.

**Evidence:** `src/haute/deploy/_project_modules.py::resolve_project_modules`;
`src/haute/deploy/_container.py::_extra_deps_by_artifact` and
`_pinned_extra_dockerfile_deps`; `src/haute/deploy/_mlflow.py::served_lock`;
`specs/deploy/high-level.md`, **Scoring runtime**. The 11 December run used the harness of
`tests/test_container_smoke_script.py::TestScoringRuntime`.
