# GitHub Actions

This page covers a [workbench project's](../../building-the-workbench/index.md) workflows. For what GitHub Actions is, adding secrets by hand and running the jobs on runners of your own, see [GitHub Actions](../../deployment/ci/github-actions.md) under API Deployment.

---

## What Haute generates

For a workbench project, `haute init` writes four workflow files:

| File | When it runs | What it does |
|---|---|---|
| `ci.yml` | On every pull request | Checks the code: lint, types and tests. Builds the app's release, which checks your pipeline and schema and scores your test quotes. Tests the packaged app (`haute app test`) on SQLite and, in a job of its own, on your production store's database engine in a throwaway container ([The packaged app test](../releasing.md#the-packaged-app-test)) |
| `release.yml` | On a push to main, or when you click **Run workflow** | Runs the same checks, then, on main only, builds the app's image once, pushes it to the registry `[deploy.container]` names, rolls the staging app out to it, and compares staging with production on saved quotes, keeping `impact_report.md` as the `impact-report` artifact |
| `release-production.yml` | When you click **Run workflow** | Rolls the production app out to the release that staging is running, for the commit you give (the latest commit on main when you leave it blank) |
| `release-dev.yml` | When you click **Run workflow** on the branch to try | Builds that branch's image, pushes it and rolls the dev app out to it ([Trying a branch on the dev app](../releasing.md#trying-a-branch-on-the-dev-app)). Without a dev app it stops at once, naming the secret it lacks |

Each rollout starts the new release beside the old one, which keeps serving until the new one is ready. The rollout then checks the app, and puts the previous release back when the new one fails ([Rolling out](../releasing.md#rolling-out)). One rollout of an environment runs at a time.

## Releasing

1. Merge to main. `release.yml` rolls the staging app out and writes the impact report.
2. Under **Actions**, open that run and read its `impact-report` artifact.
3. Under **Actions**, choose **Release → Production** (`release-production.yml`), then **Run workflow**. Give the commit to release, or leave it blank for the latest commit on main.

## Secrets

The jobs sign in to Azure as a service principal. Its details are in four repository secrets, `AZURE_SUBSCRIPTION_ID`, `AZURE_TENANT_ID`, `AZURE_CLIENT_ID` and `AZURE_CLIENT_SECRET`, which `haute ci secrets` sets from `.env`. The service principal needs the AcrPush role on the registry and the Container Apps Contributor role on both apps ([What your IT team sets up](../targets/azure-container-apps.md#what-your-it-team-sets-up)).

If your pipeline takes a model or an optimiser result from MLflow on Databricks, building the release fetches it, so the repository needs two more: `DATABRICKS_MLFLOW_HOST` and `DATABRICKS_MLFLOW_TOKEN`, the pair the editor reads. The workflows give both to every step that builds the release, the check on a pull request included. The Git panel counts them as missing once your pipeline needs them, and **Set from .env** stores them. A project that reads no MLflow there leaves them unset.

`release-dev.yml` reads secrets of its own instead: `DEV_AZURE_SUBSCRIPTION_ID`, `DEV_AZURE_TENANT_ID`, `DEV_AZURE_CLIENT_ID` and `DEV_AZURE_CLIENT_SECRET`. They hold a second service principal, which has rights on the dev app and the registry alone. `haute ci secrets` also sets them from `.env` once you have a dev app.

GitHub gives repository secrets to a workflow on any branch. So the dev secrets keep the staging and production secrets out of the dev workflow, but the staging and production secrets stay within reach of a workflow on any branch.

## Computers without uv

A project whose computers bar uv (`requirements_lock = true` under `[ci]` in `haute.toml`) has its `uv.lock` and `requirements.lock.txt` made by CI, the one place uv runs ([When uv itself is barred](../../getting-started/installing-haute.md#when-uv-itself-is-barred)). A project started on a computer without uv has it set already, and the editor offers to set it when it runs on such a computer. Every check job runs `uv lock` before it installs. The lint job's **Lock file and ruff checks** step runs `haute ci lock`: when the branch doesn't hold the two files as CI made them, it publishes them to the repository as a tag named `haute-lock/` followed by a long key, and fails, saying to press **Push** in the editor. Push brings them in and commits them, and the checks then pass. If you had other saves waiting, Push records the lock as a save instead: **Commit**, then **Push** again ([what Push does with the lock](../../getting-started/installing-haute.md#when-uv-itself-is-barred)). No release job runs `uv lock`: a release installs the lock its commit holds.

Publishing the tag needs nothing set up: the lint job asks for permission to write to the repository, and so does the job of `release.yml` that runs the checks. A pull request from a fork gets no such permission, so open it from a branch of the repository itself.

When the editor sets this up, it changes the workflow files, and GitHub accepts a push that changes a workflow only from a sign-in allowed to. If Push is refused with `refusing to allow` and `without workflow scope`, the credential Git uses for GitHub cannot change workflows: a personal access token (classic) needs the `workflow` scope, and a fine-grained one needs **Workflows** set to **Read and write**.
