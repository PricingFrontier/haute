# Azure DevOps Pipelines

This page covers a [workbench project's](../../building-the-workbench/index.md) pipeline. For what Azure DevOps is, signing in to Azure through a service connection, running the jobs on agents of your own and owning the pipeline file, see [Azure DevOps Pipelines](../../deployment/ci/azure-devops.md) under API Deployment.

---

## What Haute generates

A workbench project's `azure-pipelines.yml` has three release stages, and a dev stage ([A dev app](#a-dev-app)). The table names each stage as the run's page shows it, with its name in the file beside it where the two differ:

| Stage | When it runs | What it does |
|---|---|---|
| **Validate** | On every pull request and on main | Checks the code: lint, types and tests. Builds the app's release, which checks your pipeline and schema and scores your test quotes. Tests the packaged app (`haute app test`) on SQLite and, in a job of its own, on your production store's database engine in a throwaway container ([The packaged app test](../releasing.md#the-packaged-app-test)) |
| **Publish → Staging** (`Publish` in the file) | On main only | A deployment to the `staging` environment that builds the app's image once, pushes it to the registry `[deploy.container]` names, rolls the staging app out to it and compares staging with production on saved quotes, publishing `impact_report.md` as the `impact-report` artifact |
| **Staging → Production** (`DeployProduction` in the file) | When you start it by hand | A deployment to the `production` environment that rolls the production app out to the release that staging is running |
| **Publish → Dev** (`DeployDev` in the file) | When a run is started with **Deploy this branch to the dev app** ticked | A deployment to the `dev` environment that builds the branch's image, pushes it and rolls the dev app out to it |

Each rollout checks the app and puts the previous release back when the new one fails ([Rolling out](../releasing.md#rolling-out)). The stages hold no secret: they sign in to Azure through a service connection ([Signing in to Azure](../../deployment/ci/azure-devops.md#signing-in-to-azure)).

## Releasing

1. Merge to main. The **Publish → Staging** stage rolls the staging app out and writes the impact report.
2. Read the `impact-report` artifact of the **Publish → Staging** stage.
3. Start the **Staging → Production** stage from the run's page.

- The run finishes once staging is rolled out. The production stage then waits on the run's page until someone starts it.
- The production stage can only release from a run of main. Started from a pull request's run, it is skipped.
- The production stage refuses a commit that staging is not running.

## Setting up

The production stage is started by hand, which needs Azure DevOps Services: Azure DevOps Server doesn't offer stages started by hand.

What your IT team creates in Azure DevOps, once:

- **The service connection** `haute-azure`, signing in by workload identity federation and scoped to the subscription the registry and the apps are in ([Signing in to Azure](../../deployment/ci/azure-devops.md#signing-in-to-azure)). Its identity has AcrPush and Reader on the registry and Container Apps Contributor on each app, and signs in to each app through its built-in authentication. A workbench project needs no variable group.
- **Its access to its apps' sign-in registration**: each app lets in the connection's identity by name, and where the registration requires assignment the identity needs a role on it too. The dev app has a registration of its own, which only the dev connection's identity is given. [Setting Up on Azure](../setting-up-on-azure.md#12-azure-devops), section 12, step 5, says how.
- **Two environments**, `staging` and `production`, under **Pipelines** → **Environments** → **New environment**, each with Resource **None**. Create both before the first run on main: a run that a push starts can't create them.
- **An Exclusive lock on each environment**, under the environment's **Approvals and checks**, so one rollout of an environment runs at a time.
- **An Approvals check on `production`**, if someone other than whoever starts the stage must approve it.
- **The pipeline**, from `azure-pipelines.yml` ([Step 3](../../deployment/ci/azure-devops.md#step-3-create-the-pipeline) of the set-up under API Deployment).
    - On Azure Repos, the editor's Push creates the pipeline, with the build validation branch policy on `main` that checks pull requests, when the person pushing is allowed to create them.
    - Where Push says it couldn't, add the policy as Step 3 describes, or pull requests aren't checked.
    - Skip Step 3's release-tag permission: a workbench release is recorded on the app, not as a Git tag.
- **An agent pool of your own** when the registry or the apps can only be reached inside your network ([Where the jobs run](../../deployment/ci/azure-devops.md#where-the-jobs-run)).
- **Two pipeline variables, only when your pipeline takes a model or an optimiser result from MLflow on Databricks**: `DATABRICKS_MLFLOW_HOST` and `DATABRICKS_MLFLOW_TOKEN`, the pair the editor reads, added under the pipeline's **Edit**, then **Variables**, with **Keep this value secret** ticked on each. Building the release fetches the model, so the steps that build it read them.
- **The pipeline's permissions** to use the service connection, both environments and the agent pool: the first run asks for each, or allow them under each one's **Security** settings.

The pricing team then fills in what `haute init` left empty in `haute.toml`: the registry in `[deploy.container]`, and each app's resource group and Container App name in `[workbench.app.staging]` and `[workbench.app.prod]`.

## A dev app

The pipeline has a box, **Deploy this branch to the dev app**, shown when you choose **Run pipeline**. A run started with it ticked holds the **Publish → Dev** stage, a deployment to the `dev` environment that builds the branch's image, pushes it and rolls the dev app out to it ([Trying a branch on the dev app](../releasing.md#trying-a-branch-on-the-dev-app)), waiting on no other stage.

- The rest of the run is as any run of that branch: **Validate** runs beside the dev stage. On `main` the run also publishes staging, so check that the branch you picked is the one you want to try.
- Only a run started with the box ticked has the dev stage. A pull request's run and main's own runs do not. The reason is that Azure DevOps checks every environment and service connection a run names as the run is queued: until the `dev` environment and the second service connection below exist, a run with the box ticked is refused at once, naming the first one missing. Every other run is unaffected.

What your IT team adds, once you want a dev app ([The apps](../targets/azure-container-apps.md#the-apps)):

- **A second service connection**, the one `[ci.dev] service_connection` names (`haute-azure-dev` as `haute init` writes it). Its identity has AcrPush and Reader on the registry and Container Apps Contributor on the dev app alone, and signs in to the dev app through its built-in authentication as the first connection does to the others.
- **A branch control check on the first connection**, under its **Approvals and checks**, allowing `refs/heads/main` alone. The dev stage runs on any branch, whose pipeline file whoever pushes the branch can change, so only `main`'s runs should reach the identity that rolls out staging and production.
- **The `dev` environment**, with Resource **None** and an Exclusive lock, so one dev rollout runs at a time.
- **The pipeline's permission** to use the second connection and the `dev` environment.

## Computers without uv

A project whose computers bar uv (`requirements_lock = true` under `[ci]` in `haute.toml`) has its package lock, `uv.lock` and `requirements.lock.txt`, made by the pipeline, on a build agent ([When uv itself is barred](../../getting-started/installing-haute.md#when-uv-itself-is-barred)). A project started on a computer without uv has it set already, and the editor offers to set it when it runs on such a computer.

**Run pipeline** then has a second box, **Make the package lock**. A run started with it ticked has one stage, **Package lock**, and checks, builds and deploys nothing, whatever the first box says. The stage makes the two files from `pyproject.toml`. When the branch doesn't hold them as made, it keeps them with the run, as the artifact `haute-lock-1` (the number is the attempt), and fails. When the branch holds them, it passes. In every other run, each check job makes a lock of its own before it installs, and **Lock file and ruff checks** fails until the branch holds the lock.

Azure DevOps starts no run when you push a working branch, so the editor's **Push** starts the Package lock run for you:

1. **Commit and Push**, with the change to `pyproject.toml` in it. Once your push has landed, Push starts the run on your branch and says so.
2. **Wait for the run to finish**, a few minutes. It shows as failed when it made a lock: that is how it says your branch doesn't hold the lock yet.
3. **Push again.** Push reads the two files from the run, brings them in, commits them on their own as "Lock the project's packages" and pushes them. It then starts one more run, which finds the lock as it should be and passes.
4. **Install from the new lock** on each laptop ([When uv itself is barred](../../getting-started/installing-haute.md#when-uv-itself-is-barred)).

Do the same each time `pyproject.toml` changes.

Push needs the project's pipeline, an agent that may run uv, and a sign-in on your computer that may start and read the pipeline's runs. The one Git Credential Manager makes by itself is for code alone, so Push uses the Azure CLI's: sign in once with `az login`, as an account of your Azure DevOps organization. If `az login` stops with **No subscriptions found**, your account has no Azure subscription of its own, which Push doesn't need: run `az login --allow-no-subscriptions` instead.

[Bringing the lock in](../../deployment/ci/azure-devops.md#bringing-the-lock-in), under API Deployment, has what Push says when it brings no lock in, and how to make the lock by hand where no sign-in on your computer may use the runs.
