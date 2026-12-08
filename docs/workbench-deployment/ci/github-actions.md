# GitHub Actions

This page covers a [workbench project's](../../building-the-workbench/index.md) workflows. The rest, what GitHub Actions is, adding secrets by hand and running the jobs on runners of your own, is on [GitHub Actions](../../deployment/ci/github-actions.md) under API Deployment.

---

## What Haute generates

For a workbench project, `haute init` writes four workflow files:

| File | When it runs | What it does |
|---|---|---|
| `ci.yml` | On every pull request | Lints, type-checks and runs tests, then builds the app's release, which checks your pipeline and schema and scores your test quotes, and tests the packaged app (`haute app test`) on SQLite and, in a job of its own, on your production store's database engine in a throwaway container |
| `release.yml` | On a push to main, or manual dispatch | Runs the same checks, then, on main only, builds the app's image once, pushes it to the registry `[deploy.container]` names, rolls the staging app out to it, and compares staging with production on saved quotes, keeping `impact_report.md` as the `impact-report` artifact |
| `release-production.yml` | When you click **Run workflow** | Rolls the production app out to the release staging runs, for the commit you give (main's head when blank) |
| `release-dev.yml` | When you click **Run workflow** on the branch to try | Builds that branch's image, pushes it and rolls the dev app out to it ([Trying a branch on the dev app](../releasing.md#trying-a-branch-on-the-dev-app)). Without a dev app it stops at once, naming the secret it lacks |

Each rollout starts the new release beside the old one, which keeps serving until the new one is ready, checks the app, and puts the previous release back when the new one fails ([Rolling out](../releasing.md#rolling-out)). One rollout of an environment runs at a time.

## Releasing

1. Merge to main. `release.yml` rolls the staging app out and writes the impact report.
2. Read the `impact-report` artifact of that run.
3. Run `release-production.yml`.

## Secrets

The jobs read your host's secrets, `AZURE_SUBSCRIPTION_ID`, `AZURE_TENANT_ID`, `AZURE_CLIENT_ID` and `AZURE_CLIENT_SECRET`, which `haute ci secrets` sets from `.env`. The service principal needs the AcrPush role on the registry ([What your IT team sets up](../targets/azure-container-apps.md#what-your-it-team-sets-up)).

`release-dev.yml` reads secrets of its own instead: `DEV_AZURE_SUBSCRIPTION_ID`, `DEV_AZURE_TENANT_ID`, `DEV_AZURE_CLIENT_ID` and `DEV_AZURE_CLIENT_SECRET`, a service principal with rights on the dev app and the registry alone. `haute ci secrets` also sets them from `.env` once you have a dev app. GitHub gives repository secrets to a workflow on any branch, so the dev secrets keep the others out of the dev workflow, not out of a branch's reach.
