# GitLab CI/CD

This page covers a [workbench project's](../../building-models/workbench.md) pipeline.
The rest, what GitLab CI/CD is, adding variables by hand and running the jobs on runners of your own, is on [GitLab CI/CD](../../deployment/ci/gitlab.md) under API Deployment.

## What Haute generates

A workbench project's `.gitlab-ci.yml` has three stages: **validate**, which lints, type-checks and runs
tests, then builds the app's release, which checks your pipeline and schema and scores your
test quotes, and tests the packaged app (`haute app test`) on SQLite and, in a job of its
own, on your production store's database engine as a throwaway service, on every merge
request and on main; **publish**, on main only, which builds the
app's image once, pushes it to the registry `[deploy.container]` names, rolls the staging
app out to it and compares staging with production on saved quotes, keeping
`impact_report.md` as the job's artifact; and **production**, a manual `deploy-production` job that rolls the production
app out to the release staging runs. Each rollout checks the app and puts the previous
release back when the new one fails
([Rolling out](../releasing.md#rolling-out)), and one
rollout of an environment runs at a time. The publish and production jobs
read your host's variables, `AZURE_SUBSCRIPTION_ID`, `AZURE_TENANT_ID`,
`AZURE_CLIENT_ID` and `AZURE_CLIENT_SECRET`, and needs the privileged runner a
container target does. Tick **Protect variable** on all four, not optionally: GitLab gives a
project's variables to every job, so only protection keeps them from merge-request pipelines
on unprotected branches.
