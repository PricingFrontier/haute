# Azure DevOps Pipelines

This page covers a [workbench project's](../../building-the-workbench/index.md) pipeline.
The rest, what Azure DevOps is, signing in to Azure through a service connection, running the jobs on agents of your own and owning the pipeline file, is on [Azure DevOps Pipelines](../../deployment/ci/azure-devops.md) under API Deployment.

## What Haute generates

A workbench project's `azure-pipelines.yml` has three release stages, and a dev stage ([A dev app](#a-dev-app)): **Validate**, which lints, type-checks and
runs tests, then builds the app's release, which checks your pipeline and schema and scores
your test quotes, and tests the packaged app (`haute app test`) on SQLite and, in a job of
its own, on your production store's database engine in a throwaway container, on every pull
request and on main; **Publish**, on main only, a deployment
to the `staging` environment that builds the app's image once, pushes it to the registry
`[deploy.container]` names, rolls the staging app out to it and compares staging with
production on saved quotes, publishing `impact_report.md` as the `impact-report`
artifact; and **DeployProduction**, a
deployment to the `production` environment that you run by hand, which rolls the production
app out to the release staging runs. Each rollout checks the app and puts the previous
release back when the new one fails
([Rolling out](../releasing.md#rolling-out)). The stages
hold no secret: they sign in to Azure through a service connection ([Signing in to
Azure](../../deployment/ci/azure-devops.md#signing-in-to-azure)). [Setting up](#setting-up)
lists what your IT team creates.

## Setting up

What your IT team creates in Azure DevOps, once:

- **The service connection**, with its roles ([Signing in to Azure](../../deployment/ci/azure-devops.md#signing-in-to-azure)). A workbench project needs no variable group.
- **Two environments**, `staging` and `production`, under **Pipelines** → **Environments** → **New environment**, each with Resource **None**. Create both before the first run on main: a run that a push starts cannot create them.
- **An Exclusive lock on each environment**, under the environment's **Approvals and checks**, so one rollout of an environment runs at a time.
- **An Approvals check on `production`**, if someone other than whoever starts the stage must approve it.
- **The pipeline**, from `azure-pipelines.yml` ([Step 3](../../deployment/ci/azure-devops.md#step-3-create-the-pipeline)). On Azure Repos the editor's Push creates it, with the build validation branch policy that checks pull requests, for anyone allowed to; where it says it could not, add the policy that step describes, or pull requests are not checked. The release-tag permission there is not needed: a workbench release is recorded on the app, not as a Git tag.

In `haute.toml`, fill in what `haute init` left empty: the registry in `[deploy.container]`, and each app's resource group and Container App name in `[workbench.app.staging]` and `[workbench.app.prod]`.

The production stage is started by hand, which needs Azure DevOps Services: Azure DevOps Server does not offer stages started by hand.

## A dev app

The pipeline has a box, **Deploy this branch to the dev app**, shown when you choose
**Run pipeline**. A run started with it ticked holds a **DeployDev** stage, a deployment to
the `dev` environment that builds the branch's image, pushes it and rolls the dev app out
to it ([Trying a branch on the dev app](../releasing.md#trying-a-branch-on-the-dev-app)),
waiting on no other stage. The rest of the run is as any run of that branch: **Validate**
runs beside it, and on `main` the run also publishes staging, so pick the branch you want
to try. No other run holds it, a pull request's or main's included,
because Azure DevOps checks every environment and service connection a run names as it is
queued: until the `dev` environment and the second service connection below exist, a run
with the box ticked is refused at once, naming the first one missing, and every other run
is unaffected. What your IT team adds, once you want a dev app
([The apps](../hosting.md#the-apps)):

- **A second service connection**, the one `[ci.dev] service_connection` names
  (`haute-azure-dev` as `haute init` writes it), its identity with AcrPush and Reader on the
  registry and Container Apps Contributor on the dev app alone, signing in to the dev app
  through its built-in authentication as the first connection does to the others.
- **A branch control check on the first connection**, under its **Approvals and checks**,
  allowing `refs/heads/main` alone. The dev stage runs on any branch, whose pipeline file
  whoever pushes the branch can change, so only `main`'s runs should reach the identity
  that rolls out staging and production.
- **The `dev` environment**, with Resource **None** and an Exclusive lock, so one dev
  rollout runs at a time.
- **The pipeline's permission** to use the second connection and the `dev` environment.

To release: merge to main, read the `impact-report` artifact of the **Publish → Staging** stage, then start the **Staging → Production** stage from the run's page. The run itself finishes once staging is rolled out, and the production stage waits there until someone starts it. It can only release from a run of main: started from a pull request's run, it is skipped, and it refuses a commit that staging is not running.
