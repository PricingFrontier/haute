# Workbench roadmap

## Scope

The workbench inside Haute is specified in [the workbench
specification](../workbench/high-level.md): the form file and its tables, the Workbench
Input and Workbench Output, the Workbench view with its schema editor, its sheets, the
sample priced live and Preview, and the form on the save ledger. How a deployed pipeline
reads a quote in the workbench's shape is specified in [the deploy
specification](../deploy/high-level.md). The packages below are what neither covers: the
underwriter app, which carries the sheets and the pipeline to the host a project uses; the
delivery of a workbench project through CI, from a merge to `main` to that app; the schema
changes and environments that keep the quote store, the form's own tables in the user's
database, in step with the form, and the server databases it runs on; how underwriters
manage their quotes in the app, and endorse, adjust and cancel those bound;
exports from the app; and test quotes analysts keep and price again.

`WB-25` is the app's sign-in, which waits on the Azure work.

`WB-38` comes from the 25 October 2026 codebase review (finding FWB-7): what it found
in the Workbench view's Allowed field.

`WB-50` comes from the 9 November 2026 codebase review. Its entry says whether it was
confirmed by running the code or read from the source; it was not run against a hosted app
or a server database.

`WB-51` and `WB-52` were reproduced on 10 November 2026 through the editor's routes. Both
come from leads the October reviews left unverified.

`WB-55` comes from the review plan's third sweep of failed writes on 11 November 2026. It
was reproduced on a SQLite quote store with a second process holding the file, as a
database browser or a backup does; no server database was used.

`WB-56` to `WB-58` come from the review plan's phase 4, which ran the underwriter app on
SQL Server 2022 and PostgreSQL 16 beside SQLite on 12 November 2026, in the containers CI
uses. The main session ran each again on the three databases. `WB-59` comes from the same
phase's carrying of projects made on Windows to Linux, and was run again on Windows.

`WB-74` comes from the review plan's phase 4, the quote store on PostgreSQL 16 and SQL
Server 2022 under repeated requests, lost connections and hand-made schemas. A worker
built the run and the main session ran it again on 16 November 2026.

`WB-78` is what the validations of 25 November 2026 left for later: a check that warns
without stopping Mark final.

`WB-81` was designed with the owner on 22 December 2026. Codex reviewed the
design twice that day and the merged text once more, and the package was changed for what
each found.
`WB-82` was found then, and is separate from it.

## Priorities

**Start with:** `WB-50`

| Package | State | Priority | Outcome |
|---|---|---:|---|
| WB-07 | Planned | P3 | The underwriter app runs on a Databricks App, on AWS or on an internal platform as it runs on Azure Container Apps, each signing underwriters in its own way. |
| WB-08 | Planned | P3 | An export template's change starts a workbench project's release, and CI drives the packaged app's sheets in a browser. |
| WB-11 | Planned | P3 | An Export fills the analyst's own workbook template, writes a cell for each row of a table, and names its cells as a template names them. |
| WB-12 | Planned | P3 | An analyst saves the quote typed in Preview as a test quote in `tests/quotes`, prices every test quote again from Preview as the pipeline changes and accepts what moved, and CI reports the test quotes whose outputs moved. |
| WB-13 | Planned | P3 | An underwriter records how a final quote that was not bound ended, and archives or reassigns many quotes at once. |
| WB-25 | Planned | P3 | The underwriter app refuses to trust sign-in headers it was not put behind. |
| WB-38 | Decision | P3 | Allowed values typed into an older form are either refused by the form schema or canonical; the Allowed field stops calling a shape the server accepts "older". |
| WB-50 | Planned | P3 | A save the store is bound to refuse is refused before the quote is priced. |
| WB-51 | Planned | P3 | A form request whose column name is not text is answered 422 naming it, never 500. |
| WB-52 | Planned | P3 | The form's save refuses a column named with a Python keyword, as the tables route and the editor do. |
| WB-55 | Planned | P3 | A SQLite store held exclusively, damaged or deleted is said as such at start, naming its file. |
| WB-56 | Planned | P3 | On SQL Server a quote address with a trailing space names no quote, as on the other databases; no row is stored under a padded reference. |
| WB-57 | Planned | P3 | A search of the quote list finds the same quotes on SQLite, SQL Server and PostgreSQL, for accented letters in any case and for a word that holds `[`. |
| WB-58 | Planned | P3 | The quote list sorted by reference or by insured is in one stated order on every database. |
| WB-59 | Planned | P3 | A release built from one commit has one id, whether its checkout has LF or CRLF line endings. |
| WB-74 | Planned | P3 | A password corrected in `.env` is used by the running editor's next Refresh. |
| WB-77 | Planned | P3 | A PostgreSQL quote store whose server keeps the connection open but never answers is refused within the statement deadline, as one that stops acknowledging is. |
| WB-78 | Planned | P3 | A validation can be a warning: shown failing, without stopping Mark final. |
| WB-80 | Planned | P3 | In the editor, an Import from a database waits out the analyst's first sign-in, as the Schema pane's read does. |
| WB-81 | Planned | P2 | An underwriter opens a policy to see its options, MTAs and cancellations together, binds an option, endorses its wording without moving its price, and quotes and actions MTAs and cancellations priced by the pipeline against the version before. |
| WB-82 | Planned | P3 | The SQL exported for a renamed field carries its saved values into the new column. |

## Planned improvements

### WB-07 — The underwriter app on other hosts
**Why:** The underwriter app runs on Azure Container Apps. `[workbench.app] host =
"azure-container-apps"` names the host whose sign-in fronts it; `haute app build` writes a
release of the sheets and the pipeline, with an id taken from what prices a quote, and, with
a pinned `[deploy.container] base_image`, the image's build context, which `--image` builds;
the app signs in the principal Azure's built-in authentication sets on each request and
refuses a request without one; and `haute app serve` runs the same app on an analyst's
machine. That host is the only value the setting takes, so a project on a Databricks App,
AWS or the company's own platform cannot run the app. A Databricks App runs a source bundle,
not an image, with a per-file size limit a model can pass, and signs users in through the
workspace's proxy; a load balancer's sign-in on AWS asserts the user in a token it signs,
which the app would have to verify; an internal platform's proxy asserts the user its own
way. The principal Azure asserts is trusted because the app is reachable only through
Azure's front, which strips those headers from what a client sends: a property of each
Container App's ingress that the project's IT team confirms, not one the app can check.

**Plan:** Each host is a value of `[workbench.app] host`, with the identity that host
asserts read, verified where the host signs it, and a request without it refused, as for
`azure-container-apps`; the release and the app stay the same. A Databricks App first, when
a project asks for one: the release packed as the App's source bundle, its `app.yaml`
starting the same entry point; models past the per-file limit held in storage the App reads,
checked against the digest the release records; and the user the workspace proxy asserts,
inside the trust boundary of hosted-databricks-app. Then AWS behind a load balancer's
sign-in, its token verified against the region's published keys, and an internal platform's
proxy, configured by the header it sets.

**Acceptance:** For each host added, a release built for it runs there from what `haute app
build` writes; an underwriter the host signed in prices a quote as on Azure Container Apps;
a request without the host's sign-in, or with an identity the host did not assert, is
refused; and a release built for one host refuses the identity another host's headers carry.

**Dependencies:** The host and its sign-in, provided by the project's IT team. On
Databricks, [hosted-databricks-app](../hosted-databricks-app/high-level.md) for the proxy's
trust boundary.

**Evidence:** `src/haute/_workbench_config.py::read_workbench_config` (the one host
`[workbench.app]` takes); `src/haute/_workbench_app.py::create_app` (the identity read by
host) and `::build_release` (the release and the image's build context);
`src/haute/deploy/_container.py::prepare_build_directory` (the image's Dockerfile).

### WB-08 — The workbench project's CI/CD
**Why:** A workbench project's workflows validate the project and the app's release on every
pull request and on a push to `main` that changes a release input, test the packaged app
there (`haute app test`: the release served on a store made for the run alone, on SQLite and
on the server engine production's store runs, each test quote made, priced, saved, opened
again, marked final and exported through the app's routes), publish the app's image once and
roll staging out to it, and roll production out by hand
([workbench](../workbench/high-level.md)). What the release flow still lacks: the export
templates of WB-11, once they exist, start no release; and no step drives the sheets
themselves in a browser, so a page that does not load or draw is found by an underwriter.

**Plan:** The release triggers gain the export templates where their specification puts
them, as they arrive. The packaged app's test gains a browser run of the sheets: the
release's page loaded against the app `haute app test` serves, a test quote typed into it
and saved, as the editor's own browser tests drive it.

**Acceptance:** A change confined to an export template starts the release; a pull request
whose packaged app's page cannot open a quote or save one fails before any host sees it.

**Dependencies:** WB-11 (the export templates).

**Evidence:** `src/haute/_scaffold.py::workbench_ci_files` (the trigger paths and the
validate jobs); `src/haute/_workbench_app_test.py` (the packaged app's test).

### WB-11 — Exports from templates
**Why:** The underwriter app exports a final quote as the Excel workbook of cells the
analyst lays out in the Export's settings, Haute making the workbook, the release that
priced the quote named in it and the export recorded in the quote's activity; Preview runs
the same Export on the sample ([workbench](../workbench/high-level.md)). An Export writes
files alone: a saved quote is in the store's database already (decided 22 November 2026).
What the decided first format left for slices of their own: a template, the analyst's own
workbook filled in place of one Haute makes; a cell for each row of a table, with a row for
each value; and cells named in a template in place of an address. The CSV and the workbook
of a sheet per table are laid out and drawn disabled.

**Plan:** Each a slice. A template lives in the project beside the form and ships in the
release, so a change to one starts the workflow of WB-08 and is tested there against the
test quotes; an export of a template keeps the template the release ships, so a quote
exported again later uses the current one. Then the cell for each row, and the named cells,
both reading the template's own names.

**Acceptance:** An Export naming a template fills it from a final quote in the app and from
the sample in Preview, its other sheets and formatting kept; a change to the template
starts the release, and the template's output for the test quotes is checked in CI.

**Dependencies:** WB-08 for the release trigger and the check in CI.

**Evidence:** `src/haute/_workbench_export.py` (`quote_export` and `preview_export`, an Excel
workbook of cells written); `src/haute/_workbench_form.py::ExportWidget` (the Export's
settings, read strictly); `frontend/src/workbench/panel/ExportSettings.tsx` (where they are
chosen).

### WB-12 — Test quotes in Preview
**Why:** Analysts need quotes they keep and price again as the pipeline changes, so a change
to the pricing shows on the quotes they know. A first version was taken out on 23 October
2026, to be built out again later. Its quotes were saved from the sheets in Preview, run in
bulk, accepted and deleted from a panel there, and kept in a SQLite file committed with the
project, which git diffed as text and merged quote by quote. Deploy's check and the smoke
test priced them again, and a pull request's changes to them were reported on it. Its
commits are `352823c4d`, `d4249d583`, `448aee189`, `42a7309b3` and `5ccc51fff`, and
`c44884922` took it out. Its
pricing went through the preview route, which answers at most 10,000 rows of a table, so a
quote whose many-row table ran past that could not be kept.

**Plan:** Decided with the owner on 1 November 2026: test quotes are kept in the
project's test-quote folder, `[test_quotes] dir`, `tests/quotes` unless it names another,
where deploy's test quotes already live; each is saved from the quote typed in Preview; in a
workbench project CI reports a test quote whose outputs moved and fails only one that does
not price; an automated project's dry run and deploy keep failing on a moved output. The
rest follows from those.

*The file.* One JSON file per test quote, `<name>.json`, holding the one-row array deploy's
test quotes take, `[{"input": ..., "expected": ...}]`, so the dry run, deploy's check,
`haute app build` and WB-08's packaged-app tests read one format. `input` is the effective
request Preview prices: the request the sheets build (`quote_request`), with the identity
Preview stands in for an unsaved quote (`quote_reference` `PREVIEW`, `quote_option` 1)
written into its `quote_details`, so the file prices as it stands wherever it is read.
`expected` is the Workbench Output's answer in the price route's shape: every table, one-row
tables included, a list of rows by table name, values JSON-safe as the route sends them
(dates as ISO text, a non-finite number as null, a document pruned as the route prunes it).
Every pricing of a test quote, in Preview and in CI, renders its answer through that one
normalisation before it compares. A name is letters, digits, spaces, hyphens and underscores,
up to 100 characters; a name that matches an existing file's ignoring case is refused, and
the file's whole path is checked as any project write's is (inside the folder, no link,
junction or hard link). Saving under a new name refuses one that matches an existing file
ignoring case; replacing a test quote targets the file the analyst picked from the list,
under its own spelling, after asking. A file in the folder that holds anything else (several rows, an
input-only smoke case, another Input's request) is not a Preview test quote: Preview lists
it as one it cannot open, and CI prices it as deploy does today.

*Replaying, not rebuilding.* A test quote is priced from its stored `input`, never rebuilt
from the sheets, so Preview and CI price the same request and accepting new outputs keeps
them with the request that produced them. Opening one onto the sheets is a view: each
table's and column's value is put back by name as the sheets hold it, as the quote store
puts a saved quote back (true and false as a ticked or empty box, a number as plain text, a
date as ISO text), preset rows placed by the column's values; a value whose table
or column the form no longer has, or that a column's type or options no longer take, is
listed as not opened. Changing the sheets and saving under the same name replaces the test
quote with the new request and its pricing, after asking.

*Pricing whole.* A test quote is priced by a route of its own on the editor's server through
the scorer the app prices with (`score_graph` on the project as saved, resolved as
`haute app build` resolves it, the project saved first when it has unsaved changes), its
response whole rather than cut at the preview route's 10,000
rows; a quote past the request body limit, or one that runs out of memory or time, is a
failure named as such, never a truncated answer. Pricing all runs one quote at a time and
can be cancelled.

*Moved.* One comparison, used by Preview and CI alike, compares `expected` with the new
answer on the outputs of the form as it stands: a one-row table column by column; a
many-row table's rows matched by its key (its index, the column giving its rows, or, for a
table of outputs alone, the outputs marked as keys), else by position
when the counts match; a number moved when it differs by more than a millionth of a percent
of the expected value, or by more than the row's `tolerance_pct` when it gives one; a field
only one side holds named as added or removed. The outcomes are unchanged, moved (each
field and row named, the expected and new values), no longer compares (a key held twice or
empty, counts by position that differ) and failed (it did not price). An automated project's
dry run and deploy keep their strict comparison.

*Saving, accepting, deleting.* Each is a project write as the editor's others are, serialised
against saves and branch switches and refused on a branch other than the one the run was
made on. Each names the revision (a digest of the whole file) it was decided on, checked
inside the write: Save writes a new file atomically; replacing, Accept and Delete act only
while the file is still that revision, Accept also only while the run's pipeline and form
are those on disk, so an edit from another tab or outside the editor is never overwritten;
Accept all accepts each quote that still matches and names any that did not. Each lands on the save ledger as a save does (captured for
the milestone Commit, not merely staged), reporting a write that succeeded but was not
captured, and asking for the git identity first, as Save does.

*CI.* Pricing test quotes answers structured results, each quote ok, moved (with its
differences), no longer compares, or failed, instead of the dry run's one error status.
In a workbench project `haute app build` passes with moved and no-longer-comparing quotes,
prints each with its fields, writes `test_quotes_report.md` in the working directory whatever
the outcome, and fails when a quote failed to price or a file is not a test quote; a
workbench project with no test quotes builds. The generated validate jobs keep the report
as an artifact whether the job passes or fails, `haute ci update` writing them again, and
WB-08's packaged-app tests apply the same rule. Workbench `haute init` writes no starter
test quote; the folder appears with the first save.

Not decided yet: opening a quote from a quote store's tables into Preview, which would then
be saved as any typed quote is. A real quote carries customer data, the insured and broker in
`quote_details` and whatever its input tables hold, into git once saved; whether it is
blanked, which environments it is read from, or left to the analyst is the owner's to decide
first.

**Acceptance:** An analyst saves the quote typed in Preview as a test quote, and it appears
in `tests/quotes` as `<name>.json`, one row in deploy's test-quote shape whose `input` prices
as saved, captured on the save ledger; opening it puts its values back on the sheets and
names any it cannot; after a change to the pipeline, pricing all of them again marks the one
whose output moved and accepting it rewrites its `expected`, refused when the file changed
since it was priced; a quote whose schedule runs past 10,000 rows is saved, priced again,
compared and accepted whole; a workbench pull request whose test quote's output moved passes
its validate job, the kept report naming the quote and the field, while one whose test
quote fails to price fails it; an automated project's dry run still fails on a moved output.

**Dependencies:** None.

**Evidence:** The commits above (the first version); `src/haute/deploy/_validators.py`
(`score_test_quotes`, deploy's test-quote rows `{"input", "expected", "tolerance_pct"}`
and the expected-output comparison that fails the dry run);
`src/haute/deploy/_config.py::test_quote_files` and `_test_quotes_dir` (`[test_quotes]
dir`, `tests/quotes` by default); `src/haute/_workbench_app.py::build_release` (the release
validated and its test quotes priced as a deploy does); `src/haute/_workbench_tables.py`
(`quote_request`, the request the sheets build); `src/haute/_workbench_impact.py`
(`compare_quote`, the comparison of two answers' tables);
`src/haute/_workbench_input.py` (the stand-in identity Preview prices an unsaved quote
with); `src/haute/_workbench_app.py` (`price_values`, the app's whole pricing through
`score_graph`, `priced_tables` and `finite_document`); `src/haute/routes/_helpers.py` and
`src/haute/routes/_save_pipeline.py` (project writes serialised against saves and branch
switches, and the save ledger's capture); `src/haute/cli/_init_cmd.py` (the starter test
quote `haute init` writes today).

### WB-13 — Managing quotes in the underwriter app
**Why:** The underwriter app opens on its quotes ([workbench](../workbench/high-level.md)):
the Quotes page lists them by who they are with, by stage and by archive, searched and
ordered, from their quote details, Haute's `quote_details` table, whose row each revision
keeps; a quote has a reference, numbered revisions each saved priced or unpriced and
priced again on the server, a handover note, an assignee, a
final revision reopened with a reason, an archive, and the duplicates, renewals and
alternatives made from it, with a history of who did what; a reader sees every quote and
changes none. What underwriters still keep elsewhere is the rest of a quote's commercial
life: nothing records whether a final quote was declined or not taken up (bound is WB-81's),
so the lists cannot tell open work from closed; and archiving or reassigning many quotes is done
one at a time. The store keeps no revisions, so comparing two of them is not part of this
package.

**Plan:** Decisions first, recorded here before each slice: which outcomes a quote can close
with, and whether a project names its own. Then, each usable on `haute app serve`:
outcomes, recorded on a final quote in its activity log with who and when, and listed apart
from the open quotes; and archiving and reassigning a selection of quotes at once, each
checked against its version, a quote moved on since named without undoing the rest. Exports
stay WB-11's.
A quote's validity left with `quote_details.valid_until`, taken out on 2026-10-24 as no
project used it; a project that needs it keeps a date of its own.

**Acceptance:** An outcome recorded on a final quote is listed with who recorded it and
when, and the quote leaves the open lists; a selection of quotes is archived or reassigned
at once, a quote moved on since refused by name and the rest changed.

**Dependencies:** The decisions above, and WB-81, whose bound stage the outcomes sit beside.

**Evidence:** `src/haute/_quote_store/_book.py::QuoteBook` (the quotes, their changes and
lists, without outcomes); `frontend/src/app/QuotesPage.tsx::QuotesPage` (one quote changed
at a time).

### WB-25 — The app's sign-in
**Why:** The app trusts the Easy Auth headers because `release.json` names the host, so a
container reached without Easy Auth in front signs in whoever names themselves, with edit
rights when no edit role is set. The owner takes it up with the Azure work in the next pull
request.

**Plan:** Decided with the owner on 22 November 2026: an explicit trust setting that
`haute app rollout` sets. The app trusts the host's sign-in headers only while an
environment variable on the Container App says the host's sign-in stands in front of it;
`haute app rollout` sets it after reading the Container App's authentication and finding
it enabled and requiring a sign-in for every request, and refuses the rollout otherwise.
Without the variable every request but the health check is refused 401, naming it. `haute
app serve`, which signs the analyst in itself, is unchanged.

**Acceptance:** A release started without the variable refuses a request carrying Easy
Auth's headers (401, naming the variable); `haute app rollout` onto a Container App whose
authentication is off, or lets a request through unsigned, stops before the image is
rolled out, saying so, and onto one that requires sign-in sets the variable and the
hosted check passes; `haute app serve` signs the analyst in as before.

**Dependencies:** None.

**Evidence:** `src/haute/_workbench_app.py::create_app` (the principal read from the
headers when the release names its host); `src/haute/_workbench_rollout.py` (the Container
App's authentication read as a rollout runs, `_client_id`).

### WB-38 — Allowed values typed into an older form
**Why:** The Allowed field carries a branch for "values typed in, as an older form holds
them" (`TYPED_IN`), a shape the builder can no longer produce and `schemaProblems` names
as a problem, while the server's `FormSpec` still accepts `options` with
`options_source` null. Under the canonical-only policy historical input gets no special
status: either the server refuses the shape and the branch goes, or the shape is
canonical and should not be called "older".

**Plan:** Decide. Either `FormSpec` refuses `options` without `options_source` for input
columns, and `TYPED_IN`, its test and the problem text are removed; or both stay and the
specification and the field stop calling the shape older.

**Acceptance:** One of the two, with the workbench specification saying which.

**Dependencies:** None.

**Evidence:** `frontend/src/workbench/schema/AllowedField.tsx::TYPED_IN`,
`src/haute/_workbench_form.py::FormSpec`, `frontend/src/utils/workbenchForm.ts`.

### WB-50 — A save that cannot land is refused before pricing
**Why:** Read from the source. Saving a quote reads the quote, prices the
values (up to the price timeout, in one of four pricing places) and only
then calls the store, whose compare-and-swap refuses a save over a version
that moved on, a final quote or an archived one. The quote just read already
holds its version, its stage and whether it is archived, so the refusal is
known before the pricing starts. An underwriter saving over a quote a
colleague just changed waits for a price that is then thrown away, and holds
a pricing place while they wait.

**Plan:** Check the version, the stage and the archive flag from the quote
just read and refuse before pricing. Keep the store's own check, which still
decides a race between the read and the write.

**Acceptance:** A save over a stale version is refused without a pricing
call, asserted by a counter on the pricing function; a save that races a
concurrent change after the read is still refused by the store.

**Dependencies:** None.

**Evidence:** `src/haute/_workbench_app_quotes.py::save_quote`;
`src/haute/_quote_store/_book.py::QuoteBook`.

### WB-51 — A form whose column name is not text is refused, not answered 500
**Why:** Reproduced. `PUT /api/workbench/form` with a `quote_details` table
whose column carries a list or an object as its `name` answers HTTP 500,
"Operation failed. Check the server logs for details."; the log holds
`TypeError: unhashable type: 'list'`. The form brings an earlier Haute's
`quote_details` columns up to date before the model checks anything: it
looks each name up in a set of retired names and builds a set of the names,
and neither works on a value that cannot be hashed. A `TypeError` raised
there is not turned into a validation answer. The same body with an unknown
key on the column is answered 422 naming it, and the same column in the form
file on disk is refused when the form loads, with a 409 naming the file and
the column. Every route whose body carries a form runs the same step; only
the save was called. The editor never builds such a body, so this reaches a
hand-made or damaged request. The 28 October audit recorded the lead for a
column's `id`, which the model now refuses by name.

**Plan:** Leave a table whose column names are not all text for the model's
own check, as the step already leaves a column that is not an object.

**Acceptance:** The two bodies are answered 422 naming the column's name,
and nothing is written. A test sends each JSON type as a column's name to
each route whose body carries a form and expects no 500.

**Dependencies:** None. Haute has no users, so the step that upgrades an
earlier form could instead be removed without a migration.

**Evidence:** `src/haute/_workbench_form.py::FormSpec._brings_quote_details_up_to_date`;
`src/haute/routes/workbench.py::put_workbench_form`.

### WB-52 — The form's save refuses a column name the pipeline cannot use
**Why:** Reproduced. Saving a form with a column named `class` or `None`
succeeds: `PUT /api/workbench/form` answers 200 and writes the form. The
tables route then refuses the form that was just saved:
`GET /api/workbench/tables` answers 422, "The Workbench Input's table
'policy' has a column 'class', which cannot name a frame's column: a column's
name is letters, digits and underscores, not starting with a digit and not a
Python keyword." The save holds a column's name to the identifier pattern
alone. The tables route and the editor's own check also refuse a Python
keyword. So the server accepts and stores a form its own pipeline cannot
read, and the refusal comes later from another route. `class`, `in`, `is`,
`as` and `or` are all names a form's author might choose. The 25 October
audit recorded the difference without running it.

**Plan:** Hold a column's name to the one rule, `is_frame_label`, when the
form is saved, with the tables route's wording.

**Acceptance:** A save with a column named `class` is refused naming the
table, the column and the rule, and the form on disk is unchanged. A test
runs one list of names through the save, the tables route and the editor's
`columnNameProblem` and expects one verdict from all three.

**Dependencies:** None.

**Evidence:** `src/haute/_workbench_folder.py::folder_name_problems`;
`src/haute/_workbench_tables.py::check_tables`;
`src/haute/_graph_utils.py::is_frame_label`;
`frontend/src/utils/workbenchForm.ts::columnNameProblem`.

### WB-55 — A SQLite store held exclusively, damaged or deleted is called what it is
**Why:** Reproduced on 11 November 2026, with nothing patched. A store file
cut to half its length is now said to be damaged at every start, but not
which file. While a second program holds the file exclusively, the app
answers after 14 seconds: "The quote store's database is in 'database is
locked' mode and could not be put back to a rollback journal: close
whatever else has it open and try again." The lock's error text sits where a
journal mode's name belongs. The sweep saw a store file deleted between runs
come back empty and be refused as a mismatch, with nothing saying that the
file was gone.

**Plan:** Name the damaged file. Tell an exclusive lock apart from a journal
mode the store cannot leave, and say that another program holds the file.
Say that the file is gone before making an empty one.

**Acceptance:** With the file cut short the app says at start that the
store's file is damaged, and names it. With an exclusive lock held, the
answer names the lock, not a journal mode. With the file deleted, the app
says that it is gone.

**Dependencies:** None.

**Evidence:** `src/haute/_quote_store/_store.py`;
`src/haute/_workbench_app_store.py`; `src/haute/_failure_answers.py`.

### WB-56 — A quote's address with a trailing space names no quote on SQL Server
**Why:** Reproduced on 12 November 2026 on SQLite, SQL Server 2022 and
PostgreSQL 16, in the containers CI uses. With quotes `ABC-1` and `Ré-1` in
the store, the address of `ABC-1` with a space after the reference
(`/api/app/quotes/ABC-1%20/1`) answers 404 on SQLite and on PostgreSQL. On
SQL Server it opens `ABC-1`, its archive route archives `ABC-1`, and its
activity route lists that quote's changes. A priced save sent to `Ré-1`
with the space answers 200 for `Ré-1` and stores the sheet's row in
`policy_details` under the reference with the space.

SQL Server's `=` ignores trailing spaces, also under the binary collation
the store gives a reference, and the routes hand the address's reference to
the store as it came. The specification keeps a reference trimmed and says
that "two are one reference only when they are the same". An underwriter
does not type such an address; a link pasted with a space, or a program
that calls the app, sends one. The row under the padded reference is what a
report that reads the store outside SQL Server would then fail to match.

**Plan:** Read a reference from an address as the store keeps one: a
reference that is not in its kept form names no quote, on every database,
before any statement compares it.

**Acceptance:** On each of the three databases the address with the space
answers 404 from every route that takes a reference (open, save, final,
amend, archive, restore, assign, note, activity), and no row is stored
under a padded reference. The store's server tests run it.

**Dependencies:** None.

**Evidence:** `src/haute/_workbench_app_quotes.py`;
`src/haute/_quote_store/_book.py`; `src/haute/_quote_store/_schema.py`;
`specs/workbench/high-level.md`; `tests/_store_servers.py`.

### WB-57 — The quote list finds the same quotes on every database
**Why:** Reproduced on 12 November 2026 on the three databases. The
specification has a list match "every word searched for against the
reference, quote name, insured or broker whatever their case". With one
quote whose insured is "ZÜRICH RE", a search for `zürich` or for `ZÜRICH`
finds it on SQL Server and on PostgreSQL and finds nothing on SQLite, where
`re` does find it. SQLite's `lower()` folds the 26 unaccented letters only,
and the searched word is lowered in Python before it is compared with the
column lowered by the database. The same two-sided rule means `İzmir`
finds "İzmir Sigorta" on no database, and `ΟΔΟΣ` finds "ΟΔΟΣ Ltd" on SQL
Server alone.

On SQL Server a searched word that holds `[` is read as a pattern: `[x]`
also finds "x co", and `[` alone finds nothing, where the other two
databases find "[x] co" for both. The escape applied to a searched word
covers `\`, `%` and `_` and leaves `[` out.

SQLite is the store `haute app serve` uses on an analyst's machine, so a
search tried there on an accented name fails where the hosted app answers.

**Plan:** Fold the case of the word and of the column by one rule on every
database, either both in the database or with a folded column the store
writes, and escape `[` in a searched word on SQL Server.

**Acceptance:** A search for each of `zürich`, `ZÜRICH`, `İzmir`, `ΟΔΟΣ`,
`[x]` and `[` returns the same quotes on SQLite, SQL Server and PostgreSQL,
and a quote is found by any word of its insured in any case. The store's
server tests run these searches.

**Dependencies:** None.

**Evidence:** `src/haute/_quote_store/_book.py`;
`specs/workbench/high-level.md`; `tests/_store_servers.py`.

### WB-58 — The quote list is in one order on every database
**Why:** Reproduced on 12 November 2026 on the three databases. The
specification orders a list "by reference from A to Z with its options in
order, or by insured". Eight quotes `b-1`, `B-2`, `a-3`, `A-4`, `é-5`,
`Z-6`, `10-7` and `2-8`, listed by reference, come back from SQLite and SQL
Server as `10-7`, `2-8`, `A-4`, `B-2`, `Z-6`, `a-3`, `b-1`, `é-5`, every
capital before every small letter, and from PostgreSQL as `10-7`, `2-8`,
`a-3`, `A-4`, `b-1`, `B-2`, `é-5`, `Z-6`. Nine insureds listed by insured
come back in three orders, one for each database: `_x` is first on SQLite
and SQL Server and after `É` on PostgreSQL, and `Z` is before `É` on SQLite
and after it on the two servers.

The reference column has the store's exact collation on SQL Server alone;
PostgreSQL orders it by the database's own collation. The insured is
ordered by its lower case under each database's default collation, and
SQLite lowers unaccented letters only. Within one database the pages are
sound: with quotes added and archived between pages, none is repeated or
skipped.

**Plan:** State the order in the specification, where the plain reading of
"A to Z" is PostgreSQL's, and have each database produce it, by a named
collation on the two ordered columns or by a sort key the store writes.

**Acceptance:** The eight references and the nine insureds above come back
in one order on the three databases, the order the specification states,
and the store's server tests check it.

**Dependencies:** None.

**Evidence:** `src/haute/_quote_store/_book.py`;
`src/haute/_quote_store/_schema.py`; `specs/workbench/high-level.md`.

### WB-59 — A release has one id whatever line endings its checkout has
**Why:** Reproduced on 13 November 2026 with the real executable. For one
workbench project at one commit, `haute app build` gives the release the id
`d69d65737100` when the helper files under `rating/utility` are checked out
with LF line endings and `54482649bc3f` when they are checked out with
CRLF. The plan's sweep saw the same two ids for a Windows clone and a
Linux clone of that commit. The id's own description promises that "the
same project builds the same id wherever it is checked out". It is a hash
that takes the bytes of each utility file and of each artifact as they lie
on disk.

Git for Windows turns LF into CRLF on checkout by default, wherever no
`.gitattributes` says otherwise. `haute init` writes a `.gitattributes`
that keeps `*.py` and `*.json` at LF, and in the sweep's run with it the
ids agree. A project without that file differs: one made before the file
was written, one that lost it, a shipped example. The id is what tells one
release from another, "a retrained model, an edited helper"; here it tells
an analyst's build from the CI's build of the same commit. The automated
deploy records digests of the same files in its bundle's manifest, and the
sweep saw them differ the same way.

**Plan:** Hash the text files that go into the id, and into the bundle's
digests, with their line endings normalised. Keep the bytes as they are
for binary artifacts.

**Acceptance:** `haute app build` gives one id for one commit from a
checkout with LF and from one with CRLF, on Windows and on Linux, and a
changed helper still changes the id. The bundle's digests of text files
agree the same way.

**Dependencies:** None.

**Evidence:** `src/haute/_workbench_app.py::_release_id`;
`src/haute/_workbench_app.py::_utility_hashes`;
`src/haute/deploy/_request_rows.py::record_digests`;
`src/haute/_hashing.py::content_hash`;
`src/haute/_scaffold_files.py`.

### WB-74 — A password corrected in `.env` is used without restarting the editor
**Why:** Reproduced on 16 November 2026 with the editor's real server
and a PostgreSQL quote store whose password comes only from the project's
`.env`. With a mistyped value, Refresh of the database schema answers 409
"could not be reached, or it refused the sign-in". After `.env` was
corrected, Refresh in the same editor answers the same 409; an editor
started after the fix answers 200. The specification says the variables
are read afresh from `.env` under the process's own environment. They
are, but the editor copied `.env` into its own environment when it
started, so the old value wins every time.

**Plan:** Keep the values the editor itself loaded from `.env` apart
from the environment it was started with, so a re-read file replaces
them.

**Acceptance:** In the journey above Refresh answers 200 after the fix,
with no restart. A variable set outside `.env` still wins.

**Dependencies:** None.

**Evidence:** `src/haute/server.py`; `src/haute/_connections.py`;
`specs/workbench/low-level.md`.

### WB-77 — A PostgreSQL server that keeps the connection and never answers
**Why:** Read from the source and libpq's documentation on 22 November 2026. A
PostgreSQL connection's deadlines are libpq's
connect timeout (a server that never finishes the sign-in), the TCP user timeout
(data the host never acknowledges) and the server's own statement timeout. None
bounds a statement on an established connection whose peer acknowledges what is
sent and never replies: a server process stuck where its statement timeout cannot
fire, or a proxy that keeps the socket and stops relaying. psycopg has no
client-side read deadline, so the worker thread waits until the operating system
closes the socket. A pooler's own wait queue (PgBouncer's `query_wait_timeout`)
bounds the common case of a pooled server too busy to take the statement. SQL
Server's query timeout is the driver's, client-side, so it has no such gap.

**Plan:** A client-side deadline on each PostgreSQL statement and on the pool's
ping: past the statement timeout and a grace, the connection is cancelled, then its
socket shut, so the statement fails as unreachable. One watchdog serving every
connection, not a thread per statement.

**Acceptance:** Through a proxy that relays the sign-in and then stops relaying, a
quote read is answered 503 within the statement deadline and its grace, and the
connection is not handed out again.

**Dependencies:** None.

**Evidence:** `src/haute/_quote_store/_providers.py::deadline_hook`;
`src/haute/_quote_store/_providers.py::make_server_engine`.

### WB-78 — A validation that warns
**Why:** Decided with the validations on 25 November 2026. Every check stops Mark final:
a required column without a value, a value outside its range or allowed values, and a
validation, a True/false output the pipeline fills, that does not hold true. Some of a
project's conditions are for an underwriter to weigh, not for the form to enforce: a
premium far from the last one, a rate under the technical rate. Today those either stop
the quote or are not validations at all.

**Plan:** To be designed. The questions it has to answer: whether a level is a
validation's alone or a required column's, a range's and allowed values' too; whether
passing over a warning takes a reason, and where that is recorded; and how the toolbar's
Validation button tells a warning from what stops the quote.

**Acceptance:** A quote failing only warnings can be marked final, and one failing a check
that stops is refused as now.

**Dependencies:** None.

**Evidence:** `src/haute/_workbench_checks.py::quote_checks`;
`src/haute/_quote_store/_book.py` (`QuoteBook.finalise`);
`frontend/src/workbench/ValidationButton.tsx`.

### WB-80 — An Import's request and the analyst's sign-in
**Why:** Found in Codex's review of 18 December 2026. An Import from a database whose
connection signs in with `auth = "entra"` takes a token from the analyst's own
credential, and the first such request of the editor's process opens their browser
and is waited on for up to five minutes. The Import's request carries a 90-second
browser deadline (`IMPORT_TIMEOUT_MS`), which the underwriter app's Import shares, so
an Import run in Preview before any Schema check can report a timeout while the
sign-in window is still open. The Schema pane's read had the same cause and now sets
no browser deadline; the Import was left because what bounds each of its other
sources on the server has not been checked.

**Plan:** Check what bounds each Import source on the server (a file, an API, a
database, Databricks SQL). Then either give the builder's Import request no browser
deadline, where the server bounds every source, or sign the analyst in before the
Import is sent. The underwriter app's Import signs in no one in a browser and keeps
its deadline.

**Acceptance:** In the editor, an Import from a database run as the process's first
database request answers once the sign-in is finished, within the server's own wait.

**Dependencies:** None.

**Evidence:** `frontend/src/api/workbenchImport.ts` (`IMPORT_TIMEOUT_MS`);
`src/haute/_workbench_import.py::_source_engine`;
`src/haute/_quote_store/_providers.py::_analyst_credential`.

### WB-81 — Bound quotes, endorsements, MTAs and cancellations
**Why:** The owner has been asked for endorsements, mid-term adjustments (MTAs) and
cancellations. All three act on a policy, and the app has none: final is a quote's last
stage, Amend takes it back to draft, and its next save replaces what was offered. The
pipeline is sent nothing of the quote another was made from, so it cannot price a change.
And the Quotes page lists every option as a row of its own, with nowhere that shows a policy
whole.

**Plan:** Decided with the owner on 22 December 2026:

- A final quote can be marked bound.
- An endorsement is a change of clauses or wording, in fields the schema already has. It
  edits the final or bound quote itself and has an effective date. One that would move the
  price is warned of, not refused, and the agreed price stays.
- An MTA and a cancellation are new entries under the policy's reference, each with a status
  of quote or actioned.
- An MTA's premium runs from its effective date, on rates from inception or from the
  effective date, and that pricing by date is the pipeline's.
- A renewal can continue the reference or take a new one, asked each time. It is made from a
  quote in the app, or from scratch for a policy renewing from another platform or a file.
- A cancellation has a place for its reason and for a fee.
- A mistaken Bind or Action can be undone.
- The Quotes page lists one row for each policy, opening on the policy's own page, as
  underwriters work on each other's policies more than on a list of their own.
- MTAs of policies bound outside the workbench are not needed.
- Saved quotes keep up with the form through the database's own tables, with no second copy
  of a bound quote.

Everything below is proposed from those, and was changed after Codex reviewed it.

Built in this order, each step working in the app as it stands:

1. **Bind.** Built. The bound stage, the rules of each action on an option, Bind and its Undo.
   It changes no database: until step 5 every entry is in term 1, so a reference has one bound
   option and there is no column to hold its term.
2. **The previous version.** Built. The four new columns of `quote_details`, then the previous
   version's ports and request section, in every way a pipeline runs, Preview among them.
3. **MTAs and cancellations.** Built. `content_version` and `source_version`, and with them the SQL
   that adds the store's own columns to a database in use. Until step 5 the new entries are
   rows of today's list, their type shown.
4. **Endorse.** Built. On final, bound and actioned entries, with `haute_activity`'s two columns.
5. **The policy page.** Built. `term` and the rules between terms, the list by policy, and renewals
   under the same reference.

#### Entries, terms and stages

*An entry* is what a quote is today: one row of `quote_details` with its rows in the other
tables, keyed by the reference and `quote_option`. An option, an MTA and a cancellation are
each one, taking the next `quote_option` under the reference, so no table's key changes. An
entry is still shown as `ABC-1/3`, with its type beside it.

*Its type* is `transaction_type`, `new`, `mta` or `cancellation`. A renewal's options are
`new`, `is_renewal` saying the rest.

*Its term.* `quote_details` gains a column of the store's own, `term`, from 1: which period
of the reference the entry belongs to. An alternative, an MTA and a cancellation take their
source's, and a renewal under the same reference takes the one after its source's. A null
one, saved before the column, is 1.

*Its stage.* An option is `draft`, `final` or `bound`. An MTA or a cancellation is `quote`
or `actioned`, with no stage between. Bound and actioned entries are locked: of what they
hold, Endorse alone changes anything.

*The current version* of a term is its locked entry that no other locked entry was made
from. It is the only locked entry endorsed, adjusted, cancelled, renewed or undone. As each
is made from the one before, it always has the highest `quote_option` of the term's locked
entries. Which version is in force on a day follows from the effective dates; no column says
it.

| Action | Draft | Final | Bound | Quote | Actioned |
|---|---|---|---|---|---|
| Save | Yes | No | No | Yes | No |
| Mark final | Yes | No | No | No | No |
| Amend | No | Yes | No | No | No |
| Bind | No | Yes | No | No | No |
| Action | No | No | No | Yes | No |
| Undo | No | No | Current | No | Current |
| Endorse | No | Yes | Current | No | Current MTA |
| MTA, Cancel policy | No | No | Current | No | Current MTA |
| Create alternative | Yes | Yes | No | MTA only | No |
| Duplicate | Yes | Yes | Yes | MTA only | MTA only |
| Renew | Yes | Yes | Current | No | Current |
| Export | No | Yes | Yes | Once it could be actioned | Yes |
| Archive | Yes | Yes | No | Yes | No |
| Assign, handover note | Yes | Yes | Yes | Yes | Yes |

Once a term has a bound entry, no other option of it is bound, endorsed, renewed or given an
alternative. An archived entry takes no change but being restored, as now. What is made from
an entry is no change to it, so an archived one can still be duplicated, renewed or given an
alternative by the rules of its stage, as now.

*What an entry was made from.* An MTA's or a cancellation's source (`source_reference`,
`source_option`) is always the version it is priced against, never the entry its values were
copied from. Two more columns of the store's own say which contents: `content_version`, the
entry's `quote_version` when what it holds last changed, by its creation, a save or an
endorsement and by nothing else; and `source_version`, the source's `content_version` as the
entry was made. The window sends the `content_version` it was filled from, and a creation
whose source has another by then is refused, to be opened again: otherwise an endorsement
made while the window was open would be undone by the MTA, with nothing to say so.

*Sending one out at quote.* There is no final stage to send an MTA or a cancellation from,
so Export takes one at quote that meets what Action needs. As it can be saved again after,
the export's activity row holds the `quote_version` and release it was made from, where
today it holds no version, and History says when a later save changed what was sent. The
file itself is not kept. The check of the version and the row are one transaction holding
the entry's own row, so no save falls between them. A row naming a version is today read as
the change that made it, to say who a stale save lost to (`QuoteBook._replayed`,
`QuoteBook._refuse_change`): both leave an export's row out.

*One at a time.* Bind, Action, Undo, Endorse, Restore, and making any entry from another are
each one transaction that first holds the option 1 row of each reference its rules read, as
making an alternative does (`QuoteBook._next_option`), and then checks the rules here. The
references are the one acted on or made from, which a renewal or a duplicate to a new
reference does not hold today, and, for a Bind or a Restore under a reference that began as a
renewal, the one it was renewed from. That one is held first: a reference is only ever
renewed from one made before it, and an Undo holds the earlier as it reads the later, so two
transactions never wait on each other. So of two at once the second reads what the first
wrote, and the two leave what one after the other leaves: an Undo of a bound option is
refused by a renewal already made, or is made first, and the renewal is then of a final
option, which may be renewed. The app's connections run at `READ COMMITTED` on SQL Server and
PostgreSQL, set by the app whatever the database's own default, as one that waited must read
what was written meanwhile. What was priced before the transaction is written only when the
entry and its source are at the versions it was priced from. Bind, Action, Undo, Endorse and
making an entry each take an operation key as a save does, so one sent again after a lost
answer does nothing more and answers what the first did.

*What reads the draft stage today.* Each takes `quote` as a stage that is edited: the save's
one update and archiving's (`QuoteBook`), the stage a new entry is given
(`QuoteBook.managed`, which gives `draft`), the list's stages and their counts
(`QuoteBook.page`, `quote_router`, `WorkbenchAppQuoteStage`), and the page's address, stages
and tests of whether an entry can be edited (`route.ts`, `QuotesPage.tsx`, `QuoteView.tsx`,
`useOpenQuoteStore.ts`).

*What reads the final stage today.* Each takes bound and actioned with it: the Export's
route, `QuoteBook.record_export` and the page's `quoteExporter`; `final_by` and `final_at`,
kept once bound, with who locked an entry and when beside them; and the docs' SQL that reads
`stage = 'final'`. `haute app impact` samples final, bound and actioned entries together,
newest saved first. The first report after an upgrade asks a production app from before
Bind, so it names the stages with `final` last, which such an app reads alone.

*Going back.* A release on a Haute from before Bind does not know these stages or what is
recorded of them: its Quotes page fails while an entry it would list is at one, and so does
the History of any entry ever bound or actioned, undone since or not, as its activity is
kept. So once anything has been bound, a release is undone on the Haute it runs, putting back
the pipeline and not the Haute. The docs say so where they describe rolling back.

#### The Quotes page and the policy page

*The Quotes page* lists each reference once, by its leading entry: of the terms with a bound
option, the current version of the newest begun by today, by its bound option's inception, or
of the first where none has begun; or, while nothing is bound, the newest saved of its
options. An archived entry leads only where every entry is archived. So a policy renewed
under the same reference is listed by the term it is in until a bound renewal begins, and a
renewal not bound is open work under it, whatever its dates. The row holds the
reference; the leading entry's name, insured, broker and inception; its status; "Renewed
from 1 January" where the next term is bound; what is open under it, each with who has it;
and when any of its entries was last saved. A search finds a reference by any of its
entries.

*Its status* is Draft, Final or Bound, or, a cancellation being actioned, "Cancelled from 1
November" until that day and Cancelled from it. The stages on the left count and narrow to
Draft, Final, Bound and Cancelled, a policy counted as Bound until its cancellation's day.
The day is the store's, in UTC, as its other dates are.

*Open* is an entry someone may still act on: a draft, a final or one at quote, not archived,
in a term with no bound entry if an option, and not out of date if an MTA or a cancellation.

*Its lists.* The page starts on All policies, which is Team today: every reference with an
entry not archived. My work holds those with an open entry of yours. Archived holds those
with an archived entry, so a reference can be in it and in All policies. The counts are of
references. Each order is by one value for the reference, the newest save of any of its
entries, the reference itself, or the leading entry's insured, ties broken by the reference.

*The policy page*, at `/policies/{reference}`, opens from the row; under `/quotes/` a policy
with the reference `new` would open the New quote window. Its head holds the reference, the
insured and broker, the current term's dates, and which version is in force today. Beneath,
for each term, newest first, a table of its entries: type and number (Option 2, MTA 1),
label, status, effective date (an option's inception), who it is with and when it was saved,
with Read, Edit and an Actions menu as a row of the Quotes page has now. The head has New
option, MTA, Cancel policy, Endorse, Renew and Undo for the current version, each off with
its reason where the table above says no. A reference with one entry opens the same page. An
entry keeps its own address, and its bar leads back to the policy page.

*The routes.* The page reads the grouped list and a policy from routes of their own, the
grouping done in the database, which pages by reference. `GET /api/app/quotes` still lists
entries, for the impact report, its stage a list.

#### Bind and Undo

*Bind* changes a final option's stage to `bound` and nothing it holds: it is priced no more,
its checks are not made again, and it binds whichever release is running, as offered. It
needs `inception_date` and `expiry_date`, the first no later than the second, as later
changes are held to that period; without them it is refused, saying to amend it. A second
option of a term is refused, naming the one bound. Terms are bound in order: an option of a
later term is refused until the term before it is bound, though it can be drafted and marked
final, and refused when its inception is before the day that term ends, its expiry or its
actioned cancellation's date. The same day is allowed, as some policies run to the day the
next begins and some to the day before.

*Undo* corrects a mistake. It takes the current version of a term from bound back to final,
or from actioned back to quote, holding what it held, an endorsement's wording too, and asks
for a reason, kept in the activity as `undone`. It is refused, naming the entry, while
anything not archived rests on it: an MTA or a cancellation made from it, any entry of the
next term, or any entry under a new reference it was renewed to, whose option 1 names it. So
an alternative of a renewal counts though the renewal itself is archived. Undoing the second
of two actioned MTAs makes the first the current version again, and once the second, now at
quote, is archived, Undo can take the first. A renewal of a cancellation or an MTA since
undone, and any option beside it, is neither restored nor bound while that entry is at
quote, as it could not be renewed then. It is for a click or a date that was wrong. A policy
that did run and was then ended is a cancellation.

#### Endorse

*Making one.* Endorse opens the entry on its sheets to type, held as an edit is, with an
effective date beside its stage and Apply in place of Save. Apply writes the changed fields
in one transaction. There is no endorsement half made: until Apply the store is as it was,
what was typed kept in the browser as unsaved values are now. The entry keeps its stage, its
outputs and the release that priced it.

*The price does not change.* The entry keeps the price that was agreed, whatever Apply
finds. Apply first prices the entry twice on the running release, as stored and as endorsed,
and keeps neither. It warns of three things: an output, validations aside, that differs
between the two (as `_moved` compares them), shown with both values; a validation that
passes as stored and fails as endorsed, though nothing else differs; and either price that
cannot be made, with why. With none of them it writes the endorsement. With any it writes
nothing: the underwriter goes back, or gives a reason and applies it at the agreed price.
Confirming does not price again, as an output that holds the time would then differ for
ever. The warning's answer holds a key the server makes from the changes, the effective date,
the entry's version, the release and what it warned of; the confirmation sends all of them
back with the reason, and is refused, to be checked again, when they do not make that key or
the entry or the release has moved on. So the history never holds a warning made of other
changes. A warning and no
refusal, as the comparison proves nothing on its own: a referral note that repeats the
wording differs though no premium moves, and a factor under a minimum premium moves nothing.
The rates having changed since the entry was priced raises no warning, both prices being
made on the same release and the entry's own dates; the endorsement's effective date is in
the history and not sent to the pipeline.

*What it writes.* The cells changed and the rows added or taken off, and nothing else: not
the entry written whole from the sheets, as a save does, which would clear what a hidden
cell holds. A row the form no longer allows (`OpenQuote.dropped`) is left as it is. The
entry's `content_version` moves on. A table with outputs holds each row's price beside its
inputs, so there an endorsement changes cells alone: its rows are neither added, taken off
nor moved, and its index takes no typing, as the row's agreed price would go with it. A
priced item added or taken off is an MTA.

*What refuses one.* An effective date that is empty, after expiry, or earlier than the
earliest a change can take (below); a changed cell or an added row that breaks a rule of its
own column; a change to its dates, name or type; the entry having moved past the version
opened; and nothing changed. A field left alone is not checked, so one made Required since
stops no endorsement.

*The earliest date a change can take* is the latest of the entry's inception, its own
effective date if it is an MTA, and the effective date of its newest endorsement since it was
last saved, as a save makes what it holds anew. It holds
for an endorsement, an MTA and a cancellation alike, and the server answers it with the
entry. So changes are dated in the order they are made: wording endorsed from 1 September is
in the entry at once, and an MTA made from it cannot start on 15 August and carry that
wording early. It is refused, saying the entry was endorsed from 1 September.

*What is kept of it.* `haute_activity` gains `effective_date` and `changes`. An endorsement
is an activity row, `endorsed`, holding who, when, its effective date, the reason where one
was given, what it was warned of, and each change: a cell by its table, its row's index as
it was before, its column and its value before and after, an empty one given as null; or a
row added or taken off, whole. It is written with the change, in one transaction. History
lists them, and the policy page shows a count beside the entry. The tables hold the newest
wording alone, the earlier being in `changes`. The fields change at once whatever the
effective date, so wording with a date to come is on the entry before it applies, its date
in the history.

#### The previous version

*Turning it on.* The Workbench Input's panel gains one setting, Previous version
(`previous_version` in its config, false unless set). On, the node has more outputs; off,
nothing about it changes. The app offers MTA and Cancel policy only when its release has it
on, which the release's route says; Bind, Endorse and Renew need no setting. Building an app
and deploying refuse a pipeline with it on and none of its outputs connected. Always having
the outputs was set aside: it would treble every Workbench Input's outputs for projects that
adjust nothing.

*The outputs.* For each table with inputs `previous_<table>_input`, and for each with
outputs `previous_<table>_output`, with that side's columns (`_input_side`, `_output_side`).
A node table (`WorkbenchTable`) says whether it is of the previous version, its port's name
following from that, so everything that reads a Workbench Input's tables has the new ports
with no list of its own. Two ports of one name, as a table named `previous_policy` beside
`policy` gives, are refused as now, while the setting is on.

*Whose rows they are.* Every previous frame leads with the reference and option of the entry
being priced, not those of the version it was made from. So a previous table joins the
current one on the reference, `quote_option` and the index, as any two tables of the schema
join. With the earlier option there, that join would match nothing, and an MTA would charge
nothing without saying so.

*In a request.* One key beside the tables, `haute_previous`, a name no table can take:

```json
{
  "quote_details": {"quote_reference": "ABC-1", "quote_option": 3,
                    "transaction_type": "mta", "effective_date": "2026-08-08"},
  "policy": {"sum_insured": 500000},
  "haute_previous": {
    "inputs": {"quote_details": {"inception_date": "2026-01-01", "expiry_date": "2026-12-31"},
               "policy": {"sum_insured": 400000}},
    "outputs": {"premium": {"annual_premium": 12000}}
  }
}
```

It is read by the reader of the rest of the request (`read_quote`), each value typed and
refused as there, a refusal naming the spot under `haute_previous`. It gives no reference or
option. It is refused unless it holds `inputs` with both dates in its `quote_details`, and
`outputs` with a value in them: an empty section would read as a policy that had nothing,
and charge for the whole risk again. Beyond that it is read as the rest of a request, a key
the tables do not name not read and a column left out null, so the worked pipeline carries a
validation that fails when the previous premium it needs is null. An MTA or a cancellation
without it is refused, as is a new quote with it, and either of the two while the setting is
off, each saying why. For a new quote a one-row previous table is one row of nulls and a
many-row one has no rows.

*What fills it.* The store's rows of the entry it was made from, typed, in the form's
columns, its outputs whole, read by a function of its own. It does not go through the
sheets, which leave out a row no longer allowed and fill a hidden cell's default (`cells`),
nor through `rendered_outputs`, which leaves out a row holding no output. No Show when
applies. Read from the project's own tables each time, it follows the form as they do.

*Pricing in the app.* A live price of an MTA or a cancellation names the entry
(`WorkbenchAppPriceRequest` gains `entry`, its reference and option), and the server reads
the version it was made from out of the store, as a save does. The page is never sent the
section and never sends it, so what is shown and what is saved rest on the same rows, and no
Integer past 2^53 passes through the browser. Naming a new quote's entry is refused.

*In the impact report*, staging's store holds none of production's quotes. So the app has a
route that answers an entry's section as a request holds it, its integers as numbers, and a
price request can hold it as `previous` in place of `entry`. It is priced and nothing of it
is kept. `haute app impact` reads it from production and sends it to both apps.

*Everywhere else a quote is priced.* Previews, `haute run`, `run()` and training read the
sample, with its previous version when it has one. A deployed pipeline's input schema gains
the section while the setting is on. Deploy's dry run and the app's build check price their
empty quote as a new one, so only a test quote checks an MTA there. A test quote keeps the
section in its `input`, and opening one puts it back as the sample's.

*In Preview.* MTA and Cancel policy, beside Reset, are on while the setting is on and the
sample is priced, holds both policy dates and is no cancellation. Either takes the sample
and its price as the previous version and asks for the effective date, in one undo step; the
analyst then types the change. Reset goes back to a new quote with none. It is saved with
the sample, in one file, `workbench/previous.json`, and like the sample goes into nothing
deployed. The browser holds it there, so an Integer past 2^53 is text to it, as in any
preview: Preview's route reads that text back by the column's type, and the request a
deployed pipeline takes still refuses text for an Integer.

#### MTAs

*Making one.* MTA opens the New quote window titled MTA, the reference in place and taking
no typing, filled from the current version, asking for the effective date. Create makes the
entry at `quote`, unpriced, and opens it. It is refused when the version is no longer the
current one and when it holds a row the form no longer allows, naming the row: left off the
sheets, it would read as taken off the policy.

*What is locked.* `inception_date`, `expiry_date` and `quote_name` are the earlier
version's. The server writes them over whatever a page sends, as it does the details it sets
(`as_written`), and their cells take no typing. Everything else is typed as on any quote.

*Several at once.* A version can have any number of MTAs and cancellations at quote. Create
alternative of an MTA makes another MTA of the same version, holding the first one's values:
its source is that version and its `source_version` the first one's, so where the first is
out of date the second is not made. Duplicate of an MTA makes a new quote under a new
reference, its type `new`.

*Action* locks an MTA as it was last saved: the price the underwriter has seen, not priced
again. It needs what Mark final needs, a price of the running release and every check
passed, and that the entry is not out of date.

*Out of date.* An entry at quote is out of date once the version it was made from is no
longer the current one, or that version's `content_version` is no longer its
`source_version`: it would undo the other change. Its bar and the policy page say so, naming
what happened, and it is neither priced, saved, actioned nor exported, as any price of it
would be of a change to what the policy no longer is. The underwriter makes it again from the
current version. Endorse says before it is applied which entries it will leave out of date.
It is worked out each time it is asked, and no column holds it.

*Its source and its type.* `source_relation` gains `mta` and `cancellation`, and
`transaction_type` is set from the same `Source` as the entry is made (`QuoteBook._insert`),
so the two cannot differ.

*Four columns of `quote_details`* come after `is_renewal`: `transaction_type`, a Text,
`effective_date`, a Date, `cancellation_reason`, a Text, and `cancellation_fee`, a Decimal.
They are sent to the pipeline in every request, whatever the sheets hide, and take labels,
groups and help. The reason also takes a list of allowed values and the fee a smallest and a
largest, so that a pipeline can price by them; they take no other rule and no default. One
table of who sets each, read by the server and the view alike, stands beside
`managed_details`, which cannot say it, as its columns take no typing at any stage:

| | Option | MTA | Cancellation |
|---|---|---|---|
| `transaction_type` | The app | The app | The app |
| `effective_date` | Empty | Typed at quote | Typed at quote |
| `cancellation_reason` | Empty | Empty | Typed at quote |
| `cancellation_fee` | Empty | Empty | Typed at quote, may be left empty |

Each keeps its value, read only, once actioned. The New quote window shows none of them, and
the MTA and Cancel policy windows those that are typed.

*Older forms and databases.* A form saved before the four columns takes them as it takes any
newer column of the table, the settings of the others kept, wherever a form is read. The
view's list of the columns (`quoteIdentity.ts`) and the fixtures both sides are held to
change with it. A database gets them from the exported SQL before the release, as for a
field added. The store's own columns, `term`, `content_version` and `source_version` in
`quote_details` and `effective_date` and `changes` in `haute_activity`, are not the form's:
before step 3 Compare only noted one missing and the script did not add it. The script gains
that, for every column the store owns that takes a null, as each of these does, for the rows
before them alone: a new entry holds a value in each that applies to it. A null
`content_version` reads as 0, which no write gives, so nothing is filled in: a fill would
miss an entry the old release makes between the script and the new one. A null `transaction_type`, in the store or in a request, reads as `new`, so
no frame holds a null one; any other text is refused naming the three.

*Which script upgrades a database.* The one exported against it, as Compare alone has read
which of the store's own columns it holds. The script written from the form alone
(`/store-sql`, `offline_plan`) compares two forms, so it knows nothing of a store's own
columns, nor of one of Haute's that both forms are given as they are read: made for a new
database it holds every column, and made from an earlier form it says to compare the database
for Haute's own.

*The effective date's checks.* Two more checks beside a column's rules: on an MTA or a
cancellation, that `effective_date` is given, and that it is no earlier than the earliest a
change to its source can take and no later than expiry. Action refuses an entry failing one
and Validation lists it. A save does not, as it refuses no value of the right type. A cancellation's reason has a
check of its own beside it, that it holds a value, as the column takes no Required rule and
the reason can be cleared at quote; Create, Validation, Action and Export all make it.

#### Cancellations

A cancellation is an entry made, priced, saved and actioned as an MTA is, with these
differences. Cancel policy asks for the effective date, a reason and a fee: the reason is
required, picked from the list where the analyst gave one and typed where not, and the fee
can be left empty. The three are on the sheets, in the database and in what the pipeline is
sent. Haute does nothing with the fee: whether it is taken off the return is the pipeline's
to say.

Every other input is locked: no cell takes typing, no row is added or deleted and no Import
runs, and the server writes the earlier version's values over whatever a page sends. As
nobody can correct a locked value, its checks are made with every locked input given as
hidden (`quote_checks`' `hidden`, and the same in `quoteChecks.ts`), which leaves the
outputs' rules, the validations, and those of the three. Once one is actioned the term takes
no endorsement, MTA or cancellation, but it can be undone, and the policy renewed.

#### Renewals

Renew opens the New quote window filled from the entry, `is_renewal` ticked, asking which:

- **Continue this reference:** the next option under it, a draft in the term after the
  entry's. Where that term has entries it is another option of it; where it has a bound
  entry it is refused, naming that one, which is the one to renew.
- **New reference:** as Renew works now, the underwriter keying it, in term 1 of its own.
  The two policy pages link to each other.

Nothing is chosen until the underwriter does.

A policy renewing from another platform or a file has no entry to renew from. It is started
with New quote, as now: the underwriter keys the reference, ticks `is_renewal` and fills the
sheets. It is an entry of type `new` in term 1, with no source.

Either way a renewal is a new quote with no previous version, its dates typed, and the terms
before it are left as they are. An earlier term can still be adjusted once the next is
bound, each term having a current version of its own.

#### The worked pipeline

The docs carry one, and the tests price it. Haute holds none of its arithmetic. The form has
a field of the project's own, rates from inception or from the effective date, and the
pipeline:

1. picks its rate tables, models and logic by that date, a new quote's by its inception;
2. prices the new inputs and the previous inputs, both on those rates;
3. adds the difference between those two to the previous version's saved annual premium,
   giving the continuing annual premium, or takes the new price alone for a new quote;
4. charges the difference for the days left, or, for a cancellation, returns the previous
   annual premium for the days left, less the fee.

It gives the continuing annual premium and this transaction's amount as two outputs, so the
next change starts from the right figure. Taking the saved premium from the new price would
not do: on rates from the effective date it would charge the rate change on the whole
policy. The return is this example's, not a rule: many policies return less, or nothing. A
policy's whole premium is the sum of the amounts of its bound and actioned entries. The docs
say too that rates from inception need the old models and logic kept in the pipeline as well
as the old tables; that a table compared row by row needs a Typed index, as deleting a row
renumbers a Numbered one; that such a comparison is a Full join, so a row added and a row
taken off both count; and how to read the version in force on a day in SQL.

#### Left out

A change dated before one already made, an endorsement with a date to come among them;
undoing an endorsement, which another corrects; undoing anything but the current version;
reinstatement; changing the policy period; a policy bound outside the workbench; carrying
what was typed on an entry gone out of date onto a new one; fields on a cancellation beyond
its date, reason and fee; keeping the file an Export made; a separate permission to bind,
action or undo; an endorsement whose fields change only from its date; and carrying a
renamed field's saved values across, which is WB-82's.

**Acceptance:** On SQLite, SQL Server and PostgreSQL where the store is involved.

*The pages.*

- Two options, two MTAs and a cancellation of one reference are one row of the Quotes page,
  and five rows of its policy page under their types, statuses and dates. A page of the list
  holds as many references as asked for however many entries each has, and the counts are of
  references.
- A bound policy with a renewal under the same reference, in draft or bound for a day to
  come, is listed by the term it is in, and by the renewal from its inception once that is
  bound; a draft one past its inception leaves the policy listed as it was. Cancelled
  from November and renewed from January, it is Bound, then Cancelled, then Bound. An
  archived draft never stands for a reference that has another entry.
- A bound policy with nothing open is in All policies and not in My work, and is in it again
  with an MTA at quote of yours, whoever has the bound entry.
- A list of several pages, narrowed by a search and a stage, holds each reference once, none
  missed, in each order.
- A policy with the reference `new` opens its page.
- A cancellation actioned for a day to come reads "Cancelled from" it and is counted as
  Bound; from that day it is counted as Cancelled.

*Bind and Undo.*

- A final option binds holding the same values, outputs and pricing release, after a newer
  release too. A draft, an archived option and one missing a policy date are refused, naming
  why. Save, Amend and Archive on a bound entry are refused and change nothing.
- Of two options of a term, the second to bind is refused naming the first. Two binds sent
  at once leave one bound.
- Undo takes a bound entry back to final and an actioned one back to quote, their values and
  price as they were, and Amend, or a save, then works. It is refused while an MTA, a
  cancellation or a renewal made from the entry is not archived, and without a reason.
- An actioned cancellation renewed, the renewal given an alternative that is bound and then
  itself archived, is not undone, under the same reference or a new one. An Undo and a
  renewal to a new reference sent at once leave the renewal made and the Undo refused, or the
  Undo made and the renewal one of a final option; of a cancellation, never both. Nor do an
  Undo of a cancellation and a Restore of its archived renewal both succeed.
- Undoing the second of two MTAs and then the first is refused until the second is archived.
- An option of the second term does not bind before the first term is bound, nor when it
  starts before the first ends; starting that same day, it binds.
- Bind, Action, Undo and Endorse, each sent twice with one operation key, act once.
- A bound or actioned entry exports, still says who marked it final if it was, and is in the
  impact report's sample, which a production app from before Bind still answers.

*Endorse.*

- A wording changed on a final, a bound and an actioned entry changes that entry alone, its
  outputs, stage and pricing release as they were, after a release that moved the rates too;
  History holds the value before and after, the effective date and who.
- After a release that moved the rates, a wording change raises no warning.
- A changed rating factor, and a wording an output repeats, each warn, naming the outputs
  and both values, and write nothing until confirmed with a reason. Confirmed, the price is
  the one agreed and the history holds the reason and the outputs. An entry the running
  release cannot price warns that it could not be checked, and one whose only difference is
  a validation that now fails warns of that. An output holding the time warns once and is
  confirmed once.
- A hidden cell's value, a row the form no longer allows and a column outside the form are
  as they were after an endorsement of another field.
- In a table of inputs and outputs, a Numbered one among them, an endorsement of a cell keeps
  every row's saved outputs, and one that adds a row, takes one off or changes an index is
  refused.
- One checked for a change and confirmed with another, on the same version and release, is
  refused, the entry and its history as they were.
- An empty date, one outside the period, one before the newest endorsement's, a changed
  inception date and a required field cleared are each refused.

*The previous version and MTAs.*

- The previous frames hold every stored row, one with no output and one the form no longer
  allows included, no default filled in and an Integer past 2^53 exact, in a live price and
  the impact report too; and each joins its current table on the reference, option and
  index.
- The ways a pipeline runs agree on one MTA (`tests/test_run_parity.py`), a test quote and
  the app's save among them. An MTA without `haute_previous`, or with one holding no output
  or without either date, a new quote with it, and an MTA while the setting is off are each
  refused. With the setting off, a node has no previous port and a request's schema no
  `haute_previous`, its `quote_details` holding the four new columns either way, and the app
  offers neither MTA nor Cancel policy.
- An MTA at quote opens to edit, saves, stays at `quote`, is counted and archives. It
  exports once priced on the running release with its checks passed, and not before, its
  history naming the save sent. A save and an Export at once leave no row naming a version
  that was not sent. A save, an Export and then a stale save is refused naming who saved, not
  who exported.
- A page sending another inception date or transaction type to a save changes neither.
- With the MTA window open, its source endorsed and Create then pressed, nothing is made. An
  MTA dated before its source's newest endorsement is refused.
- Of two MTAs of one version, one actioned leaves the other out of date and refused. So does
  an endorsement of that version, and Endorse and Action sent at once never both succeed
  with the wording lost. A second MTA, made from the first once actioned, prices against it.
- An effective date left empty, before the earliest allowed or after expiry is refused at
  Action and listed by Validation, in the browser and on the server alike
  (`frontend/src/utils/__tests__/fixtures/quoteChecks.json`).
- A form and a database from before the new columns take them, the store's own among them,
  by the SQL exported against that database, run as written on each engine, every setting and
  stored quote kept, and a quote saved before them opens and prices as `new`, in term 1.
- `haute app impact` prices an actioned MTA on both releases, staging's store holding none
  of it.
- In Preview, a priced sample made an MTA, changed, saved and opened again prices the same,
  and Reset leaves no previous version.

*Cancellations.*

- One is made only with a date and a reason, the reason one of its list where it has one,
  and with or without a fee; the pipeline and the store hold all three. It holds the earlier
  version's values whatever a page sends, and is actioned though a field made Required since
  is empty. A validation that fails still stops it. Its reason cleared, it saves, Validation
  says the reason needs a value, and Action and Export refuse it. Actioned, the policy takes
  no MTA.

*Renewals.*

- A quote made with New quote and `is_renewal` ticked binds and takes endorsements and MTAs
  as any other.
- Two renewals of one entry, sent at once, are two options of the next term. With one bound,
  a third from the old term is refused naming it; the old term's MTAs still action.
- Continued, a renewal is under the same reference in the next term and binds beside the
  term before it; with a new reference it is a policy of its own, linked. Create is off
  until one is chosen.

*The worked pipeline*, a policy of 12,000 a year from 1 January to 31 December 2026, both
days included, changed from 8 August, so 146 of 365 days are left, with rates up by a tenth
since inception:

| Entry | Rates from | Amount | Continuing annual premium |
|---|---|---:|---:|
| MTA adding a location worth 3,000 | Inception | 1,200 | 15,000 |
| MTA adding a location worth 3,000 | Effective date | 1,320 | 15,300 |
| MTA changing nothing rated | Either | 0 | 12,000 |
| Cancellation | Either | -4,800 | 0 |
| Cancellation with a fee of 50 | Either | -4,750 | 0 |
| Cancellation that same day, of the MTA on inception rates | Either | -6,000 | 0 |
| Cancellation that same day, of the MTA on effective-date rates | Either | -6,120 | 0 |

**Dependencies:** None. WB-13's other outcomes follow it.

**Evidence:** `src/haute/_quote_store/_book.py` (`QuoteBook.amend`, `QuoteBook.save`,
`QuoteBook.finalise`, `QuoteBook.managed`, `QuoteBook.page`, `QuoteBook.record_export`,
`QuoteBook._next_option` and `QuoteBook._insert`); `src/haute/_quote_store/_schema.py`
(`STORE_COLUMNS`, `ACTIVITY_TABLE`); `src/haute/_quote_store/_compare.py` and
`src/haute/_quote_store/_migrate.py` (the store's own columns, noted when missing and not
added); `src/haute/_quote_store/_rows.py` (`cells`, `rendered_outputs`);
`src/haute/_workbench_app_quotes.py` (`_moved`, `quote_router`);
`src/haute/_workbench_form.py` (`QUOTE_DETAILS_AFTER_REFERENCE`, `managed_details`);
`src/haute/_workbench_tables.py` (`WorkbenchTable`, `check_tables`, `request_schema`);
`src/haute/_workbench_input.py` (`read_quote`, `null_quote`);
`src/haute/_workbench_checks.py::quote_checks`; `src/haute/_workbench_impact.py` (the sample
of final quotes, priced from their values on both apps);
`src/haute/schemas.py::WorkbenchAppPriceRequest`; `src/haute/deploy/_schema.py`;
`src/haute/_workbench_test_quotes.py::effective_request`;
`frontend/src/utils/quoteIdentity.ts`; `frontend/src/app/QuotesPage.tsx`;
`frontend/src/app/NewQuoteWindow.tsx`; `frontend/src/app/route.ts`;
`docs/workbench-deployment/database/reading-quotes.md`.

### WB-82 — A renamed field's saved values
**Why:** The analyst updates the database's tables when the form changes, by running the SQL
the schema pane exports. For a renamed field that script adds a new, empty column and leaves
the values in the old one, even with **Renamed from** chosen, so moving them is SQL the
analyst writes. If they forget, the tables fit the form and the app opens, and every older
quote shows the field blank and can be priced so.

**Plan:** With **Renamed from** chosen for a field, the exported script copies the old
column's values into the new one, converted as a change of type converts them, in the
script's one transaction, and keeps the old column. The analyst exports, checks and runs it
as now. To settle first: a quote saved after the script runs and before the new release is
live still writes the old column, so either quotes are closed in between, as they are for a
rename of the quote's reference, or the copy is run again once the release is live.

**Acceptance:** A field renamed with **Renamed from** chosen shows its saved values in every
older quote once the exported SQL is run and the release is live, on SQL Server, PostgreSQL
and SQLite, a quote saved between the two included.

**Dependencies:** None.

**Evidence:** `src/haute/_quote_store/_migrate.py::render_sql` (the exported SQL);
`frontend/src/workbench/ColumnDatabaseDetails.tsx` (**Renamed from**);
`docs/workbench-deployment/database/changes.md` (moving the values is manual work).
