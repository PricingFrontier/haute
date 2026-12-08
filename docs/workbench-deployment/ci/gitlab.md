# GitLab CI/CD

This page covers a [workbench project's](../../building-the-workbench/index.md) pipeline. The rest, what GitLab CI/CD is, adding variables by hand and running the jobs on runners of your own, is on [GitLab CI/CD](../../deployment/ci/gitlab.md) under API Deployment.

---

## What Haute generates

A workbench project's `.gitlab-ci.yml` has three release stages and a **dev** stage:

| Stage | When it runs | What it does |
|---|---|---|
| **validate** | On every merge request and on main | Lints, type-checks and runs tests, then builds the app's release, which checks your pipeline and schema and scores your test quotes, and tests the packaged app (`haute app test`) on SQLite and, in a job of its own, on your production store's database engine as a throwaway service |
| **publish** | On main only | Builds the app's image once, pushes it to the registry `[deploy.container]` names, rolls the staging app out to it and compares staging with production on saved quotes, keeping `impact_report.md` as the job's artifact |
| **production** | When you start the manual `deploy-production` job | Rolls the production app out to the release staging runs |
| **dev** | When you start the manual `deploy-dev` job, in a merge request's pipeline, on main, or in a pipeline you run by hand on any branch | Builds the branch's image, pushes it and rolls the dev app out to it ([Trying a branch on the dev app](../releasing.md#trying-a-branch-on-the-dev-app)). It waits on no other job and is allowed to fail, so no pipeline waits on it |

Each rollout checks the app and puts the previous release back when the new one fails ([Rolling out](../releasing.md#rolling-out)), and one rollout of an environment runs at a time.

## Releasing

1. Merge to main. The **publish** stage rolls the staging app out and writes the impact report.
2. Read `impact_report.md`, the publish job's artifact.
3. Start the manual `deploy-production` job.

## Variables

The publish and production jobs read your host's variables, `AZURE_SUBSCRIPTION_ID`, `AZURE_TENANT_ID`, `AZURE_CLIENT_ID` and `AZURE_CLIENT_SECRET`, and need the privileged runner a container target does.

!!! warning "Protect the four variables"
    Tick **Protect variable** on all four, not optionally. GitLab gives a project's
    variables to every job, so only protection keeps them from merge-request pipelines on
    unprotected branches.

The dev job reads variables of its own, `DEV_AZURE_SUBSCRIPTION_ID`, `DEV_AZURE_TENANT_ID`, `DEV_AZURE_CLIENT_ID` and `DEV_AZURE_CLIENT_SECRET`, a service principal with rights on the dev app and the registry alone, which you add once you have a dev app ([The apps](../targets/azure-container-apps.md#the-apps)). Leave those four unprotected, since the dev job runs on unprotected branches, and keep the other four protected. Until they are set, the job stops at once, naming the first it lacks.
