# Releasing

Each change merged to `main` is rolled out to the staging app on its own, and to production when you start it, by the workflows `haute init` wrote ([GitHub Actions](ci/github-actions.md), [GitLab](ci/gitlab.md), [Azure DevOps](ci/azure-devops.md)).

---

## The packaged app test

Before any app is rolled out, every pull request and every merge tests the packaged app (`haute app test`). It serves the release on a store made for the run alone, first a SQLite file and then a throwaway database of your production store's engine, and takes each of your test quotes through it:

1. making a quote;
2. pricing, saving and reopening it;
3. marking it final and exporting it by each Export to Excel laid out as **Cells**.

A step that fails fails the check. You can run it yourself after `haute app build`; it changes no environment's database.

## Rolling out

A rollout starts the new release beside the one the app runs, so the app is never taken down to be updated:

1. **The new release starts.** The old one keeps taking quotes until the new one is ready, so a release that never becomes ready never takes a quote. The rollout gives it ten minutes, so a release that can't start fails the run after those, not at once.
2. **Azure switches.** Azure moves every request to the new release and stops the old one.
3. **The rollout checks the app.** The new release itself answers, it signs no one in but through Azure, and its quotes are open.

**When the check fails**, the release before it is put back. The failed release has taken the app's requests while it was checked, for five minutes at most.

**When its quotes are closed** because the environment's tables don't fit your schema yet, the release stays, and the run fails naming each difference. Underwriters are told the database doesn't match the form, and can open no quote. Once the database's owners run the schema's SQL, its quotes open within seconds with no new run, and running the failed stage again passes without changing the app. To add a field without closing quotes at all, have the SQL run first ([A new field without closed quotes](database/changes.md#a-new-field-without-closed-quotes)).

**Production** takes the release staging runs for the commit you promote, and is refused when staging runs another. Each app's Azure tags `haute-image`, `haute-release` and `haute-commit` say what it runs.

A page opened before a new release is refused when it prices or saves, and offers **Reload**, which picks up the release; its unsaved values stay in the browser.

## Comparing staging with production

Once staging is rolled out, the same run compares it with production on quotes your underwriters saved (`haute app impact`), for whoever approves production. It prices up to 100 of production's final quotes, newest first, on both apps, changing nothing, and keeps `impact_report.md` as the run's artifact. The report lists:

- the output fields only one release has, listed once;
- for each output field both releases have, how many quotes it moved in, and its largest rise and fall;
- each quote whose prices moved, with production's value, staging's and the change. A schedule's rows are matched by its index in each release, even renamed; a schedule whose index gets its values another way in the new release no longer compares;
- the quotes that no longer compare, those the new release refuses, and those production couldn't price.

When the pipeline fails on a quote, the app tells the underwriter that it failed and gives an incident id, never the error itself, which can name files and settings. The report names that incident and the app whose log holds what failed, so you can find it there.

**What fails the run.** A price that moves never fails the run. The run fails when staging fails on a quote production prices, or when an app can't be reached; an app Azure has scaled to nothing is given five minutes to start. Before production's first release there is nothing to compare against, and the report says so.

The report names quotes by reference and option and holds output values, never what was typed, but anyone who can read the repository's runs can read it.

## Undoing a release

A release that fails its rollout is replaced by the one before it on its own ([Rolling out](#rolling-out)). To go back from one that rolled out and runs but is wrong, pricing too high, say, undo its change on `main` and release again:

1. On your repository's site, open the pull request that brought the change in and choose **Revert**: GitHub, GitLab and Azure DevOps each offer it on a merged pull request. It makes a branch that undoes the change and a pull request for it.
2. Merge that pull request. Staging is rolled out to it, as to any change merged to `main`.
3. Read the impact report: the prices the release moved should move back.
4. Start the production rollout.

Production runs the wrong release until then. If a later change touched the same lines, the site can't make the revert: undo the change by hand on a new branch ([Starting your next change](../building-models/versions.md#starting-your-next-change)).

Undoing a release changes no table. A column it added stays, and the earlier release takes no notice of it. A type or key change run in SQL for it stays too, and the earlier release may find its tables don't fit, so its quotes close ([When the tables don't fit the release](database/changes.md#when-the-tables-dont-fit-the-release)): agree with the database's owners when to change it back.

Quotes saved while the wrong release ran keep the prices it gave them. A draft is priced again by the earlier release when it is next opened to edit, and must be saved again before it can be marked final. A final quote keeps its price until someone amends it.

## Trying a branch on the dev app

With a dev app ([The apps](targets/azure-container-apps.md#the-apps)), you can try a branch on a hosted app before you merge it. The dev stage runs only when someone starts it, on the branch or pull request to try:

| Where | How |
|---|---|
| GitHub | Under **Actions**, choose **Release → Dev**, then **Run workflow** on the branch |
| GitLab | Press ▶ on the `deploy-dev` job of the merge request's pipeline, or use **Run pipeline** on the branch |
| Azure DevOps | Choose **Run pipeline**, pick the branch and tick **Deploy this branch to the dev app** |

The stage builds that commit's release, its test quotes included, pushes its image and rolls the dev app out to it, checked as any rollout is.

- **One dev app.** It runs whichever branch was rolled out last, and its `haute-commit` tag names the commit. Two branches started together are rolled out one after the other.
- **The `dev` database.** The dev app keeps its quotes in `dev`, the one `haute app serve` uses. A branch whose schema adds a field needs its SQL run on `dev` first, or the dev app's quotes stay closed ([Changing an environment's tables](database/changes.md#changing-an-environments-tables)).
- **Nothing waits on it.** A pull request's checks run as before, and a dev stage nobody starts holds up nothing. One that fails holds up nothing either: on GitHub and Azure DevOps it runs in a run of its own, not the pull request's, and on GitLab it is allowed to fail.
- **Without a dev app set up**, the stage fails at once, naming what is missing: the `DEV_` secret on GitHub and GitLab, the `dev` environment or the dev service connection on Azure DevOps. A dev app named by half in `haute.toml` fails at the rollout, naming the empty value.
- **Older branches.** A branch made before the dev stage was added has no dev stage until you merge `main` into it. GitHub lists **Release → Dev** only once the change that adds it is on `main`.
