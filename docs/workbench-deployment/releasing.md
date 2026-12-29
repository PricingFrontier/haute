# Releasing

The workflows `haute init` wrote roll each change merged to `main` out to the staging app automatically, and out to production when you start the production rollout ([GitHub Actions](ci/github-actions.md), [GitLab](ci/gitlab.md), [Azure DevOps](ci/azure-devops.md)).

---

## Releasing a change

1. Change the pipeline, the schema or the sheets, and [try the app on your machine](index.md#trying-the-app-on-your-machine).
2. Push and open a pull request. CI builds the release and tests the packaged app ([The packaged app test](#the-packaged-app-test)).
3. Merge to `main`. The staging app is rolled out to the new release ([Rolling out](#rolling-out)) and compared with production on saved quotes.
4. Read the impact report ([The impact report](#the-impact-report)), then start the production rollout.

Where you do step 4 depends on where your repository is:

| Where | Read the impact report | Start the production rollout |
|---|---|---|
| GitHub | The `impact-report` artifact of the **Release** run (`release.yml`) | Under **Actions**, choose **Release → Production** (`release-production.yml`), then **Run workflow** |
| GitLab | `impact_report.md`, the `publish` job's artifact | Start the manual `deploy-production` job |
| Azure DevOps | The `impact-report` artifact of the **Publish → Staging** stage | Start the **Staging → Production** stage from the run's page |

A change to the schema needs each environment's database changed too. When it adds a field, have that done before you merge ([A new field without closed quotes](database/changes.md#a-new-field-without-closed-quotes)).

## The impact report

Once staging is rolled out, the same run compares it with production on quotes your underwriters saved (`haute app impact`), for whoever approves production. It prices up to 100 of production's final and bound quotes and actioned MTAs and cancellations, newest first, on both apps, changing nothing, and keeps `impact_report.md` as the run's artifact: a file the run keeps, which you download from the run's page ([Releasing a change](#releasing-a-change) says where). The report lists:

- the output fields only one release has, listed once;
- for each output field both releases have, and each **_charged** amount ([What it charges](../building-the-workbench/schema.md#what-it-charges)), how many quotes it moved in, and its largest rise and fall;
- each quote whose prices moved, with production's value, staging's and the change. A many-row table's rows are matched by the table's index in each release, even when the index has been renamed. If the index is of another kind (**Numbered**, **Typed** or **A row for each value**) or another type in the new release, the rows can't be matched, and the report lists the quote among those that no longer compare;
- the quotes that no longer compare, those the new release refuses, those production couldn't price, and those not compared, each with why.

Staging prices each quote as it would open it from production's database once the release's script has run there, so the report shows what production would charge after the release. If you make a table's index **Numbered** in the release, for example, each row goes on the line its old value says, and a row whose value isn't a number goes after them. A field you rename is a new, empty one, as in the script, so staging prices every quote with it empty.

**Quotes that aren't compared.** Where the script doesn't settle what a quote will hold, the report leaves the quote out and says why:

- **Part of the change is done by hand.** The script only notes some changes, such as a table of one row per quote becoming one of many rows, or any change of type on SQLite.
- **The script would stop at a value the quote holds**, such as `n/a` in a field you make an Integer. Put the value right before you run the script ([Exporting the SQL](database/changes.md#exporting-the-sql) lists what it stops at). The report reads only the quotes it prices, so the script can still stop at another quote's value.
- **The release renames the quote's reference.** The script renames it in every table or, where one already has a column of that name, in none ([Renaming the quote's reference](database/changes.md#renaming-the-quotes-reference)). The report reads only the tables in the two releases' schemas, so it can't tell which.
- **Production's app may not read a table the release brings back.** Ask the database's owners to grant its sign-in `SELECT` on that table.

When the pipeline fails on a quote, the app tells the underwriter that it failed and gives an incident id, never the error itself, which can name files and settings. The report names that incident and the app whose log holds what failed, so you can find it there.

**What fails the run.**

- A price that moves never fails the run.
- The run fails when staging fails on a quote production prices.
- The run fails when an app can't be reached. An app Azure has scaled to nothing is given five minutes to start.

The report says when there is nothing to compare with: before production's first release, while production holds no final or bound quote, or when production's app was built with an older version of Haute that can't hand its quotes over.

The report names quotes by reference and option and holds output values, never what was typed, but anyone who can read the repository's runs can read it.

## Rolling out

A rollout starts the new release beside the one the app runs, so the app is never taken down to be updated:

1. **The new release starts.** The old one keeps taking quotes until the new one is ready, so a release that never becomes ready never takes a quote. The rollout gives it ten minutes, so a release that can't start fails the run after those, not at once.
2. **Azure switches.** Azure moves every request to the new release and stops the old one.
3. **The rollout checks the app.** It checks that the new release itself answers, that nobody is signed in except through Azure, and that its quotes are open.

**When the check fails**, the run fails. What happens to the app depends on what the check found:

| The check finds | The rollout |
|---|---|
| The new release doesn't answer, or lets in a request that has not signed in through Azure | Puts the release before it back |
| Its quotes are closed because the environment's tables don't fit your schema yet, or because the app's identity lacks a permission on them | Leaves the new release running. The run names each difference |
| Its quotes are closed for any other reason, such as a database the app can't reach | Puts the release before it back |

A release that is put back takes the app's requests while it is checked, for five minutes at most, and then until the release before it is running again, which the rollout waits up to ten minutes for.

**When its quotes are closed and the release stays**, underwriters are told the database doesn't match the form, and can open no quote. To open them again:

1. Run the schema's SQL ([Database Changes](database/changes.md)), or have the database's owners grant the permission the run names ([What the database's owners set up](database/access.md#what-the-databases-owners-set-up)). The quotes open within seconds, with no new run.
2. Run the failed stage again. It passes without changing the app.

To add a field without closing quotes at all, run the SQL first ([A new field without closed quotes](database/changes.md#a-new-field-without-closed-quotes)).

**Production** gets the release that staging is running. You start the production rollout for a commit, and it is refused if staging is running a different commit.

Each app's Azure tags `haute-image`, `haute-release` and `haute-commit` say what it runs.

An underwriter's page that was open before a new release can no longer price or save. It offers **Reload**, which picks up the new release, and the values not yet saved stay in the browser.

## Undoing a release

A release that fails its rollout is replaced by the one before it automatically, unless it stays with its quotes closed ([Rolling out](#rolling-out)).

A release that rolled out and runs, but is wrong (it prices too high, say), is one you undo yourself: undo its change on `main` and release again. Production runs the wrong release until the last step is done.

Before you start, check whether the release came with a type or key change in the database: what that leaves behind is below the steps.

1. On your repository's site, open the pull request that brought the change in and choose **Revert**: GitHub, GitLab and Azure DevOps each offer it on a merged pull request. It makes a branch that undoes the change and a pull request for it. If a later change touched the same lines, the site can't make the revert: undo the change by hand on a new branch ([Starting your next change](../building-models/versions.md#starting-your-next-change)).
2. Merge that pull request. Staging is rolled out to it, as to any change merged to `main`.
3. Read the impact report: the prices the release moved should move back.
4. Start the production rollout.

**Undoing a release changes no table.**

- A column added for the release stays, and the earlier release takes no notice of it.
- A type or key change run in SQL for the release stays too. The earlier release may find its tables don't fit, so its quotes close ([When the tables don't fit the release](database/changes.md#when-the-tables-dont-fit-the-release)). They stay closed until you change it back in SQL.

**Quotes saved while the wrong release ran keep the prices it gave them.**

- A draft is priced again by the earlier release when it is next opened to edit, and must be saved again before it can be marked final.
- A final quote keeps its price until someone reopens it, or [amends](../building-the-workbench/underwriter-app.md#amending-a-quote) it in a way that changes the premium.
- A bound quote keeps its price. If it was bound at a wrong one, **Undo bind** and **Reopen** take it back to a draft.
- An actioned MTA or cancellation keeps its price. If it was actioned at a wrong one, **Undo action** takes it back, and it is priced again when it is next opened to edit.

**Keep the version of Haute once a quote is bound, declined or not taken up.** If the change you undo also upgraded Haute from a version without **Bind**, put back the pipeline and leave the upgrade in: a version without **Bind** can't open a quote that is bound, declined or not taken up, nor the history of one that ever was. The same goes for a version without **MTA** and **Cancel policy**, once either has been made. In the pipeline you put back, keep the node that fills **transaction_details_output**: without it no quote can be marked final and no MTA can be actioned.

The same goes for the rollout that first brings **Bind** in: if it fails, the version before it is put back. Ask underwriters not to bind, decline or mark a quote not taken up until that run has finished. If one did, nothing is lost: the quote opens again once a version with **Bind** runs. Until then, a list that would show it fails, **Team**'s among them. Choose **Draft** or **Final** under **Stage** to list the others.

A version without **Bind** doesn't keep what a quote charges. A quote it saved last can't be bound until someone presses **Reopen**, saves it and marks it final again.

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
- **Without a dev app set up**, the stage fails at once, naming what is missing: the `DEV_` secret on GitHub and GitLab, the `dev` environment or the dev service connection on Azure DevOps. A dev app that has only one of its two values filled in, in `haute.toml`, fails at the rollout, naming the empty one.
- **Older branches.** A branch made before the dev stage was added has no dev stage until you merge `main` into it. GitHub lists **Release → Dev** only once the change that adds it is on `main`.

## The packaged app test

Before any app is rolled out, every pull request and every merge tests the packaged app (`haute app test`). It serves the release on a store made for that run alone: first a SQLite file, then a throwaway database of your production store's engine. What it does with a test quote depends on what the quote is:

- **A new quote or a renewal** is made in the app, priced, saved, reopened and marked final. If your sheets have an Export to Excel whose layout is **Cells**, it is then exported with each of them.
- **An MTA or a cancellation** is priced and charged. It isn't saved or exported, as there is no policy in the store for it to change.

If a step fails, the check fails. The one exception is a test quote that can't be marked final because it isn't complete, or fails one of your checks: the report says what it lacks, and nothing is exported for it. If a complete test quote gets that note, underwriters won't be able to mark theirs final either, so put it right before you release.

A test quote that holds a field you have since renamed or removed fails as well. Open it in [Preview](../building-the-workbench/preview.md#test-quotes), fill in what it lacks, and press **Replace**. If it is an MTA or a cancellation, [make it again](../building-the-workbench/preview.md#a-test-quote-of-an-mta-or-a-cancellation) instead, or what you fill in is charged as part of the change. You can run the test yourself after `haute app build`; it changes no environment's database.
