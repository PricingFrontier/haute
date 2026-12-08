# Workbench Deployment

A [workbench project](../building-the-workbench/index.md) hosts no API: what it releases is
the underwriter app. Underwriters use the sheets in an app of their own, apart from Haute: the sheets drawn as
[Preview](../building-the-workbench/preview.md) draws them, priced by the pipeline packed into the same app, with nothing of the
builder on screen. With a quote store it is where they manage their quotes too.

!!! tip "New to Git, pull requests, or CI/CD?"
    [Before You Start](../deployment/before-you-start.md) explains the terminal, Git,
    staging and production, and CI/CD in plain English.

| Page | What it covers |
|---|---|
| [Setting Up on Azure](setting-up-on-azure.md) | Every step on Azure DevOps, Azure Container Apps and Azure SQL before the first release, in order |
| [Hosting](hosting.md) | Where the app runs, how underwriters sign in to it, its image, and what your IT team sets up |
| [Quote Store](quote-store.md) | The databases the app keeps quotes in, how the app and your team sign in to them, and reading quotes with SQL |
| [Releasing](releasing.md) | How a merged change reaches staging and production, trying a branch on the dev app, the impact report, and changing an environment's tables |
| CI/CD: [GitHub Actions](ci/github-actions.md), [GitLab](ci/gitlab.md), [Azure DevOps](ci/azure-devops.md) | The workflows `haute init` writes for where your repository is, and what to set up there |

## From a change to underwriters

1. Change the pipeline, the schema or the sheets, and try the app on your machine (below)
2. Push and open a pull request: CI builds the release and tests the packaged app
3. Merge to `main`: the staging app is rolled out to the new release and compared with
   production on saved quotes
4. Read the impact report, then start the production rollout

## Trying the app on your machine

`haute app serve` builds the app from the project as it is saved and serves it at
`http://127.0.0.1:8001/`, signed in as your git identity, so you can see the sheets and
the Quotes page as underwriters will before you merge. It doesn't price your test quotes
or check the pipeline as `haute app build` does, so it opens even while those checks would
fail; CI's build still runs them. Only your machine can reach it, at
`127.0.0.1` or `localhost`: the app refuses any other name for your machine. The
quotes you save there are kept in the `dev` environment's database ([Quote Store](quote-store.md)), reached through
its connection in `connections.toml`; the app checks its tables as the hosted app checks
its own. The app always opens, but after a change to your schema a quote can't be opened,
made, priced or saved until you run the schema's SQL on `dev`: it lists each field the
database is missing or holds wrongly, by its label and column, under its table. The Quotes
page lists your quotes as long as `quote_details` fits. `haute app serve --reader` signs you in as an
underwriter who may only read quotes.

`haute app serve` works on a computer without uv too: it builds no image, so it locks nothing.
`haute app test` then takes your test quotes through the release it left. `haute app build`,
which makes the image's build context, needs uv; CI runs it.

## A release

`haute app build` writes a **release** to `.haute/app/release` (or the folder you name):
the pipeline, checked and bundled
as `haute deploy` does it, with the sheets and an `app.py` that serves them, and its
[test quotes](../building-the-workbench/preview.md#test-quotes) priced and compared, the results written to
`test_quotes_report.md`. The release's id changes when anything that prices a quote
changes, and the app names it in its bar.
