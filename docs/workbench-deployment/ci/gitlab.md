# GitLab CI/CD

This page covers a [workbench project's](../../building-the-workbench/index.md) pipeline. For what GitLab CI/CD is, adding variables by hand and running the jobs on runners of your own, see [GitLab CI/CD](../../deployment/ci/gitlab.md) under API Deployment.

---

## What Haute generates

A workbench project's `.gitlab-ci.yml` has three release stages and a **dev** stage:

| Stage | When it runs | What it does |
|---|---|---|
| **validate** | On every merge request and on main | Checks the code: lint, types and tests. Builds the app's release, which checks your pipeline and schema and scores your test quotes. Tests the packaged app (`haute app test`) on SQLite and, in a job of its own, on your production store's database engine as a throwaway service ([The packaged app test](../releasing.md#the-packaged-app-test)) |
| **publish** | On main only | Builds the app's image once, pushes it to the registry `[deploy.container]` names, rolls the staging app out to it and compares staging with production on saved quotes, keeping `impact_report.md` as the job's artifact |
| **production** | When you start the manual `deploy-production` job | Rolls the production app out to the release that staging is running |
| **dev** | When you start the manual `deploy-dev` job, in a merge request's pipeline, on main, or in a pipeline you run by hand on any branch | Builds the branch's image, pushes it and rolls the dev app out to it ([Trying a branch on the dev app](../releasing.md#trying-a-branch-on-the-dev-app)). It waits on no other job and is allowed to fail, so no pipeline waits on it |

Each rollout checks the app and puts the previous release back when the new one fails ([Rolling out](../releasing.md#rolling-out)), and one rollout of an environment runs at a time.

## Releasing

1. Merge to main. The **publish** stage rolls the staging app out and writes the impact report.
2. Read `impact_report.md`, the publish job's artifact.
3. In the same pipeline, press ▶ on the manual `deploy-production` job.

## Variables

The publish and production jobs sign in to Azure as a service principal. Its details are in four CI/CD variables: `AZURE_SUBSCRIPTION_ID`, `AZURE_TENANT_ID`, `AZURE_CLIENT_ID` and `AZURE_CLIENT_SECRET`. The service principal needs the AcrPush role on the registry and the Container Apps Contributor role on both apps ([What your IT team sets up](../targets/azure-container-apps.md#what-your-it-team-sets-up)).

The publish job builds the image, so it needs a privileged runner, as an API project's container target does ([GitLab CI/CD](../../deployment/ci/gitlab.md#step-1-add-your-credentials-as-cicd-variables) under API Deployment). So does the dev job.

!!! warning "Protect the four variables"
    Tick **Protect variable** on all four. This is not optional. GitLab gives a project's
    variables to every job, so only protection keeps them from merge-request pipelines on
    unprotected branches.

If your pipeline takes a model or an optimiser result from MLflow on Databricks, building the release fetches it, so the project needs two more: `DATABRICKS_MLFLOW_HOST` and `DATABRICKS_MLFLOW_TOKEN`, the pair the editor reads. Leave **Protect variable** unticked for these two, unlike the four above, or a merge request from an unprotected branch is checked without them and its build fails. A project that reads no MLflow there leaves them unset.

The dev job reads four variables of its own: `DEV_AZURE_SUBSCRIPTION_ID`, `DEV_AZURE_TENANT_ID`, `DEV_AZURE_CLIENT_ID` and `DEV_AZURE_CLIENT_SECRET`. They hold a second service principal, which has rights on the dev app and the registry alone.

- Add the four once you have a dev app ([The apps](../targets/azure-container-apps.md#the-apps)). Until they are set, the job stops at once, naming the first it lacks.
- Leave those four unprotected, since the dev job runs on unprotected branches. Keep the other four protected.

## Computers without uv

A project whose computers bar uv (`requirements_lock = true` under `[ci]` in `haute.toml`) has its `uv.lock` and `requirements.lock.txt` made by CI, the one place uv runs ([When uv itself is barred](../../getting-started/installing-haute.md#when-uv-itself-is-barred)). A project started on a computer without uv has it set already, and the editor offers to set it when it runs on such a computer. Every check job runs `uv lock` before it installs. The lint job's **Lock file and ruff checks** step runs `haute ci lock`: when the branch doesn't hold the two files as CI made them, it publishes them to the repository as a tag named `haute-lock/` followed by a long key, and fails, saying to press **Push** in the editor. Push brings them in and commits them, and the checks then pass. If you had other saves waiting, Push records the lock as a save instead: **Commit**, then **Push** again ([what Push does with the lock](../../getting-started/installing-haute.md#when-uv-itself-is-barred)). No release job runs `uv lock`: a release installs the lock its commit holds.

Publishing the tag uses the job's token, which GitLab does not let push by default. As a Maintainer or Owner of the project, go to **Settings** → **CI/CD**, expand **Job token permissions**, and under **Permissions** select **Allow Git push requests to the repository**. The setting is in GitLab 18.4 and later. Without it the lint job says the files could not be published.
