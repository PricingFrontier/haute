# Releasing

Each change merged to `main` is rolled out to the staging app on its own, and to
production when you ask for it, by the workflows `haute init` wrote
([GitHub Actions](ci/github-actions.md), [GitLab](ci/gitlab.md),
[Azure DevOps](ci/azure-devops.md)).

## The packaged app test

Before any app is rolled out, every pull request and every merge tests the packaged app
(`haute app test`): it serves the release on a store made for the run alone, a SQLite
file and then a throwaway database of your production store's engine, and takes each of
your test quotes through it, making a quote, pricing, saving and reopening it, marking it
final and exporting it by each Export to Excel laid out as **Cells**. A step that fails
fails the check. You can run it yourself after `haute app build`; it changes no
environment's database.

## Rolling out

A rollout starts the new release beside the one the app runs, which keeps taking quotes
until the new one is ready: the app is not taken down to be updated, and a release
that never becomes ready never takes a quote. The rollout gives it ten minutes, so a
release that cannot start fails the run after those, not at once. Azure then moves every
request to the new release and stops the old one. The rollout then checks the app: the new release itself
answers, it signs no one in but through Azure, and its quotes are open. A release that
fails its check is replaced by the one before it, having taken the app's requests while
it was checked, for five minutes at most. A
release whose quotes are closed because the environment's tables don't fit your schema yet
stays, and the run fails naming each difference: once the database's owners run the schema's SQL,
its quotes open within seconds with no new run, and running the failed stage again passes
without changing the app. Until then underwriters are told the database doesn't match the
form, and can open no quote. To add a field without closing quotes at all, have the SQL run
first ([A new field without closed quotes](#a-new-field-without-closed-quotes)).
Production takes the release staging runs for the commit
you promote, and is refused when staging runs another. Each app's Azure tags
`haute-image`, `haute-release` and `haute-commit` say what it runs.

A page opened before a new release is refused when it prices or saves, and offers
**Reload**, which picks up the release; its unsaved values stay in the browser.

## Trying a branch on the dev app

With a dev app ([The apps](hosting.md#the-apps)), you can try a branch on a hosted app
before you merge it. The dev stage runs only when someone starts it, on the branch or pull
request to try:

- **GitHub**: under **Actions**, choose **Release → Dev**, then **Run workflow** on the
  branch.
- **GitLab**: press ▶ on the `deploy-dev` job of the merge request's pipeline, or use
  **Run pipeline** on the branch.
- **Azure DevOps**: choose **Run pipeline**, pick the branch and tick **Deploy this branch
  to the dev app**.

Without a dev app set up, the stage fails at once, naming what is missing: the `DEV_`
secret on GitHub and GitLab, the `dev` environment or the dev service connection on Azure
DevOps. A dev app named by
half in `haute.toml` fails at the rollout, naming the empty value.

It builds that commit's release, its test quotes included, pushes its image and rolls the
dev app out to it, checked as any rollout is. There is one dev app, so it runs whichever
branch was rolled out last, and its `haute-commit` tag names the commit. Two branches
started together are rolled out one after the other.

The dev app keeps its quotes in the `dev` database, the one `haute app serve` uses. A
branch whose schema adds a field needs its SQL run on `dev` first, or the dev app's quotes
stay closed ([Changing an environment's tables](#changing-an-environments-tables)).

Nothing waits on the dev stage: a pull request's checks run as before, and a dev stage
nobody starts holds up nothing. One that fails holds up nothing either: on GitHub and Azure
DevOps it runs in a run of its own, not the pull request's, and on GitLab it is allowed to
fail. A branch made before the dev stage was added has no dev stage until you merge `main`
into it. GitHub lists **Release → Dev** only once the change that adds it is on `main`.

## Comparing staging with production

Once staging is rolled out, the same run compares it with production on quotes your
underwriters saved (`haute app impact`), for whoever approves production. It prices up to
100 of production's final quotes, newest first, on both apps, changing nothing, and keeps
`impact_report.md` as the run's artifact:

- the output fields only one release has, listed once;
- for each output field both releases have, how many quotes it moved in, and its largest
  rise and fall;
- each quote whose prices moved, with production's value, staging's and the change; a
  schedule's rows are matched by its index in each release, even renamed, and a schedule
  whose index gets its values another way in the new release no longer compares;
- the quotes that no longer compare, those the new release refuses, and those production
  could not price.

When the pipeline fails on a quote, the app tells the underwriter that it failed and gives
an incident id, never the error itself, which can name files and settings. The report
names that incident and the app whose log holds what failed, so you can find it there.

A price that moves never fails the run. The run fails when staging fails on a quote
production prices, or when an app can't be reached; an app Azure has scaled to nothing is
given five minutes to start. Before production's first release
there is nothing to compare against, and the report says so. The report names quotes by
reference and option and holds output values, never what was typed, but anyone who can
read the repository's runs can read it.

## Undoing a release

A release that fails its rollout is replaced by the one before it on its own
([Rolling out](#rolling-out)). To go back from one that rolled out and runs but is wrong,
pricing too high, say, undo its change on `main` and release again:

1. On your repository's site, open the pull request that brought the change in and choose
   **Revert**: GitHub, GitLab and Azure DevOps each offer it on a merged pull request. It
   makes a branch that undoes the change and a pull request for it.
2. Merge that pull request. Staging is rolled out to it, as to any change merged to `main`.
3. Read the impact report: the prices the release moved should move back.
4. Start the production rollout.

Production runs the wrong release until then. If a later change touched the same lines, the
site can't make the revert: undo the change by hand on a new branch
([Starting your next change](../building-models/versions.md#starting-your-next-change)).

Undoing a release changes no table. A column it added stays, and the earlier release takes
no notice of it. A type or key change run in SQL for it stays too, and the earlier release
may find its tables don't fit, so its quotes close
([When the tables don't fit the release](#when-the-tables-dont-fit-the-release)): agree
with the database's owners when to change it back.

Quotes saved while the wrong release ran keep the prices it gave them. A draft is priced
again by the earlier release when it is next opened to edit, and must be saved again before
it can be marked final. A final quote keeps its price until someone amends it.

## When the tables don't fit the release

The app starts whatever its database holds. Until the tables fit its release it opens no
quote, new or saved, and prices none, and the page says quotes are unavailable and why: a
table or column missing, of another type or holding less than the app keeps in it (a
`REAL` for a Decimal field, shorter text, `VARCHAR` for `NVARCHAR` on SQL Server), a
primary key, unique key or foreign key other than the one the schema's SQL makes, a
permission the app's identity lacks, a database it cannot reach, or no environment named.
A column holding more than the schema's SQL makes, a key or index named otherwise and a
missing index that is not unique are fine. Each part of the app checks only the tables it
uses: the Quotes page's list needs `quote_details`, and a quote needs every table. It
checks again at most every 10 seconds, so once the tables are put right quotes open with
no restart. The app's
identity needs to read, insert, update and delete in the form's tables and to read and
insert in haute_activity.

## Changing an environment's tables

Haute never changes an environment's tables, `dev` included. Open **Schema** and
choose an environment in **Database** to compare its tables with your working schema.
**Local** shows the schema without a database comparison. Previously fetched database
schemas are cached across sessions; press **Refresh** to fetch the current tables.
Field statuses open the corresponding database details. For a field the database lacks,
**Renamed from** names the database column that held its values under an old name, so
the comparison checks that column as the field's; it moves no data. **Database changes** lists
missing columns, type changes and key changes grouped by table, labels missing tables
**New table**, type changes **Type change**, a key column renamed for its index **Rename**
and a table given a new key **Key change**. Its heading counts them. **No additions** means all schema
names are present and no column needs converting; keys, the type of an index or of a
quote_details column, or other details can still differ. The fetch time is in **Refresh**'s tooltip.

**Export SQL**, beside **Refresh**, opens the query for the selected database and your
current working schema, including unsaved edits. Use **Copy SQL** or **Download SQL**.
The script creates new tables and columns, and changes a column the database holds under
the field's name to the field's type, converting each value as it stands. That works on
SQL Server and PostgreSQL. SQLite cannot change a column's type, so there the script says
how to rebuild the column instead. The script runs as one transaction: if a value cannot
convert (`n/a` in a column becoming Integer), it stops and nothing changes, additions
included. A renamed field becomes a new, empty column of its type; the old column and its
values stay intact, even if you chose it in **Renamed from**.

A many-row table's index is its rows' key, and Haute knows it by its place in the
table's primary key, whatever it is called. If you rename the index, the script renames
the key column to match, keeping its values and the key. A table made by a Haute from
before 5 November 2026 is keyed by Haute's own row number, `quote_row`, with the index
in a column beside it. The script makes that column the key instead. A numbered index
takes `quote_row`'s number; that store never wrote one, so its column is empty. If a
numbered index's column already holds values, its key isn't moved. The index's type is converted, and the
primary key is dropped and made again on the index. `quote_row` stays, allowing blanks,
with its `DROP` left commented out. If an index value is missing or appears twice in a
quote, the script stops and nothing changes. SQLite cannot change a table's key, so there
the script says how to rebuild the table instead.

quote_details' types, the type of an index whose name is new, and other keys are
unchanged. Data transfers, those changes and removal of old names are manual work for the
database owner.
The SQL adds missing columns even when existing keys or row structure differ. If a
name cannot be added, its specific reason appears in the list and SQL comments;
other valid additions can still be exported. Have the database owner review and run the script, then
press **Refresh** to compare the actual tables again. Coordinate manual structural
changes with the app release, since a running app may still use the old structure.
Copying SQL or saving the schema does not change the database or verify release
compatibility.

Download the script and keep the file before anyone runs it: once a database holds a
column, Compare has nothing left to add for it, and the script for that database is
gone. The script names no database, so one exported against staging also runs on a
database your computer cannot reach, such as production, when the two hold the same
tables in the same SQL schema. It names each table in the schema of the environment it
was exported against, so an environment whose tables are in a schema of its own, such as
one sharing a database with another, needs a script exported against it, or the
database's owners change the schema the script names.

## A new field without closed quotes

A field you add to the schema needs a column in each environment's database. Release it in
this order and underwriters never see quotes close:

1. Add the field in **Schema**, use it on your sheets and in your pipeline, and save.
2. Choose an environment in **Database**, press **Export SQL** and download the script.
   For an added field it is one `ALTER TABLE ... ADD`, and the new column allows blanks.
3. Have the database's owners run the script on every environment's database: `dev`,
   staging and production. An environment whose tables are in a SQL schema of its own
   needs its own script ([Changing an environment's tables](#changing-an-environments-tables)).
4. Commit, push and merge as usual.

The release that is running takes no notice of a column it doesn't know, so it keeps
taking quotes while the databases are changed, and the new release finds its tables ready.
Quotes saved before the field existed open with it empty, so give the pipeline something to
price them with: `pl.col("deductible").fill_null(0)`, for example.

This order is for a field you add. Changing a field's type alters a column the running
release reads, so agree the moment with the database's owners and expect quotes to be
closed between the script and the release.
